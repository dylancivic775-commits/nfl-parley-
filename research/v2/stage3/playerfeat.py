"""Stage 3 feature test (research only). Repo-relative paths; NOT re-run in V2-S5 (outputs recorded in docs/v2/FEATURES.md)."""
import os
ROOT=os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))  # repo root; data/ is a local symlink/folder (git-ignored)
import pandas as pd, numpy as np
from scipy.optimize import minimize_scalar
D=os.path.join(ROOT,'data')+'/'
O=pd.read_parquet(D+'research/v2/s2_all.parquet')  # Stage 2 per-event frame (scratch, not committed; see docs/v2/FEATURES.md)
A=pd.read_parquet(D+'research/v2/player_games.parquet')
P=A[A.status.isin(['played_with_stats','played_zero_stats'])]
O=O.merge(P[['gsis_id','game_id','team','opp','season','week']].rename(columns={'gsis_id':'pid','game_id':'game'}),on=['pid','game','season'],how='left')
# prior-only defence allowed per position group & stat
rows=[]
for stat in ['receiving_yards','receptions','rushing_yards','passing_yards']:
    for pos in (['WR','TE','RB'] if stat in ('receiving_yards','receptions') else (['RB'] if stat=='rushing_yards' else ['QB'])):
        x=P[P.position==pos].groupby(['season','week','opp'])[stat].sum().reset_index().sort_values(['season','week'])
        lg=x.groupby(['season','week'])[stat].mean().groupby(level=0).transform(lambda s:s.expanding().mean().shift()).rename('lg').reset_index()
        x=x.merge(lg,on=['season','week'])
        x['pr']=x.groupby(['season','opp'])[stat].transform(lambda s:s.expanding().mean().shift()); x['n']=x.groupby(['season','opp']).cumcount()
        x['opp_ratio']=np.where(x.n>=4,x.pr/x.lg,np.nan); x['stat']=stat; x['pos']=pos; rows.append(x[['season','week','opp','stat','pos','opp_ratio']])
R=pd.concat(rows); O=O.merge(R,on=['season','week','opp','stat','pos'],how='left')
g=pd.read_csv(D+'raw/games.csv')[['game_id','roof','wind','temp']].rename(columns={'game_id':'game'}); O=O.merge(g,on='game',how='left')
O['windy']=((O.roof=='outdoors')&(O.wind>=15)).astype(float)
lg=lambda p:np.log(np.clip(p,1e-4,1-1e-4)/(1-np.clip(p,1e-4,1-1e-4))); sg=lambda z:1/(1+np.exp(-z))
rng=np.random.default_rng(0)
def cl(X,a,b):
    d=(X[b]-X.y)**2-(X[a]-X.y)**2; G=pd.DataFrame({'g':X.game,'d':d}).groupby('g').d.agg(['sum','count']); s,c=G['sum'].values,G['count'].values
    bs=[s[i].sum()/c[i].sum() for i in (rng.integers(0,len(s),len(s)) for _ in range(600))]; return f"{d.mean():+.5f} [{np.percentile(bs,2.5):+.5f},{np.percentile(bs,97.5):+.5f}]"
for feat,col in [('opponent defence',lambda X:np.log(X.opp_ratio.fillna(1.0))),('wind>=15 (observed; caveat)',lambda X:X.windy)]:
    print("==",feat)
    for stat,S in O.groupby('stat'):
        tr=S[S.season==2024]; f=col(tr); z=lg(tr.compound)
        # sign-aware: higher L events -> feature shifts all thresholds the same way (logit shift)
        res=minimize_scalar(lambda b:np.mean((sg(z+b*f)-tr.y)**2),bounds=(-3,3),method='bounded'); b=res.x
        out=[]
        for s in (2025,2026):
            X=S[S.season==s].copy(); X['adj']=sg(lg(X.compound)+b*col(X)); out.append(f"{s}: {cl(X,'compound','adj')}")
        print(f"  {stat:16s} beta(2024)={b:+.2f}  adj-minus-compound Brier  "+"  ".join(out))
