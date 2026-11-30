from pm2 import *
from pm2 import _w
P=pd.read_parquet('pool2.parquet'); P=P[P.season<=2025]
S,T,L=3.0,43.5,25  # Under 24.5 == yards < 25
logs=np.array([26,38,56,37,25,4,0,0,25,8],float)       # incl. week 8: 95% snaps, 0 targets (absent from stats file)
tg=np.array([5,6,6,6,4,2,1,0,8,3],float)
sub=P[(P.role=='TE1')&P.is_fav].dropna(subset=['r_rec84_receiving_yards','r_season_receiving_yards','r_workload_receiving_yards'])
w=tam_weights(sub.S.values,sub['T'].values,sub.fav.values,sub.dog.values,S,T,2.5,5.0); ess=w.sum()**2/(w**2).sum()
def pu(b,col,ww=w,mask=None,ix=None):
    r=sub[col].values if ix is None else sub[col].values[ix]; wv=ww if ix is None else ww[ix]
    if mask is not None: wv=wv*mask
    return float((wv*(b*r<L)).sum()/wv.sum())
b84=baselines(logs)['rec84']; bsea=logs.mean(); ypt=(logs.sum()+30*7.5)/(tg.sum()+30); bwl=(np.dot(tg,_w(10,.84))/_w(10,.84).sum())*ypt
bwl_persist=0.158*30.0*ypt   # persistence-projected share x TB targets/g (~30) x shrunk yds/target
res={'(orig report) old roles, rec84, opp K=0.5, 9 logs':0.726,
 'prior-only roles, rec84, K=0, 10 logs':pu(b84,'r_rec84_receiving_yards'),
 'prior-only roles, season mean':pu(bsea,'r_season_receiving_yards'),
 'prior-only roles, workload (validated best)':pu(bwl,'r_workload_receiving_yards'),
 'workload with persistence-projected targets':pu(bwl_persist,'r_workload_receiving_yards')}
print(f"baselines: rec84 {b84:.1f}, season {bsea:.1f}, workload {bwl:.1f}, workload-persist {bwl_persist:.1f}, yds/tgt shrunk {ypt:.2f}; ESS {ess:.0f}")
for k,v in res.items(): print(f"  P(Under 24.5) {v:.3f}  {k}")
# TE1 bias: nested validation shows TE1 rec-yds model under-predicts overs by ~3 pts (2024-26)
O=pd.read_parquet('nested.parquet'); X=O[(O.role=='TE1')&(O.stat=='receiving_yards')&(O.K==0)&(O.m=='workload')]
X=X.assign(pu=1-X.p,yu=1-X.y); B=X[X.pu.between(.50,.70)]
g=B.assign(r=B.yu-B.pu).groupby('game').r.agg(['sum','count']); a,c=g['sum'].values,g['count'].values; rng=np.random.default_rng(3)
bs=[a[i].sum()/c[i].sum() for i in (rng.integers(0,len(a),len(a)) for _ in range(1000))]
bias=B.yu.mean()-B.pu.mean(); print(f"TE1 workload calibration where P(under) in 0.50-0.70 (2024-26, n={len(B)}): obs-pred {bias:+.3f} 95% {np.round(np.percentile(bs,[2.5,97.5]),3)}")
pw=res['prior-only roles, workload (validated best)']; print(f"  bias-corrected workload P(Under) = {pw+bias:.3f}")
# ---- uncertainty methods
rng=np.random.default_rng(7)
def interval(fn,n=1000): v=[fn() for _ in range(n)]; return np.percentile(v,[5,95])
iid=lambda: pu(np.dot(logs[rng.integers(0,10,10)],_w(10,.84))/_w(10,.84).sum(),'r_rec84_receiving_yards')
def block():
    st_=rng.integers(0,8,4); seq=np.concatenate([logs[s:s+3] for s in st_])[:10]; return pu(np.dot(seq,_w(10,.84))/_w(10,.84).sum(),'r_rec84_receiving_yards')
poolbs=lambda: pu(bwl,'r_workload_receiving_yards',ix=rng.integers(0,len(sub),len(sub)))
print("90% intervals for P(Under):")
print("  (a) original-style iid log resampling (destroys order):",np.round(interval(iid),3))
print("  (b) moving-block bootstrap, block 3 (keeps local order):",np.round(interval(block),3))
print("  (c) pool-only bootstrap on validated workload model (baseline error already inside ratios):",np.round(interval(poolbs,400),3))
# ---- genuine in-game states: halftime margin from play-by-play 2018-2025
hs=[]
for y in range(2018,2026):
    p=pd.read_csv(PBP+f'pbp_{y}.csv.gz',low_memory=False,usecols=['game_id','qtr','total_home_score','total_away_score','home_team'])
    h=p[p.qtr<=2].groupby('game_id').agg(hh=('total_home_score','max'),ah=('total_away_score','max'),home=('home_team','first')); hs.append(h)
H=pd.concat(hs).reset_index()
sub2=sub.merge(H,on='game_id',how='left'); fav_home=sub2.fav_team==sub2.home
hm=np.where(fav_home,sub2.hh-sub2.ah,sub2.ah-sub2.hh); ok=~np.isnan(hm)
print(f"halftime state available for {ok.mean():.0%} of pool rows")
for nm,msk in [('TB(fav) leads by 7+ at half',hm>=7),('within 6 at half',np.abs(hm)<=6),('CAR(dog) leads by 1+ at half',hm<=-1),('CAR leads by 7+ at half',hm<=-7)]:
    mm=(msk&ok).astype(float); print(f"  {nm:30s} state prob {float((w*mm).sum()/(w*ok).sum()):.2f}  P(Under) workload {pu(bwl,'r_workload_receiving_yards',mask=mm):.3f}")
