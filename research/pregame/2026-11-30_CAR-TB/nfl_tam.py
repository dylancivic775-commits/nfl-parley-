"""NFL analog model (TAM). Usage: python3 nfl_tam.py FAV DOG SPREAD TOTAL  e.g. SEA SF 1.5 41.5
Weights past games (2011-2026, 15 seasons) by similarity in spread/total (bandwidths 2.5/5.0, tuned 2012-15),
tilted so expected scores match the market's implied team totals. Research only."""
import os, sys, numpy as np, pandas as pd, warnings; warnings.filterwarnings("ignore")
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from nfl_val import d
from tam import tam_weights
def price(S,T,season=2026):
    tr=d[(d.season<=season)&(d.season>=season-15)]
    F,D=tr.fav.values,tr.dog.values; w=tam_weights(tr.S.values,tr['T'].values,F,D,S,T,2.5,5.0); return F,D,w
if __name__=="__main__":
    fav,dog,S,T=sys.argv[1],sys.argv[2],float(sys.argv[3]),float(sys.argv[4])
    F,D,w=price(S,T); m=F-D; t=F+D; P=lambda k:float((w*k).sum())
    print(f"{fav} {(w*F).sum():.1f} - {dog} {(w*D).sum():.1f} | {fav} win {P(m>0)+P(m==0)/2:.3f} | {fav} -{S:g} cover {P(m>S)/(1-P(m==S)):.3f} | over {T:g} {P(t>T)/(1-P(t==T)):.3f}")
    for L in (S-4,S-1,S+1,S+4): print(f"  {fav} -{L:g}: {P(m>L):.3f}",end="")
    print(); pairs=pd.DataFrame({"f":F,"d":D,"w":w}).groupby(["f","d"]).w.sum().nlargest(5)
    print("  likely finals:",[(f"{a}-{b}",round(v,3)) for (a,b),v in pairs.items()])
