import sys, json
import os; HERE=os.path.dirname(os.path.abspath(__file__)); ROOT=os.path.abspath(os.path.join(HERE,'..','..','..')); DATA=os.path.join(ROOT,'data','raw')+os.sep; os.chdir(HERE)
sys.path.insert(0,HERE)
import numpy as np, pandas as pd
from tam import tam_weights, events, hit, normal_prob
g=pd.read_csv(DATA+"games.csv")
d=g[g.home_score.notna()&g.spread_line.notna()&g.total_line.notna()].copy()
fh=d.spread_line>=0; d['S']=d.spread_line.abs(); d['T']=d.total_line
d['fav']=np.where(fh,d.home_score,d.away_score).astype(int); d['dog']=np.where(fh,d.away_score,d.home_score).astype(int)
d['mu_f']=(d['T']+d.S)/2; d['mu_d']=(d['T']-d.S)/2
imp=lambda a: np.where(a>0,100/(a+100),-a/(-a+100))
# market no-vig cover/over where odds exist (fav cover prob)
fo=np.where(fh,d.home_spread_odds,d.away_spread_odds); do=np.where(fh,d.away_spread_odds,d.home_spread_odds)
d['mkt_cover']=imp(fo)/(imp(fo)+imp(do)); d['mkt_over']=imp(d.over_odds)/(imp(d.over_odds)+imp(d.under_odds))
d=d.sort_values(['season','week']).reset_index(drop=True)
def run(seasons,hS,hT,models=("TAM","TAM_indep","NORMAL")):
    out=[]
    for ts in seasons:
        tr=d[(d.season<ts)&(d.season>=ts-15)]; te=d[d.season==ts]
        trS,trT,trF,trD=tr.S.values,tr['T'].values,tr.fav.values,tr.dog.values
        sf=np.std(tr.fav-tr.mu_f); sd=np.std(tr.dog-tr.mu_d); rho=np.corrcoef(tr.fav-tr.mu_f,tr.dog-tr.mu_d)[0,1]
        for _,x in te.iterrows():
            S,T=x.S,x['T']; w=tam_weights(trS,trT,trF,trD,S,T,hS,hT)
            pf=np.bincount(trF,weights=w,minlength=90); pd_=np.bincount(trD,weights=w,minlength=90)
            Fg,Dg=np.meshgrid(np.arange(90),np.arange(90),indexing="ij")
            for kind,line in events(S,T):
                y=bool(hit(kind,line,np.array([x.fav]),np.array([x.dog]))[0])
                r=dict(season=ts,game=x.game_id,kind=kind,line=str(line),y=y,T=T,S=S)
                r["TAM"]=float((w*hit(kind,line,trF,trD)).sum())
                r["TAM_indep"]=float((np.outer(pf,pd_)*hit(kind,line,Fg,Dg)).sum()) if kind.startswith("J_") else r["TAM"]
                r["NORMAL"]=float(normal_prob(kind,line,S,T,None,None,sf,sd,rho))
                out.append(r)
    return pd.DataFrame(out)
def sc(df,c):
    p=np.clip(df[c].values,1e-4,1-1e-4); y=df.y.values.astype(float)
    return round(float(np.mean((p-y)**2)),5),round(float(-np.mean(y*np.log(p)+(1-y)*np.log(1-p))),5)
def bd(df,a,b,n=800):
    per=df.assign(x=(df[a]-df.y)**2-(df[b]-df.y)**2).groupby('game').x.agg(['sum','count']); s,c=per['sum'].values,per['count'].values
    r=np.random.default_rng(3); v=[s[i].sum()/c[i].sum() for i in (r.integers(0,len(s),len(s)) for _ in range(n))]
    return round(float(s.sum()/c.sum()),5),[round(float(np.percentile(v,2.5)),5),round(float(np.percentile(v,97.5)),5)]
if __name__=="__main__":
    st=sys.argv[1]
    if st=="tune":
        res={}
        for hS in (1.0,1.5,2.5):
            for hT in (2.0,3.0,5.0):
                df=run(range(2012,2016),hS,hT,models=("TAM",)); res[f"{hS}_{hT}"]=sc(df,"TAM"); print(hS,hT,res[f"{hS}_{hT}"],flush=True)
        best=min(res,key=lambda k:res[k][0]); json.dump({"grid":res,"best":best},open("nfl_tune.json","w")); print("best",best)
    if st=="validate" or st=="holdout":
        hS,hT=map(float,json.load(open("nfl_tune.json"))["best"].split("_"))
        seasons=range(2016,2021) if st=="validate" else range(2021,2026)
        df=run(seasons,hS,hT); df.to_parquet(f"nfl_{st}.parquet")
        print(st,"n",len(df),"games",df.game.nunique(),"ALL",{c:sc(df,c) for c in ("TAM","TAM_indep","NORMAL")})
        for nm,sub in [("marginal",df[~df.kind.str.startswith("J_")]),("joint",df[df.kind.str.startswith("J_")]),("spread events",df[df.kind=="fav_margin_gt"]),("total events",df[df.kind=="total_gt"]),("team totals",df[df.kind.isin(["fav_gt","dog_gt"])])]:
            print(f" {nm:14s} n={len(sub):6d}",{c:sc(sub,c) for c in ("TAM","NORMAL")}," TAM-NORMAL",bd(sub,"TAM","NORMAL"), " TAM-INDEP",bd(sub,"TAM","TAM_indep") if nm=="joint" else "")
        df['bin']=pd.cut(df.TAM,[0,.1,.2,.3,.4,.5,.6,.7,.8,.9,1]); print(df.groupby('bin',observed=True).agg(n=('y','size'),pred=('TAM','mean'),obs=('y','mean')).round(3).T)
