from propmodel import *
st=load(range(2018,2027))
grp={'QB':('QB','passing_yards'),'RBr':('RB','rushing_yards'),'WRy':('WR','receiving_yards'),'WRn':('WR','receptions'),'TEy':('TE','receiving_yards'),'TEn':('TE','receptions'),'RBy':('RB','receiving_yards'),'RBn':('RB','receptions')}
opp=st.merge(st[['game_id','team']].drop_duplicates().rename(columns={'team':'opp'}),on='game_id'); opp=opp[opp.opp!=opp.team]
A=[]
for k,(pos,c) in grp.items():
    x=opp[opp.position==pos].groupby(['season','week','opp'])[c].sum().reset_index().sort_values(['season','week'])
    x['lg']=x.groupby('season')[c].transform(lambda s:s.expanding().mean().shift())
    x['prior']=x.groupby(['season','opp'])[c].transform(lambda s:s.expanding().mean().shift()); x['n']=x.groupby(['season','opp']).cumcount()
    x['ratio']=np.where(x.n>=4,x.prior/x.lg,np.nan); x['k']=k; A.append(x[['season','week','opp','k','ratio']])
A=pd.concat(A); A.to_parquet('opp_ratios.parquet')
if __name__=="__main__":
    pool=build_pool(st[st.season<=2025]); train=pool[pool.season<=2024]; test=pool[pool.season==2025]
    mapk={('QB','passing_yards'):'QB',('RB1','rushing_yards'):'RBr',('WR1','receiving_yards'):'WRy',('WR2','receiving_yards'):'WRy',('WR1','receptions'):'WRn',('WR2','receptions'):'WRn',('TE1','receiving_yards'):'TEy',('TE1','receptions'):'TEn'}
    games=st[['game_id','team']].drop_duplicates(); test=test.merge(games.rename(columns={'team':'opp'}),on='game_id'); test=test[test.opp!=test.team]
    grid={'passing_yards':[175,200,225,250,275],'rushing_yards':[30,40,50,60,70,80],'receiving_yards':[20,30,40,50,60,70],'receptions':[2,3,4,5,6]}
    out=[]
    for (role,stat),kk in mapk.items():
        g=test[(test.role==role)&test['b_'+stat].notna()&(test['b_'+stat]>FLOOR[stat])].merge(A[A.k==kk],on=['season','week','opp']).dropna(subset=['ratio']).sample(frac=1,random_state=2).head(220)
        tp=train[(train.role==role)&train['r_'+stat].notna()]
        for x in g.itertuples():
            sub=tp[tp.is_fav==x.is_fav]; w=tam_weights(sub.S.values,sub['T'].values,sub.fav.values,sub.dog.values,x.S,x.T,2.5,5.0); r=sub['r_'+stat].values
            y=getattr(x,stat); y=0 if pd.isna(y) else y
            for K in (0,.25,.5,.75,1.0):
                b=getattr(x,'b_'+stat)*(1+K*(x.ratio-1)); v=b*r; v=np.round(v) if stat=='receptions' else v
                for L in grid[stat]:
                    p=float((w*(v>=L)).sum()); out.append(dict(stat=stat,role=role,K=K,L=L,p=p,y=int(y>=L),game=x.game_id))
    O=pd.DataFrame(out); O=O[O.groupby(['game','role','stat','L']).p.transform(lambda s:s.between(.03,.97).all())]
    print("Brier by opponent-adjustment strength K (0=none,1=full):")
    print(O.groupby('K').apply(lambda X:np.mean((X.p-X.y)**2)).round(5).to_string())
    print(O.groupby(['stat','K']).apply(lambda X:np.mean((X.p-X.y)**2)).unstack().round(5).to_string())
    # paired bootstrap K=0.5 vs 0
    a=O[O.K==0].reset_index(drop=True); b=O[O.K==0.5].reset_index(drop=True); diff=((b.p-b.y)**2-(a.p-a.y)**2); gg=a.game.values
    df=pd.DataFrame({'g':gg,'d':diff}).groupby('g').d.agg(['sum','count']); s,c=df['sum'].values,df['count'].values; rng=np.random.default_rng(1)
    bs=[s[i].sum()/c[i].sum() for i in (rng.integers(0,len(s),len(s)) for _ in range(1000))]
    print("K=0.5 minus K=0 Brier:",round(diff.mean(),5),"95%",np.round(np.percentile(bs,[2.5,97.5]),5))
