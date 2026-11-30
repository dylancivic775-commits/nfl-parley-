import os; os.chdir(os.path.dirname(os.path.abspath(__file__)))
from propmodel import *
import json
st=load(range(2018,2027)); pool=build_pool(st[st.season<=2025])
s26=st[st.season==2026]
def base(name,stat,drop_weeks=()):
    x=s26[(s26.player_display_name==name)&~s26.week.isin(drop_weeks)].sort_values('week'); v=x[stat].fillna(0).values
    w=0.84**np.arange(len(v))[::-1]; return float(np.dot(v,w)/w.sum()), list(v.astype(int)), len(v)
imp=lambda a:100/(a+100) if a>0 else -a/(-a+100)
S,T=3.0,43.5
# ---- game model (TAM) ----
F,D,w=None,None,None
from nfl_tam import price as tprice
F,D,w=tprice(S,T); w=w/w.sum(); m=F-D; t=F+D; ess=w.sum()**2/(w**2).sum()
P=lambda k:float((w*k).sum())
g={'TB win':P(m>0)+P(m==0)/2,'TB -3 cover (push excl)':P(m>3)/(1-P(m==3)),'push at 3':P(m==3),'TB -3 win':P(m>3),'CAR +3 win':P(m<3),
   'Over 43.5':P(t>43.5),'TB pts':float((w*F).sum()),'CAR pts':float((w*D).sum()),'ESS':ess}
mk={'TB ML no-vig':imp(-178)/(imp(-178)+imp(150)),'TB -3 no-vig':imp(-120)/(imp(-120)+imp(100)),'Over no-vig':imp(-115)/(imp(-115)+imp(-105))}
print("GAME:",{k:round(v,3) for k,v in g.items()}); print("MARKET:",{k:round(v,3) for k,v in mk.items()})
q=np.percentile(m,[10,25,50,75,90]) if False else None
order=np.argsort(m); cw=np.cumsum(w[order]); print("TB margin pctiles 10/25/50/75/90:",[int(m[order][np.searchsorted(cw,p)]) for p in (.1,.25,.5,.75,.9)])
order=np.argsort(t); cw=np.cumsum(w[order]); print("Total pctiles 10/25/50/75/90:",[int(t[order][np.searchsorted(cw,p)]) for p in (.1,.25,.5,.75,.9)])
# ---- props ----
FD=[ # player, role, fav?, stat, line(>=), odds, two-sided?
 ('Bryce Young','QB',False,'passing_yards',[(175,-580),(200,-280),(225,-152),(235.5,-113)]),
 ('Baker Mayfield','QB',True,'passing_yards',[(150,-470),(175,-245),(200,-130),(203.5,-113)]),
 ('Chuba Hubbard','RB1',False,'rushing_yards',[(30,-1450),(40,-550),(50,-280)]),
 ('Bucky Irving','RB1',True,'rushing_yards',[(40,-1600),(50,-650),(60,-340)]),
 ('Tetairoa McMillan','WR1',False,'receiving_yards',[(20,-1400),(25,-750),(30,-490),(55.5,-113)]),
 ('Tetairoa McMillan','WR1',False,'receptions',[(3,-670),(4,-260),(5,-114)]),
 ('Jalen Coker','WR2',False,'receiving_yards',[(44.5,-113)]),
 ('Darren Waller','TE1',False,'receiving_yards',[(28.5,-113)]),
 ('Emeka Egbuka','WR1',True,'receiving_yards',[(10,-1600),(15,-700),(20,-440),(38.5,-113)]),
 ('Emeka Egbuka','WR1',True,'receptions',[(2,-1100),(3,-310),(4,-122)]),
 ('Chris Godwin Jr.','WR2',True,'receiving_yards',[(5,-1100),(10,-440),(15,-245)]),
 ('Chris Godwin Jr.','WR2',True,'receptions',[(2,-360),(3,-122),(4,198)]),
 ('Cade Otton','TE1',True,'receiving_yards',[(5,-1450),(10,-550),(15,-290),(24.5,-113)]),
 ('Cade Otton','TE1',True,'receptions',[(2,-440),(3,-140),(4,178)]),
]
drops={'Baker Mayfield':(7,8)}
rows=[]; rng=np.random.default_rng(9)
for name,role,fav,stat,ladder in FD:
    b,logs,n=base(name,stat,drops.get(name,()))
    lines=[L if float(L).is_integer() else L for L,_ in ladder]
    pr,ess_p=prob(pool,role,stat,b,fav,S,T,[np.ceil(L) if not float(L).is_integer() else L for L,_ in ladder],count=(stat=='receptions'))
    # bootstrap over pool rows + baseline uncertainty (resample player's own games)
    sub=pool[(pool.role==role)&(pool.is_fav==fav)&pool['r_'+stat].notna()]
    ww=tam_weights(sub.S.values,sub['T'].values,sub.fav.values,sub.dog.values,S,T,2.5,5.0); rr=sub['r_'+stat].values
    lv=np.array(logs,float); bs={L:[] for L,_ in ladder}
    for _ in range(300):
        ix=rng.integers(0,len(sub),len(sub)); jx=rng.integers(0,len(lv),len(lv)); wv=0.84**np.arange(len(lv))[::-1]
        bb=np.dot(lv[jx],wv)/wv.sum(); v=bb*rr[ix]; v=np.round(v) if stat=='receptions' else v
        for L,_ in ladder: Lc=np.ceil(L) if not float(L).is_integer() else L; bs[L].append((ww[ix]*(v>=Lc)).sum()/ww[ix].sum())
    for L,a in ladder:
        Lc=np.ceil(L) if not float(L).is_integer() else L; p=pr[Lc]; i=imp(a)
        fair_lo=i/1.045; fair_hi=1-(1-i)*1.10 if a<0 else i/1.045  # one-sided fair range
        if not float(L).is_integer(): fair_lo=fair_hi=0.5  # main line -113/-113 two-sided
        lo,hi=np.percentile(bs[L],[5,95])
        rows.append(dict(player=name,stat=stat.split('_')[0],line=(f"O{L}" if not float(L).is_integer() else f"{int(L)}+"),odds=a,base=round(b,1),n=n,
            p_model=round(p,3),p90=f"{lo:.2f}-{hi:.2f}",fd_imp=round(i,3),fair=f"{min(fair_lo,fair_hi):.3f}-{max(fair_lo,fair_hi):.3f}",
            edge_vs_fairmid=round(p-(fair_lo+fair_hi)/2,3),ev_cash=round(p/i-1,3),ess=round(ess_p),season_hits=f"{int((lv>=Lc).sum())}/{len(lv)}"))
Rr=pd.DataFrame(rows); Rr.to_csv('props_priced.csv',index=False)
pd.set_option('display.width',260); print(Rr.to_string(index=False))
json.dump({'game':g,'market':mk},open('game.json','w'),indent=1)
