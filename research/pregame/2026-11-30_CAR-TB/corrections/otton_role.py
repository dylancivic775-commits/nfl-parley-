import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))  # repo root (worktree `data` symlink -> main checkout data)
PARENT = os.path.abspath(os.path.join(HERE, '..'))                   # tam.py, nfl_val.py live here
R = os.path.join(ROOT, 'data', 'raw') + os.sep
PBP = os.path.join(ROOT, 'data', 'research', 'raw', 'pbp') + os.sep
sys.path.insert(0, PARENT)
os.chdir(HERE)  # write/read parquet files here
import pandas as pd, numpy as np
d=pd.read_csv(R+'stats_player_week_2026.csv',low_memory=False); d=d[d.season_type=='REG']
s=pd.read_csv(R+'snap_counts_2026.csv',low_memory=False)
tb=d[d.team=='TB']; tgt=tb.groupby('week').targets.sum(); qb=tb[tb.position=='QB'].sort_values('attempts').groupby('week').tail(1).set_index('week').player_display_name
g=pd.read_csv(R+'games.csv'); g=g[(g.season==2026)&((g.home_team=='TB')|(g.away_team=='TB'))&g.home_score.notna()]
g['tb_margin']=np.where(g.home_team=='TB',g.home_score-g.away_score,g.away_score-g.home_score); mg=g.set_index('week').tb_margin
o=tb[tb.player_display_name=='Cade Otton'].set_index('week')
def present(n): return set(tb[tb.player_display_name==n].week)
rows=[]
for w in sorted(tgt.index):
    if w not in o.index: continue
    sn=s[(s.week==w)&(s.team=='TB')&(s.position=='TE')].sort_values('offense_pct',ascending=False)
    te2=sn.iloc[1] if len(sn)>1 else None
    rows.append(dict(week=w,qb=qb.get(w),tb_margin=mg.get(w),team_tgts=int(tgt[w]),otton_tgts=int(o.targets[w]),share=round(o.targets[w]/tgt[w],3),yds=int(o.receiving_yards[w]),
      otton_snap=int(round(100*s[(s.week==w)&(s.player=='Cade Otton')].offense_pct.max())) if len(s[(s.week==w)&(s.player=='Cade Otton')]) else None,
      te2=(f"{te2.player} {int(te2.offense_pct*100)}%" if te2 is not None else None),
      egbuka=w in present('Emeka Egbuka'),godwin=w in present('Chris Godwin Jr.'),jmcmillan=w in present('Jalen McMillan'),hurst=w in present('Ted Hurst III')))
T=pd.DataFrame(rows); print(T.to_string(index=False))
e=T[T.week<=5]; l=T[T.week>=6]
pe=e.otton_tgts.sum()/e.team_tgts.sum(); pl=l.otton_tgts.sum()/l.team_tgts.sum()
# permutation test on share difference using targets as Bernoulli draws
rng=np.random.default_rng(0); n1,n2=e.team_tgts.sum(),l.team_tgts.sum(); k=T.otton_tgts.sum(); pool=np.r_[np.ones(k),np.zeros(n1+n2-k)]
obs=pe-pl; sims=[]
for _ in range(20000):
    rng.shuffle(pool); sims.append(pool[:n1].mean()-pool[n1:].mean())
print(f"\nshare wk1-5 {pe:.3f} ({e.otton_tgts.sum()}/{n1}) vs wk6-11 {pl:.3f} ({l.otton_tgts.sum()}/{n2}); permutation p(one-sided)={np.mean(np.array(sims)>=obs):.4f}")
m=T[T.qb=='Baker Mayfield']; print("Mayfield-only games share:",m[['week','share']].values.tolist())
