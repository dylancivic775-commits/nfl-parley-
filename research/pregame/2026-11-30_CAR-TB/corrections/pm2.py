"""Corrected empirical prop model (research only).
Fixes vs propmodel.py: (1) roles are assigned PRE-GAME from cumulative prior workload in that team-season (no full-season
totals); (2) several prior-only baselines are built so they can be compared; ratio_m = actual / baseline_m for each method m.
Baselines: rec84 (recency, decay 0.84 - original), rec70, season (equal-weight prior mean), last3, workload (receiving yards
only: recency targets x shrunk prior yards/target)."""
import sys, os, numpy as np, pandas as pd, warnings; warnings.filterwarnings("ignore")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))  # repo root (worktree `data` symlink -> main checkout data)
PARENT = os.path.abspath(os.path.join(HERE, '..'))                   # tam.py, nfl_val.py live here
R = os.path.join(ROOT, 'data', 'raw') + os.sep
PBP = os.path.join(ROOT, 'data', 'research', 'raw', 'pbp') + os.sep
sys.path.insert(0, PARENT)
from nfl_val import d as GAMES
from tam import tam_weights
os.chdir(HERE)  # nfl_val chdirs to its own folder on import; restore so parquet files land here
COLS=['player_id','player_display_name','position','season','week','season_type','game_id','team','attempts','passing_yards','carries','rushing_yards','targets','receptions','receiving_yards']
def load(years):
    st=pd.concat([pd.read_csv(R+f'stats_player_week_{y}.csv',low_memory=False,usecols=COLS) for y in years]); st=st[st.season_type=='REG'].copy()
    for c in COLS[8:]: st[c]=st[c].fillna(0)
    return st
ROLES={'QB':('QB','attempts',1,['passing_yards']),'RB1':('RB','carries',1,['rushing_yards','receptions','receiving_yards']),
       'WR1':('WR','targets',1,['receiving_yards','receptions']),'WR2':('WR','targets',2,['receiving_yards','receptions']),'TE1':('TE','targets',1,['receiving_yards','receptions'])}
FLOOR={'passing_yards':120,'rushing_yards':20,'receiving_yards':15,'receptions':1.5}
METHODS=['rec84','rec70','season','last3']
def _w(n,hl): return hl**np.arange(n)[::-1]
def baselines(v):
    """v: chronologically ordered prior values -> dict of baselines (needs >=4)."""
    if len(v)<4: return {m:np.nan for m in METHODS}
    return {'rec84':np.dot(v,_w(len(v),.84))/_w(len(v),.84).sum(),'rec70':np.dot(v,_w(len(v),.70))/_w(len(v),.70).sum(),'season':v.mean(),'last3':v[-3:].mean()}
def build_pool(st):
    gm=GAMES[['game_id','season','S','T','fav','dog','home_team','away_team','spread_line']].copy()
    gm['fav_team']=np.where(gm.spread_line>=0,gm.home_team,gm.away_team)
    st=st.sort_values(['season','week'])
    out=[]
    for role,(pos,key,rank,stats) in ROLES.items():
        x=st[st.position==pos].copy()
        # prior cumulative workload within team-season (strictly before this week)
        x['cum_prior']=x.groupby(['season','team','player_id'])[key].transform(lambda s:s.cumsum().shift(fill_value=0))
        x['rk']=x.groupby(['season','week','team']).cum_prior.rank(ascending=False,method='first')
        y=x[x.rk==rank].copy()
        recs=[]
        for (pid,season),g in x.groupby(['player_id','season'],sort=False):   # baselines from the player's own prior games
            g=g.sort_values('week'); idx=g.index
            for c in stats:
                vals=g[c].values
                for j,ix in enumerate(idx):
                    if ix in y.index:
                        b=baselines(vals[:j]); 
                        for m in METHODS: recs.append((ix,c,m,b[m]))
            # workload baseline for receiving yards: recency targets x shrunk prior yards/target
            if 'receiving_yards' in stats:
                t=g.targets.values; yd=g.receiving_yards.values
                for j,ix in enumerate(idx):
                    if ix in y.index and j>=4:
                        tb=np.dot(t[:j],_w(j,.84))/_w(j,.84).sum(); ypt=(yd[:j].sum()+30*7.5)/(t[:j].sum()+30)
                        recs.append((ix,'receiving_yards','workload',tb*ypt))
        B=pd.DataFrame(recs,columns=['ix','stat','m','b']).pivot_table(index='ix',columns=['stat','m'],values='b')
        B.columns=[f"b_{m}_{s}" for s,m in B.columns]; y=y.join(B)
        for c in stats:
            for m in METHODS+(['workload'] if c=='receiving_yards' else []):
                col=f"b_{m}_{c}"
                if col in y: y[f"r_{m}_{c}"]=y[c]/y[col].where(y[col]>FLOOR[c])
        y=y.merge(gm,on=['game_id','season'],how='inner'); y['is_fav']=(y.team==y.fav_team); y['role']=role; out.append(y)
    return pd.concat(out,ignore_index=True)
_WC={}
def weights(sub,S,T,key):
    k=(key,round(S*2)/2,round(T*2)/2)
    if k not in _WC: _WC[k]=tam_weights(sub.S.values,sub['T'].values,sub.fav.values,sub.dog.values,k[1],k[2],2.5,5.0)
    return _WC[k]
