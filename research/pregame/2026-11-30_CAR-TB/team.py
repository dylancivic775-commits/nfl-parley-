import os; HERE=os.path.dirname(os.path.abspath(__file__)); ROOT=os.path.abspath(os.path.join(HERE,'..','..','..')); DATA=os.path.join(ROOT,'data','raw')+os.sep; os.chdir(HERE)
import pandas as pd, numpy as np
p=pd.read_csv(DATA+'pbp_2026.csv.gz',low_memory=False)
p=p[(p.season_type=='REG')&p.play_type.isin(['pass','run'])&p.epa.notna()]
p['expl']=((p['pass']==1)&(p.yards_gained>=20))|((p.rush==1)&(p.yards_gained>=10))
p['neutral']=p.wp.between(0.2,0.8)&(p.game_seconds_remaining>120)
def agg(df,side):
    g=df.groupby(side)
    out=pd.DataFrame({'plays':g.size(),'epa':g.epa.mean(),'sr':g.success.mean(),
     'pass_epa':df[df['pass']==1].groupby(side).epa.mean(),'rush_epa':df[df.rush==1].groupby(side).epa.mean(),
     'expl':g.expl.mean(),'sack_rate':df[df.qb_dropback==1].groupby(side).sack.mean(),
     'neutral_proe':df[df.neutral].groupby(side).pass_oe.mean()})
    return out
off=agg(p,'posteam'); de=agg(p,'defteam')
games=p.groupby('posteam').week.nunique(); off['plays_pg']=off.plays/games
# red zone TD% per drive reaching RZ, 3rd down
rz=p[p.yardline_100<=20].groupby(['posteam','week','fixed_drive']).touchdown.max().groupby('posteam').mean()
td3=p[p.down==3]; c3=td3.groupby('posteam').third_down_converted.sum()/(td3.groupby('posteam').third_down_converted.sum()+td3.groupby('posteam').third_down_failed.sum())
off['rz_td']=rz; off['3d']=c3
rzd=p[p.yardline_100<=20].groupby(['defteam','week','fixed_drive']).touchdown.max().groupby('defteam').mean(); de['rz_td']=rzd
d3=td3.groupby('defteam').third_down_converted.sum()/(td3.groupby('defteam').third_down_converted.sum()+td3.groupby('defteam').third_down_failed.sum()); de['3d']=d3
R=lambda s,asc=False:s.rank(ascending=asc).astype(int)
for t in ['CAR','TB']:
    print(f"== {t} OFFENSE (rank of 32, 1=best)"); o=off.loc[t]
    for c in ['epa','sr','pass_epa','rush_epa','expl','rz_td','3d']: print(f"  {c:9s} {o[c]:+.3f}  rank {R(off[c])[t]}")
    print(f"  sack_rate {o.sack_rate:.3f} rank {R(off.sack_rate,True)[t]} | plays/g {o.plays_pg:.1f} rank {R(off.plays_pg)[t]} | neutral PROE {o.neutral_proe:+.3f}")
    print(f"== {t} DEFENSE"); d=de.loc[t]
    for c in ['epa','sr','pass_epa','rush_epa','expl','rz_td','3d']: print(f"  {c:9s} {d[c]:+.3f}  rank {R(de[c],True)[t]}")
    print(f"  sack_rate {d.sack_rate:.3f} rank {R(de.sack_rate)[t]}")
# last 5 games
for t in ['CAR','TB']:
    wk=sorted(p[p.posteam==t].week.unique())[-5:]
    q=p[p.week.isin(wk)]
    print(t,"last5 weeks",wk,"off EPA",round(q[q.posteam==t].epa.mean(),3),"def EPA",round(q[q.defteam==t].epa.mean(),3),"| season off",round(off.epa[t],3),"def",round(de.epa[t],3))
# opponent-adjusted (simple): off epa minus avg of opponents' def epa allowed vs league
lg=p.epa.mean()
for t in ['CAR','TB']:
    gp=p[p.posteam==t].groupby('week').agg(opp=('defteam','first'),e=('epa','mean'))
    adj=(gp.e-(gp.opp.map(de.epa)-lg)).mean()
    gd=p[p.defteam==t].groupby('week').agg(opp=('posteam','first'),e=('epa','mean'))
    adjd=(gd.e-(gd.opp.map(off.epa)-lg)).mean()
    print(t,"opp-adjusted off EPA",round(adj,3),"def EPA allowed",round(adjd,3))
