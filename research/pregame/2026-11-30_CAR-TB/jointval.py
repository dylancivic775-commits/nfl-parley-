from propmodel import *
st=load(range(2018,2026)); pool=build_pool(st)
pairs=[(('TE1',True,'receiving_yards'),('WR2',False,'receiving_yards')),(('WR1',True,'receiving_yards'),('TE1',True,'receiving_yards')),(('WR1',False,'receptions'),('TE1',False,'receiving_yards'))]
out=[]
for (ra,fa,sa),(rb,fb,sb) in pairs:
    A=pool[(pool.role==ra)&(pool.is_fav==fa)][['game_id','season','S','T','fav','dog','b_'+sa,'r_'+sa,sa]].rename(columns={'b_'+sa:'ba','r_'+sa:'ra',sa:'ya'})
    B=pool[(pool.role==rb)&(pool.is_fav==fb)][['game_id','b_'+sb,'r_'+sb,sb]].rename(columns={'b_'+sb:'bb','r_'+sb:'rb',sb:'yb'})
    J=A.merge(B,on='game_id').dropna(subset=['ra','rb']); tr=J[J.season<=2024]; te=J[(J.season==2025)&(J.ba>FLOOR[sa])&(J.bb>FLOOR[sb])]
    for x in te.itertuples():
        w=tam_weights(tr.S.values,tr['T'].values,tr.fav.values,tr.dog.values,x.S,x.T,2.5,5.0)
        va=x.ba*tr.ra.values; vb=x.bb*tr.rb.values
        if sa=='receptions': va=np.round(va)
        for ka in (0.8,1.0):
            for kb in (0.8,1.0):
                La=np.ceil(x.ba*ka); Lb=np.ceil(x.bb*kb)   # UNDER both: stat < L
                ua=va<La; ub=vb<Lb; pj=float((w*(ua&ub)).sum()); pi=float((w*ua).sum()*(w*ub).sum())
                y=int((np.nan_to_num(x.ya)<La)&(np.nan_to_num(x.yb)<Lb)); out.append(dict(pair=f"{ra}{'F' if fa else 'D'}-{rb}{'F' if fb else 'D'}",pj=pj,pi=pi,y=y,g=x.game_id))
O=pd.DataFrame(out)
for k,X in O.groupby('pair'):
    print(f"{k:12s} n={len(X)} games={X.g.nunique()} pred_joint={X.pj.mean():.3f} pred_indep={X.pi.mean():.3f} obs={X.y.mean():.3f}  Brier joint={np.mean((X.pj-X.y)**2):.4f} indep={np.mean((X.pi-X.y)**2):.4f}")
print("ALL obs-pred joint",round(O.y.mean()-O.pj.mean(),3),"indep",round(O.y.mean()-O.pi.mean(),3))
