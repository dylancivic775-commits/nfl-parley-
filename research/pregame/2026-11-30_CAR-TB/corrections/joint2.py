from pm2 import *
P=pd.read_parquet('pool2.parquet')
pairs=[(('TE1',True,'receiving_yards'),('WR2',False,'receiving_yards')),(('WR1',True,'receiving_yards'),('TE1',True,'receiving_yards')),(('WR1',False,'receptions'),('TE1',False,'receiving_yards'))]
rng=np.random.default_rng(2)
for test in (2025,2026):
  out=[]
  for (ra,fa,sa),(rb,fb,sb) in pairs:
    A=P[(P.role==ra)&(P.is_fav==fa)][['game_id','season','S','T','fav','dog',f'b_rec84_{sa}',f'r_rec84_{sa}',sa]]; A.columns=['game_id','season','S','T','fav','dog','ba','ra','ya']
    B=P[(P.role==rb)&(P.is_fav==fb)][['game_id',f'b_rec84_{sb}',f'r_rec84_{sb}',sb]]; B.columns=['game_id','bb','rb','yb']
    J=A.merge(B,on='game_id').dropna(subset=['ra','rb']); tr=J[J.season<test]; te=J[(J.season==test)&(J.ba>FLOOR[sa])&(J.bb>FLOOR[sb])]
    for x in te.itertuples():
        w=weights(tr,x.S,x.T,('j',test,ra,rb,fa,fb)); va=x.ba*tr.ra.values; vb=x.bb*tr.rb.values
        if sa=='receptions': va=np.round(va)
        for ka in (0.8,1.0):
            for kb in (0.8,1.0):
                La,Lb=np.ceil(x.ba*ka),np.ceil(x.bb*kb); ua,ub=va<La,vb<Lb
                out.append(dict(pair=f"{ra}{'F' if fa else 'D'}-{rb}{'F' if fb else 'D'}",pj=float((w*(ua&ub)).sum()),pi=float((w*ua).sum()*(w*ub).sum()),y=int((x.ya<La)&(x.yb<Lb)),g=x.game_id))
  O=pd.DataFrame(out); d=(O.pj-O.y)**2-(O.pi-O.y)**2; gg=pd.DataFrame({'g':O.g,'d':d}).groupby('g').d.agg(['sum','count']); s,c=gg['sum'].values,gg['count'].values
  bs=[s[i].sum()/c[i].sum() for i in (rng.integers(0,len(s),len(s)) for _ in range(1000))]
  print(f"{test}: n={len(O)} games={O.g.nunique()} pred_joint {O.pj.mean():.3f} indep {O.pi.mean():.3f} obs {O.y.mean():.3f}; Brier joint-indep {d.mean():+.5f} 95% {np.round(np.percentile(bs,[2.5,97.5]),5)}")
  for k,X in O.groupby('pair'): print(f"   {k:12s} n={len(X)} pj {X.pj.mean():.3f} pi {X.pi.mean():.3f} obs {X.y.mean():.3f}")
