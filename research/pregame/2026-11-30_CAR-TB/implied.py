from propmodel import *
pool=build_pool(load(range(2018,2026)))
for name,role,fav,stat,L,mb in [('Otton','TE1',True,'receiving_yards',25,17.9),('Coker','WR2',False,'receiving_yards',45,37.9),('Waller','TE1',False,'receiving_yards',29,42.8),('Egbuka','WR1',True,'receiving_yards',39,34.8),('McMillan','WR1',False,'receptions',5,5.3)]:
    sub=pool[(pool.role==role)&(pool.is_fav==fav)&pool['r_'+stat].notna()]
    ww=tam_weights(sub.S.values,sub['T'].values,sub.fav.values,sub.dog.values,3.0,43.5,2.5,5.0); rr=sub['r_'+stat].values
    for b in np.arange(1,120,0.1):
        v=b*rr; v=np.round(v) if stat=='receptions' else v
        if (ww*(v>=L)).sum()>=0.5: print(f"{name} line {L}: market-implied mean {b:.1f} vs model mean {mb}"); break
