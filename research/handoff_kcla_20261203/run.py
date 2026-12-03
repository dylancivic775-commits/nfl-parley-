exec(open('core.py').read())
import sys; sys.path.insert(0,'/tmp/claude-0/-home-user/17df9d02-dbc2-5d04-a349-cf2781ed3860/scratchpad/nfltam')
fair=lambda p:("+%d"%round(100*(1-p)/p) if p<0.5 else "%d"%round(-100*p/(1-p))) if 0<p<1 else "-"
P=[('Patrick Mahomes','KC','QB','passing_yards',[175,200,225,250,275,300]),('Matthew Stafford','LA','QB','passing_yards',[175,200,225,250,275,300]),
   ('Kenneth Walker III','KC','RB','rushing_yards',[30,40,50,60,70,80]),('Emmett Johnson','KC','RB','rushing_yards',[10,20,30,40]),
   ('Kyren Williams','LA','RB','rushing_yards',[30,40,50,60,70]),('Blake Corum','LA','RB','rushing_yards',[20,30,40,50,60]),
   ('Travis Kelce','KC','TE','receiving_yards',[20,30,40,50,60,70]),('Travis Kelce','KC','TE','receptions',[2,3,4,5,6]),
   ('Rashee Rice','KC','WR','receiving_yards',[20,30,40,50,60,70]),('Rashee Rice','KC','WR','receptions',[2,3,4,5,6]),
   ('Xavier Worthy','KC','WR','receiving_yards',[10,20,30,40,50]),('Xavier Worthy','KC','WR','receptions',[1,2,3,4]),
   ('Emmett Johnson','KC','RB','receiving_yards',[10,20,30,40]),('Noah Gray','KC','TE','receiving_yards',[10,20,30]),
   ('Kyren Williams','LA','RB','receiving_yards',[10,20,30,40]),('Kyren Williams','LA','RB','receptions',[2,3,4,5]),
   ('Tyler Higbee','LA','TE','receiving_yards',[10,20,30,40,50]),('Tyler Higbee','LA','TE','receptions',[2,3,4,5]),
   ('Konata Mumpfield','LA','WR','receiving_yards',[10,20,30,40,50]),('Konata Mumpfield','LA','WR','receptions',[1,2,3,4]),
   ('Colby Parkinson','LA','TE','receiving_yards',[10,20,30])]
rows=[];proj=[]
for name,team,pos,stat,ths in P:
    tot,info=sim(name,team,stat,pos)
    if tot is None: proj.append(dict(player=name,stat=stat,note='<4 games')); continue
    x=A[(A.name==name)&(A.season==2026)].sort_values('week'); last4=list(x[stat].tail(4).astype(int))
    proj.append(dict(player=name,team=team,stat=stat,games=info['games'],proj_opp=info['opp_mu'],median=round(info['median'],1),p10=round(info['p10'],1),p90=round(info['p90'],1),season_avg=info['season_mean'],last4=last4))
    for t in ths:
        p=float((tot>=t).mean()); rows.append(dict(player=name,stat=stat,line=f"{t}+",p=round(p,3),fair_odds=fair(p)))
import pandas as pd; pd.set_option('display.width',250,'display.max_colwidth',40)
Pj=pd.DataFrame(proj); R=pd.DataFrame(rows); Pj.to_csv('projections.csv',index=False); R.to_csv('curves.csv',index=False)
print(Pj.to_string(index=False))
W=R.pivot_table(index=['player','stat'],columns='line',values='p',aggfunc='first'); print(R.groupby(['player','stat']).apply(lambda g:'  '.join(f"{a}:{p:.0%}({o})" for a,p,o in zip(g.line,g.p,g.fair_odds))).to_string())
from nfl_tam import price
F,D,w=price(1.5,43.5); w=w/w.sum(); m=F-D; t=F+D
print(f"\nGAME (analog model, KC fav 1.5, total 43.5): KC {(w*F).sum():.1f}-LA {(w*D).sum():.1f} | KC win {(w*(m>0)).sum()+(w*(m==0)).sum()/2:.3f} | KC -1.5 cover {(w*(m>1.5)).sum():.3f} | Over 43.5 {(w*(t>43.5)).sum():.3f}")
imp=lambda a:100/(a+100) if a>0 else -a/(-a+100); a,b=imp(-116),imp(-102); print(f"market no-vig KC ML {a/(a+b):.3f}")
