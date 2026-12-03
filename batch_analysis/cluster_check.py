# 저장소 단위 군집 강건 표준오차
from pathlib import Path
from sources import EXPANSION_ISSUES, PROBABILITY_ISSUES
from types import SimpleNamespace
import numpy as np
import pandas as pd
from scipy import linalg, sparse, stats
from scipy.special import expit
from threadpoolctl import threadpool_limits
from analysis import Model,base_sample,load,CONTROL,OLD,B2
P=Path(__file__).resolve().parent

def fit(g,y):
    lin=(y=='log_hours_ever');term='z_'+B2
    m=Model(g.dropna(subset=[term]),y,['repo',*CONTROL],linear=lin)
    Y=m.frame[y].to_numpy(float)
    X=sparse.hstack([sparse.csr_matrix(m.frame[term].to_numpy()[:,None]),m.nuis],format='csr')
    b=np.zeros(X.shape[1])
    if lin:
        H=(X.T@X).toarray();b=linalg.solve(H,X.T@Y,assume_a='pos');err=Y-X@b
    else:
        for _ in range(80):
            fitted=expit(X@b);err=Y-fitted
            H=(X.T@X.multiply((fitted*(1-fitted))[:,None])).toarray()
            delta=linalg.solve(H,X.T@err,assume_a='pos')
            if np.max(np.abs(delta))<1e-9:break
            b+=delta
        else:raise ValueError('No convergence')
    v=linalg.solve(H,np.eye(1,len(b))[0],assume_a='pos')
    cluster=pd.Series(err*(X@v)).groupby(m.frame.repo.to_numpy()).sum()
    G=len(cluster); n,k=X.shape
    se=np.sqrt((cluster@cluster)*G/(G-1)*(n-1)/(n-k))
    t=stats.t.ppf(.975,G-1);links=np.array([b[0],b[0]-t*se,b[0]+t*se])
    answer=links if lin else np.exp(links)
    return dict(outcome=y,kind='log10 hours coefficient' if lin else 'odds ratio',estimate=answer[0],lo=answer[1],hi=answer[2],cluster_p=2*stats.t.sf(abs(b[0]/se),G-1),logscale_se=se,issue_n=n,clusters=G)
def run():
    args = SimpleNamespace(probability=PROBABILITY_ISSUES, expansion=EXPANSION_ISSUES,
                           features=P/'features.csv.gz', ever=P/'responses.csv.gz')
    d,_=load(args);d=base_sample(d)
    rows=[]
    with threadpool_limits(limits=1):
        for tag,g in [('new210',d[~d.repo.str.lower().isin(OLD)]),('probability156_unweighted',d[d.in_probability])]:
            for y in ('resp_7d','log_hours_ever'):
                rows.append(dict(cohort=tag,**fit(g,y)))
    pd.DataFrame(rows).to_csv(P/'results'/'cluster_check.csv',index=False)
if __name__=='__main__':
    run()
