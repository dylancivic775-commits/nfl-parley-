"""Tilted analog model (TAM): weights = Gaussian kernel in (spread S, total T) over prior games (favourite perspective),
exponentially tilted so weighted mean fav/dog scores equal the target market expectations mu_f=(T+S)/2, mu_d=(T-S)/2.
Discrete support, key numbers, OT finals and team-score dependence come from history."""
import numpy as np
from scipy.stats import norm, multivariate_normal
def tam_weights(trS,trT,trF,trD,S,T,hS,hT,tilt=True):
    w=np.exp(-0.5*((trS-S)/hS)**2-0.5*((trT-T)/hT)**2); w/=w.sum()
    if not tilt: return w
    mf,md=(T+S)/2,(T-S)/2; a=b=0.0; F=trF-mf; D=trD-md
    for _ in range(50):
        e=w*np.exp(np.clip(a*F+b*D,-50,50)); e/=e.sum()
        g=np.array([(e*F).sum(),(e*D).sum()])
        if np.abs(g).max()<1e-6: break
        cF=(e*F*F).sum()-(e*F).sum()**2; cD=(e*D*D).sum()-(e*D).sum()**2; cFD=(e*F*D).sum()-(e*F).sum()*(e*D).sum()
        H=np.array([[cF,cFD],[cFD,cD]])+1e-9*np.eye(2); step=np.linalg.solve(H,g); a-=step[0]; b-=step[1]
    return e
def events(S,T):
    mf,md=(T+S)/2,(T-S)/2; ev=[]
    for k in (-10.5,-6.5,-3.5,-0.5,0.5,3.5,6.5,10.5): ev.append(("fav_margin_gt",S+k))
    for k in (-10.5,-6.5,-3.5,-0.5,0.5,3.5,6.5,10.5): ev.append(("total_gt",T+k))
    for k in (-7.5,-3.5,0.5,3.5,7.5): ev+= [("fav_gt",round(mf)+k),("dog_gt",round(md)+k)]
    # joint (SGP-style)
    ev+= [("J_cover_under",(S,T)),("J_cover_dogunder",(S-5,round(md)+1)),("J_favover_dogunder",(round(mf)-6,round(md)+3)),("J_cover_dogunder_under",(S-5,round(md)+1,T+7))]
    return ev
def hit(kind,line,F,D):
    if kind=="fav_margin_gt": return (F-D)>line
    if kind=="total_gt": return (F+D)>line
    if kind=="fav_gt": return F>line
    if kind=="dog_gt": return D>line
    if kind=="J_cover_under": s,t=line; return ((F-D)>s)&((F+D)<t)
    if kind=="J_cover_dogunder": s,dl=line; return ((F-D)>s)&(D<dl)
    if kind=="J_favover_dogunder": fl,dl=line; return (F>fl)&(D<dl)
    if kind=="J_cover_dogunder_under": s,dl,t=line; return ((F-D)>s)&(D<dl)&((F+D)<t)
def normal_prob(kind,line,S,T,sm,st,sf,sd,rho_fd):
    # continuous baseline: (F,D) bivariate normal with means mu, sds sf/sd, corr rho_fd (like the reviewed sim)
    mf,md=(T+S)/2,(T-S)/2
    cov=np.array([[sf*sf,rho_fd*sf*sd],[rho_fd*sf*sd,sd*sd]])
    if kind=="fav_margin_gt": v=sf*sf+sd*sd-2*cov[0,1]; return 1-norm.cdf(line,mf-md,np.sqrt(v))
    if kind=="total_gt": v=sf*sf+sd*sd+2*cov[0,1]; return 1-norm.cdf(line,mf+md,np.sqrt(v))
    if kind=="fav_gt": return 1-norm.cdf(line,mf,sf)
    if kind=="dog_gt": return 1-norm.cdf(line,md,sd)
    # joint via MC (seeded)
    rng=np.random.default_rng(7); X=rng.multivariate_normal([mf,md],cov,size=20000); F,D=X[:,0],X[:,1]
    return hit(kind,line,F,D).mean()
