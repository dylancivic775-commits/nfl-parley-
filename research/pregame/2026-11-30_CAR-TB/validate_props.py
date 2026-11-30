# walk-forward: pool 2018-2024 -> predict 2025 player-games (prior-only baselines). No prop prices exist historically, so this tests CALIBRATION/Brier only.
from propmodel import *
st=load(range(2018,2026)); pool=build_pool(st)
train=pool[pool.season<=2024]; test=pool[pool.season==2025]
grid={'passing_yards':[175,200,225,250,275],'rushing_yards':[30,40,50,60,70,80],'receiving_yards':[20,30,40,50,60,70,80],'receptions':[2,3,4,5,6,7]}
rng=np.random.default_rng(0); out=[]
test=test.sample(frac=1,random_state=1)
for (role,stat),g in [((r,s),test[(test.role==r)]) for r,(pos,k,ss) in ROLES.items() for s in ss]:
    g=g[g['b_'+stat].notna()&(g['b_'+stat]>FLOOR[stat])].head(260)
    tp=train[(train.role==role)&train['r_'+stat].notna()]
    for x in g.itertuples():
        sub=tp[tp.is_fav==x.is_fav]; w=tam_weights(sub.S.values,sub['T'].values,sub.fav.values,sub.dog.values,x.S,x.T,2.5,5.0)
        v=getattr(x,'b_'+stat)*sub['r_'+stat].values
        if stat=='receptions': v=np.round(v)
        y=getattr(x,stat)
        for L in grid[stat]:
            p=float((w*(v>=L)).sum())
            if 0.03<p<0.97: out.append(dict(role=role,stat=stat,L=L,p=p,y=int((0 if pd.isna(y) else y)>=L),game=x.game_id,naive=float((v>=L).mean())))
O=pd.DataFrame(out); O.to_parquet('prop_validation.parquet')
br=lambda c,X:float(np.mean((X[c]-X.y)**2))
print("events",len(O),"player-games",O.groupby(['role','stat']).game.nunique().sum())
print("ALL: pred",round(O.p.mean(),3),"obs",round(O.y.mean(),3),"Brier model",round(br('p',O),4),"| unweighted-ratio (no game script)",round(br('naive',O),4))
for k,X in O.groupby(['role','stat']): print(f"  {k[0]:4s}{k[1]:16s} n={len(X):5d} pred={X.p.mean():.3f} obs={X.y.mean():.3f} Brier={br('p',X):.4f} noscript={br('naive',X):.4f}")
O['bin']=pd.cut(O.p,[0,.2,.4,.5,.6,.7,.8,.9,1])
print(O.groupby('bin',observed=True).agg(n=('y','size'),pred=('p','mean'),obs=('y','mean')).round(3).to_string())
# game-clustered bootstrap of obs-pred in the 0.6-0.9 band (where alt-line favourites live)
H=O[O.p.between(.6,.9)]; gs=H.assign(r=H.y-H.p).groupby('game').r.agg(['sum','count']); s,c=gs['sum'].values,gs['count'].values
bs=[s[i].sum()/c[i].sum() for i in (rng.integers(0,len(s),len(s)) for _ in range(1000))]
print("0.6-0.9 band: obs-pred",round(H.y.mean()-H.p.mean(),3),"95%",np.round(np.percentile(bs,[2.5,97.5]),3),"n",len(H))
