from pm2 import *
P=pd.read_parquet('pool2.parquet'); st=load(range(2018,2027))
# prior-only opponent ratios (defence allowed to position group, in-season prior games, n>=4)
opp=st.merge(st[['game_id','team']].drop_duplicates().rename(columns={'team':'opp'}),on='game_id'); opp=opp[opp.opp!=opp.team]
OR={}
for pos in ['QB','RB','WR','TE']:
    for c in ['passing_yards','rushing_yards','receiving_yards','receptions']:
        x=opp[opp.position==pos].groupby(['season','week','opp'])[c].sum().reset_index().sort_values(['season','week'])
        x['lg']=x.groupby('season')[c].transform(lambda s:s.expanding().mean().shift())
        x['pr']=x.groupby(['season','opp'])[c].transform(lambda s:s.expanding().mean().shift()); x['n']=x.groupby(['season','opp']).cumcount()
        x['ratio']=np.where(x.n>=4,x.pr/x.lg,np.nan); OR[(pos,c)]=x.set_index(['season','week','opp']).ratio
games=st[['game_id','team']].drop_duplicates()
P=P.merge(games.rename(columns={'team':'opp'}),on='game_id'); P=P[P.opp!=P.team]
RS=[(r,s) for r,(pos,k,rk,ss) in ROLES.items() for s in ss]
rng=np.random.default_rng(0); rows=[]
for test in (2024,2025,2026):
    for role,stat in RS:
        pos=ROLES[role][0]; ms=METHODS+(['workload'] if stat=='receiving_yards' else [])
        rc=[f"r_{m}_{stat}" for m in ms]; bc=[f"b_{m}_{stat}" for m in ms]
        tr=P[(P.role==role)&(P.season<test)].dropna(subset=rc)
        te=P[(P.role==role)&(P.season==test)].dropna(subset=bc)
        te=te[te[f"b_season_{stat}"]>FLOOR[stat]]
        orr=OR[(pos,stat)]
        for fav in (True,False):
            sub=tr[tr.is_fav==fav]; T_=te[te.is_fav==fav]
            for x in T_.itertuples():
                w=weights(sub,x.S,x.T,(test,role,stat,fav)); y=getattr(x,stat)
                o=orr.get((x.season,x.week,x.opp),np.nan); o=1.0 if pd.isna(o) else o
                sb=getattr(x,f"b_season_{stat}")
                Ls=sorted({max(1,round(sb*f)) for f in (0.6,0.8,1.0,1.2,1.4)}) if stat=='receptions' else [round(sb*f/5)*5 or 5 for f in (0.6,0.8,1.0,1.2,1.4)]
                for m in ms:
                    r=sub[f"r_{m}_{stat}"].values; b=getattr(x,f"b_{m}_{stat}")
                    for K in ((0,.25,.5,.75,1.0) if m=='rec84' else (0,)):
                        v=b*(1+K*(o-1))*r; v=np.round(v) if stat=='receptions' else v
                        for L in Ls: rows.append((test,role,stat,m,K,L,float((w*(v>=L)).sum()),int(y>=L),x.game_id,fav))
                    if m=='rec84':  # no-game-script variant (uniform weights)
                        v=b*r; v=np.round(v) if stat=='receptions' else v
                        for L in Ls: rows.append((test,role,stat,'rec84_noscript',0,L,float((v>=L).mean()),int(y>=L),x.game_id,fav))
    print("done",test,len(rows),flush=True)
O=pd.DataFrame(rows,columns=['season','role','stat','m','K','L','p','y','game','fav']); O.to_parquet('nested.parquet')
