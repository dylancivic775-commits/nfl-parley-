import os; os.chdir(os.path.dirname(os.path.abspath(__file__)))
exec(open('price2.py').read().split("rows=[];rng")[0])
C=[('Cade Otton','TE1',True,'receiving_yards',24.5,'under'),('Jalen Coker','WR2',False,'receiving_yards',44.5,'under'),('Darren Waller','TE1',False,'receiving_yards',28.5,'over'),
   ('Emeka Egbuka','WR1',True,'receiving_yards',38.5,'under'),('Tetairoa McMillan','WR1',False,'receptions',5,'over'),('Baker Mayfield','QB',True,'passing_yards',203.5,'under'),('Bryce Young','QB',False,'passing_yards',235.5,'over')]
rows=[]
for name,role,fav,stat,L,side in C:
    dteam='CAR' if fav else 'TB'; b0,logs,n=base(name,stat,drops.get(name,())); orr=oratio(dteam,POS[role],stat)
    smean=float(np.mean(logs)); adj=lambda b:b*(1+K[stat]*(orr-1))
    sub=pool[(pool.role==role)&(pool.is_fav==fav)&pool['r_'+stat].notna()]
    ww=tam_weights(sub.S.values,sub['T'].values,sub.fav.values,sub.dog.values,S,T,2.5,5.0); rr=sub['r_'+stat].values
    fm=(sub.fav-sub.dog).values; tt=(sub.fav+sub.dog).values
    Lc=L if float(L).is_integer() else np.ceil(L)
    def P(b,mask=None):
        v=b*rr; v=np.round(v) if stat=='receptions' else v; hit=(v>=Lc) if side=='over' else (v<Lc)
        w=ww if mask is None else ww*mask; return float((w*hit).sum()/w.sum())
    r=dict(sel=f"{name.split()[-1]} {side} {L}",model=P(adj(b0)),season_base=P(adj(smean)),base_m10=P(adj(b0)*0.9),base_p10=P(adj(b0)*1.1),no_opp=P(b0),
       TB_lead7=P(adj(b0),fm>=7),CAR_wins=P(adj(b0),fm<0),low_tot=P(adj(b0),tt<=37),high_tot=P(adj(b0),tt>=51))
    rows.append(r)
O=pd.DataFrame(rows).set_index('sel').round(3); O['min']=O.min(axis=1); O['max']=O.max(axis=1)
pd.set_option('display.width',250); print(O.to_string())
O.to_csv('stress.csv')
