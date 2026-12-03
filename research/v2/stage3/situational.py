"""Stage 3 feature test (research only). Repo-relative paths; NOT re-run in V2-S5 (outputs recorded in docs/v2/FEATURES.md)."""
import os
ROOT=os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))  # repo root; data/ is a local symlink/folder (git-ignored)
import pandas as pd, numpy as np
D=os.path.join(ROOT,'data')+'/'
g=pd.read_csv(D+'raw/games.csv'); g=g[(g.game_type=='REG')&g.home_score.notna()&g.spread_line.notna()&(g.season.between(2011,2025))].copy()
g['res']=(g.home_score-g.away_score)-g.spread_line          # home ATS residual (spread_line = home expected margin)
g['tres']=(g.home_score+g.away_score)-g.total_line
g['hour']=g.gametime.str[:2].astype(int); g['prime']=(g.hour>=19)|(g.weekday.isin(['Monday','Thursday']))
g['restdiff']=g.home_rest-g.away_rest
F={'home off bye (rest>=13) vs away not':(g.home_rest>=13)&(g.away_rest<13),'away off bye vs home not':(g.away_rest>=13)&(g.home_rest<13),
   'home rest adv >=3 days':g.restdiff>=3,'away rest adv >=3 days':g.restdiff<=-3,'divisional':g.div_game==1,'primetime':g.prime,
   'Thursday (short week)':g.weekday=='Thursday','neutral/international':g.location=='Neutral','home underdog':g.spread_line<0,
   'home favored by 7+':g.spread_line>=7,'outdoor wind>=15':(g.roof=='outdoors')&(g.wind>=15),'outdoor temp<=32':(g.roof=='outdoors')&(g.temp<=32)}
rng=np.random.default_rng(0)
def boot(x): return np.percentile([rng.choice(x,len(x)).mean() for _ in range(2000)],[2.5,97.5])
print("factor | n | home ATS resid mean [95%] | home cover% (no push) | total resid mean [95%]")
rows=[]
for k,m in F.items():
    s=g[m]; r=s.res.values; c=(s.res[s.res!=0]>0).mean(); t=s.tres.values
    a,b=boot(r); ta,tb=boot(t); rows.append((k,len(s),r.mean(),a,b,c,t.mean(),ta,tb))
    print(f"{k:34s} {len(s):5d}  {r.mean():+.2f} [{a:+.2f},{b:+.2f}]  {c:.3f}   {t.mean():+.2f} [{ta:+.2f},{tb:+.2f}]")
print("baseline all:",len(g),round(g.res.mean(),2),round((g.res[g.res!=0]>0).mean(),3),round(g.tres.mean(),2))
# out-of-sample check: factors 'significant' in 2011-2019 -> do they persist 2020-2025?
print("\nsplit-sample persistence (2011-19 vs 2020-25):")
for k,m in F.items():
    a=g[m&(g.season<=2019)].res.mean(); b=g[m&(g.season>=2020)].res.mean(); ta=g[m&(g.season<=2019)].tres.mean(); tb=g[m&(g.season>=2020)].tres.mean()
    print(f"  {k:34s} ATS {a:+.2f} -> {b:+.2f} | total {ta:+.2f} -> {tb:+.2f}")
