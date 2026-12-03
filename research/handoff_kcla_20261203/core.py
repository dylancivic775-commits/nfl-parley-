"""V2 acceptance test: CAR@TB 2026-11-30 using the Stage 2 compound engine (prototype) + Stage 5 ranking. Pregame data only (2026 wk<=11)."""
import pandas as pd, numpy as np, json
D='/home/user/nfl-parley-/data/'
A=pd.read_parquet(D+'research/v2/player_games.parquet')
A=A[A.status.isin(['played_with_stats','played_zero_stats'])&(A.season<=2026)].sort_values(['season','week'])
A=A[~((A.season==2026)&(A.week>=13))]
for c,t in [('targets','team_tgts'),('carries','team_car'),('attempts','team_att')]: A[t]=A.groupby(['game_id','team'])[c].transform('sum')
SPEC={'receiving_yards':('targets','team_tgts',{'WR':.14,'TE':.11,'RB':.08},40,{'WR':8.0,'TE':7.0,'RB':6.0},30),
      'receptions':('targets','team_tgts',{'WR':.14,'TE':.11,'RB':.08},40,{'WR':.62,'TE':.70,'RB':.77},30),
      'rushing_yards':('carries','team_car',{'RB':.45,'QB':.08},60,{'RB':4.3,'QB':5.0},50),
      'passing_yards':('attempts','team_att',{'QB':.97},20,{'QB':6.6},100)}
LG={'team_tgts':33.,'team_car':25.,'team_att':34.}
def unit(years):
    pos=A.drop_duplicates('gsis_id').set_index('gsis_id').position; R={'WR':[],'TE':[],'RB':[]}; RU={'RB':[],'QB':[]}; PA=[]
    for y in years:
        p=pd.read_csv(f'{D}research/raw/pbp/pbp_{y}.csv.gz',low_memory=False,usecols=['season_type','receiver_player_id','rusher_player_id','complete_pass','yards_gained','pass_attempt','rush_attempt','sack','passer_player_id'])
        p=p[p.season_type=='REG']; r=p[p.receiver_player_id.notna()]; rp=r.receiver_player_id.map(pos)
        for k in R: R[k].append(np.where(r.complete_pass[rp==k]==1,r.yards_gained[rp==k],0.0))
        ru=p[(p.rush_attempt==1)&p.rusher_player_id.notna()]; up=ru.rusher_player_id.map(pos)
        for k in RU: RU[k].append(ru.yards_gained[up==k].values)
        pa=p[(p.pass_attempt==1)&(p.sack==0)]; PA.append(np.where(pa.complete_pass==1,pa.yards_gained,0.0))
    return {'receiving_yards':{k:np.concatenate(v) for k,v in R.items()},'rushing_yards':{k:np.concatenate(v) for k,v in RU.items()},'passing_yards':{'QB':np.concatenate(PA)}}
UD=unit(range(2022,2026)); rng=np.random.default_rng(42); NS=100000
ALPHA={'targets':0.116,'carries':0.172,'attempts':0.065}   # fit on training seasons in s2_all (2026 run)
def team_fc(team,tc):
    t=A[(A.team==team)&(A.season==2026)].groupby('game_id')[tc].first(); n=len(t); return (t.mean()*n+LG[tc]*4)/(n+4)
def sim(name,team,stat,pos):
    oc,tc,shp,Ks,effp,Ke=SPEC[stat]; x=A[(A.name==name)&(A.season==2026)]
    if stat=='passing_yards': x=x[x.attempts>=0.4*x.attempts.median()]   # drop QB partial games (injury exit/benching), documented
    if len(x)<4: return None,None
    ew=lambda s:s.ewm(alpha=.16).mean().iloc[-1]
    share=0.5*(ew(x[oc])/max(ew(x[tc]),1e-6))+0.5*(x[oc].sum()+shp[pos]*Ks)/(x[tc].sum()+Ks)
    mu=max(share*team_fc(team,tc),0.05); n=1/ALPHA[oc]; k=rng.negative_binomial(n,n/(n+mu),NS)
    if stat=='receptions': eff=(x.receptions.sum()+effp[pos]*Ke)/(x.targets.sum()+Ke); tot=rng.binomial(k,min(eff,.98))
    else:
        eff=(x[stat].sum()+effp[pos]*Ke)/(x[oc].sum()+Ke); d=UD[stat][pos]; tot=np.array([d[rng.integers(0,len(d),kk)].sum() for kk in k])*(eff/d.mean())
    info=dict(games=len(x),opp_mu=round(mu,1),share=round(share,3),eff=round(eff,2),opp_cv=round(x[oc].std()/max(x[oc].mean(),1e-6),2),
              snap_last3=round(float(x.offense_pct.tail(3).mean()),2) if x.offense_pct.notna().any() else None,season_mean=round(float(x[stat].mean()),1),
              median=float(np.median(tot)),p10=float(np.percentile(tot,10)),p90=float(np.percentile(tot,90)))
    return tot,info
