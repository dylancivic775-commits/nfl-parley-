import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))  # repo root (worktree `data` symlink -> main checkout data)
PARENT = os.path.abspath(os.path.join(HERE, '..'))                   # tam.py, nfl_val.py live here
R = os.path.join(ROOT, 'data', 'raw') + os.sep
PBP = os.path.join(ROOT, 'data', 'research', 'raw', 'pbp') + os.sep
sys.path.insert(0, PARENT)
os.chdir(HERE)  # write/read parquet files here
import pandas as pd, numpy as np
st=pd.concat([pd.read_csv(R+f'stats_player_week_{y}.csv',low_memory=False,usecols=['player_id','player_display_name','position','season','week','season_type','team','targets','receiving_yards']) for y in range(2018,2026)])
st=st[st.season_type=='REG']; st['targets']=st.targets.fillna(0)
# 1) missing zero-stat games: snap rows (>=50% offense) for WR/TE with no stats row
sn=pd.concat([pd.read_csv(R+f'snap_counts_{y}.csv',low_memory=False,usecols=['season','week','game_type','player','position','team','offense_pct']) for y in (2024,2025)])
sn=sn[(sn.game_type=='REG')&sn.position.isin(['TE','WR'])&(sn.offense_pct>=0.5)]
m=sn.merge(st[['season','week','team','player_display_name']].rename(columns={'player_display_name':'player'}),on=['season','week','team','player'],how='left',indicator=True)
print("WR/TE games with >=50% snaps but no stats row (2024-25):",int((m._merge=='left_only').sum()),"of",len(m),f"= {(m._merge=='left_only').mean():.2%} (name-matching noise included)")
# 2) TE1 target-share persistence after a drop
team=st.groupby(['season','week','team']).targets.sum().rename('tt').reset_index(); x=st[st.position=='TE'].merge(team,on=['season','week','team'])
x=x.sort_values(['season','player_id','week']); rows=[]
for (s,p),g in x.groupby(['season','player_id']):
    t=g.targets.values; tt=g.tt.values
    for j in range(8,len(g)):
        early=t[:j-4].sum()/tt[:j-4].sum(); rec=t[j-4:j].sum()/tt[j-4:j].sum()
        if early>=0.15: rows.append((early,rec,t[j]/tt[j],tt[j]))
D=pd.DataFrame(rows,columns=['early','recent','next','tt'])
import numpy.linalg as la
X=np.c_[np.ones(len(D)),D.early,D.recent]; b=la.lstsq(X,D['next'],rcond=None)[0]
print(f"TE (early share>=15%) n={len(D)}: next_share = {b[0]:.3f} + {b[1]:.2f}*early + {b[2]:.2f}*recent")
dr=D[D.recent<=0.70*D.early]; print(f"  after a >=30% drop (n={len(dr)}): mean early {dr.early.mean():.3f}, recent {dr.recent.mean():.3f}, NEXT {dr.next.mean():.3f}")
print(f"  Otton analogue: early 0.185, recent(last4 incl wk8 zero) -> predicted next share {b[0]+b[1]*0.185+b[2]*0.11:.3f}")
