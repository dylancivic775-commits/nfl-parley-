"""Empirical player-prop model: P(stat>=L) = sum_i w_i * 1[baseline * ratio_i >= L]
ratio_i = player's game stat / his PRIOR recency-weighted mean (>=4 prior games, same season) -- no same-game leakage.
w_i = TAM game weights on (spread,total), favourite/dog side preserved. Research only."""
import os, sys, numpy as np, pandas as pd, warnings; warnings.filterwarnings("ignore")
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from nfl_val import d as GAMES
from tam import tam_weights
from nfl_val import DATA as R
COLS=['player_id','player_display_name','position','season','week','season_type','game_id','team','attempts','passing_yards','carries','rushing_yards','targets','receptions','receiving_yards']
def load(years): 
    st=pd.concat([pd.read_csv(R+f'stats_player_week_{y}.csv',low_memory=False,usecols=COLS) for y in years]); return st[st.season_type=='REG'].copy()
ROLES={'QB':('QB','attempts',['passing_yards']),'RB1':('RB','carries',['rushing_yards','receptions','receiving_yards']),
       'WR1':('WR','targets',['receiving_yards','receptions']),'WR2':('WR','targets',['receiving_yards','receptions']),'TE1':('TE','targets',['receiving_yards','receptions'])}
FLOOR={'passing_yards':120,'rushing_yards':20,'receiving_yards':15,'receptions':1.5}
def prior_mean(x,c,hl=0.84):
    out=[];vals=[]
    for v in x[c].fillna(0).values:
        if len(vals)>=4:
            w=hl**np.arange(len(vals))[::-1]; out.append(np.dot(vals,w)/w.sum())
        else: out.append(np.nan)
        vals.append(v)
    return out
def build_pool(st):
    gm=GAMES[['game_id','season','S','T','fav','dog','home_team','away_team','spread_line']].copy()
    gm['fav_team']=np.where(gm.spread_line>=0,gm.home_team,gm.away_team)
    rows=[]
    for role,(pos,key,stats) in ROLES.items():
        x=st[st.position==pos]
        tot=x.groupby(['season','team','player_id'])[key].sum().reset_index().sort_values(key,ascending=False)
        rank=1 if role!='WR2' else 2
        top=tot.groupby(['season','team']).nth(rank-1).reset_index(drop=True)[['season','team','player_id']]
        y=x.merge(top,on=['season','team','player_id']).sort_values(['player_id','season','week'])
        for c in stats:
            y['b_'+c]=np.concatenate([prior_mean(g,c) for _,g in y.groupby(['player_id','season'],sort=False)])
            y['r_'+c]=y[c].fillna(0)/y['b_'+c].where(y['b_'+c]>FLOOR[c])
        y=y.merge(gm,on=['game_id','season'],how='inner'); y['is_fav']=(y.team==y.fav_team)
        y['role']=role; rows.append(y)
    return pd.concat(rows,ignore_index=True)
def prob(pool,role,stat,baseline,is_fav,S,T,lines,hS=2.5,hT=5.0,count=False):
    p=pool[(pool.role==role)&(pool.is_fav==is_fav)&pool['r_'+stat].notna()]
    w=tam_weights(p.S.values,p['T'].values,p.fav.values,p.dog.values,S,T,hS,hT)
    v=baseline*p['r_'+stat].values
    if count: v=np.round(v)
    ess=w.sum()**2/(w**2).sum()
    return {L:float((w*(v>=L)).sum()) for L in lines}, ess
