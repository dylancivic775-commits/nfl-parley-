import os; os.chdir(os.path.dirname(os.path.abspath(__file__)))
exec(open('price.py').read().split("# ---- props ----")[0])
opp=st.merge(st[['game_id','team']].drop_duplicates().rename(columns={'team':'opp'}),on='game_id'); opp=opp[(opp.opp!=opp.team)&(opp.season==2026)]
def oratio(defteam,pos,c):
    x=opp[opp.position==pos].groupby(['week','opp'])[c].sum().reset_index(); lg=x[c].mean(); return x[x.opp==defteam][c].mean()/lg
K={'passing_yards':.5,'receiving_yards':.5,'receptions':.25,'rushing_yards':0}
POS={'QB':'QB','RB1':'RB','WR1':'WR','WR2':'WR','TE1':'TE'}
exec("FD="+open('price.py').read().split("FD=")[1].split("drops=")[0])
drops={'Baker Mayfield':(7,8)}
rows=[];rng=np.random.default_rng(9)
for name,role,fav,stat,ladder in FD:
    team='TB' if fav else 'CAR'; dteam='CAR' if fav else 'TB'
    b0,logs,n=base(name,stat,drops.get(name,())); orr=oratio(dteam,POS[role],stat); b=b0*(1+K[stat]*(orr-1))
    sub=pool[(pool.role==role)&(pool.is_fav==fav)&pool['r_'+stat].notna()]
    ww=tam_weights(sub.S.values,sub['T'].values,sub.fav.values,sub.dog.values,S,T,2.5,5.0); rr=sub['r_'+stat].values
    lv=np.array(logs,float); wv=0.84**np.arange(len(lv))[::-1]
    def P(bb,Lc,ix=None):
        r=rr if ix is None else rr[ix]; w_=ww if ix is None else ww[ix]; v=bb*r; v=np.round(v) if stat=='receptions' else v
        return (w_*(v>=Lc)).sum()/w_.sum()
    for L,a in ladder:
        Lc=L if float(L).is_integer() else np.ceil(L); p=P(b,Lc); i=imp(a)
        bs=[]
        for _ in range(250):
            ix=rng.integers(0,len(sub),len(sub)); jx=rng.integers(0,len(lv),len(lv)); bb=np.dot(lv[jx],wv)/wv.sum()*(1+K[stat]*(orr-1)); bs.append(P(bb,Lc,ix))
        lo,hi=np.percentile(bs,[5,95])
        two=not float(L).is_integer()
        fair_mid=0.5 if two else (i/1.045+(1-(1-i)*1.10))/2
        for side in (['over','under'] if two else ['over']):
            pp=p if side=='over' else 1-p; lo_,hi_=(lo,hi) if side=='over' else (1-hi,1-lo); fm=fair_mid
            rows.append(dict(sel=f"{name.split()[-1] if name!='Chris Godwin Jr.' else 'Godwin'} {side if two else ''} {('O' if side=='over' else 'U')+str(L) if two else str(int(L))+'+'} {stat.split('_')[0][:4]}".replace('  ',' '),
              odds=a if side=='over' else -113,opp_ratio=round(orr,2),base=f"{b0:.1f}->{b:.1f}",p=round(pp,3),p90=f"{lo_:.2f}-{hi_:.2f}",fair=round(fm,3),
              ev=round(pp/(i if side=='over' else imp(-113))-1,3),ev_p90lo=round(lo_/(i if side=='over' else imp(-113))-1,3),hits=f"{int((lv>=Lc).sum()) if side=='over' else int((lv<Lc).sum())}/{len(lv)}"))
O=pd.DataFrame(rows); O.to_csv('props_priced_oppadj.csv',index=False)
pd.set_option('display.width',250); print(O.sort_values('ev',ascending=False).to_string(index=False))
