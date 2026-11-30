import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))  # repo root (worktree `data` symlink -> main checkout data)
PARENT = os.path.abspath(os.path.join(HERE, '..'))                   # tam.py, nfl_val.py live here
R = os.path.join(ROOT, 'data', 'raw') + os.sep
PBP = os.path.join(ROOT, 'data', 'research', 'raw', 'pbp') + os.sep
sys.path.insert(0, PARENT)
os.chdir(HERE)  # write/read parquet files here
import pandas as pd, numpy as np
O=pd.read_parquet('nested.parquet'); rng=np.random.default_rng(1)
br=lambda X:float(np.mean((X.p-X.y)**2))
def diff_ci(A,B):  # B minus A, paired, game-clustered
    k=['season','role','stat','L','game','fav']; M=A.merge(B,on=k,suffixes=('a','b')); M['d']=(M.pb-M.y_b if 'y_b' in M else 0)
    M['d']=(M.pb-M.yb)**2-(M.pa-M.ya)**2; g=M.groupby('game').d.agg(['sum','count']); s,c=g['sum'].values,g['count'].values
    bs=[s[i].sum()/c[i].sum() for i in (rng.integers(0,len(s),len(s)) for _ in range(500))]
    return round(M.d.mean(),5),np.round(np.percentile(bs,[2.5,97.5]),5),len(M)
print("=== Stage A: baseline methods (K=0), Brier by season; diffs vs rec84 with 95% CI (negative = better than rec84)")
base=O[(O.K==0)]
for s in (2024,2025,2026):
    X=base[base.season==s]; ref=X[X.m=='rec84']
    print(f"-- {s}: events/method {len(ref)}, games {ref.game.nunique()}")
    for m in ['rec84','rec70','season','last3','rec84_noscript']:
        Y=X[X.m==m]; d=diff_ci(ref,Y) if m!='rec84' else ('-','-','-')
        print(f"   {m:15s} Brier {br(Y):.5f} pred {Y.p.mean():.3f} obs {Y.y.mean():.3f}  diff {d[0]} {d[1]}")
    R=X[X.stat=='receiving_yards']; ref2=R[R.m=='rec84']
    for m in ['season','workload']:
        Y=R[R.m==m]; d=diff_ci(ref2,Y); print(f"   [rec yds only] {m:9s} Brier {br(Y):.5f} vs rec84 {br(ref2):.5f} diff {d[0]} {d[1]}")
print("\n=== Stage B: opponent-adjustment K for rec84. Select per stat on 2024; evaluate on 2025 and 2026")
K=O[O.m=='rec84']
sel={}
for stat,X in K[K.season==2024].groupby('stat'):
    b=X.groupby('K').apply(br); sel[stat]=float(b.idxmin()); print(f"  2024 {stat:16s}",b.round(5).to_dict(),"-> K*",sel[stat])
for s in (2025,2026):
    for stat,X in K[K.season==s].groupby('stat'):
        A=X[X.K==0]; B=X[X.K==sel[stat]]; d=diff_ci(A,B) if sel[stat]!=0 else (0,'(K*=0)','')
        print(f"  {s} {stat:16s} K*={sel[stat]}: Brier K0 {br(A):.5f} K* {br(B):.5f} diff {d[0]} {d[1]}")
print("\n=== Calibration (rec84, K=0) on 2025+2026, all role-stats")
X=K[(K.K==0)&K.season.isin([2025,2026])]; X=X.assign(bin=pd.cut(X.p,[0,.2,.4,.5,.6,.7,.8,.9,1]))
print(X.groupby(['season','bin'],observed=True).agg(n=('y','size'),pred=('p','mean'),obs=('y','mean')).round(3).unstack(0).to_string())
for s in (2025,2026):
    H=X[(X.season==s)&X.p.between(.6,.9)]; g=H.assign(r=H.y-H.p).groupby('game').r.agg(['sum','count']); a,c=g['sum'].values,g['count'].values
    bs=[a[i].sum()/c[i].sum() for i in (rng.integers(0,len(a),len(a)) for _ in range(500))]
    print(f"  {s} 0.6-0.9 band obs-pred {H.y.mean()-H.p.mean():+.3f} 95% {np.round(np.percentile(bs,[2.5,97.5]),3)} n={len(H)}")
print("\n=== TE1 receiving yards specifically (Otton's market), by method, 2024-2026 pooled")
T=O[(O.role=='TE1')&(O.stat=='receiving_yards')&(O.K==0)]
for m,Y in T.groupby('m'): print(f"  {m:15s} Brier {br(Y):.5f} pred {Y.p.mean():.3f} obs {Y.y.mean():.3f} n {len(Y)}")
