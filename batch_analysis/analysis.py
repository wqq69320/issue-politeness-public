"""확장 표본의 응답 여부와 첫 응답 시간을 분석한다."""
import argparse
import json
from pathlib import Path
import warnings

from sources import EXPANSION_ISSUES, PROBABILITY_ISSUES

import numpy as np
import pandas as pd
from scipy import linalg, sparse, stats
from scipy.special import expit
from statsmodels.stats.contingency_tables import StratifiedTable
from threadpoolctl import threadpool_limits

KEY = ['repo_id','number']
OLD = {'denoland/deno','golang/go','ollama/ollama','open-webui/open-webui'}
SCORES = ['strat_tfidf_mean','tfidf_reg_mean','strat_cls_mean','tfidf_cls_mean']
B2, RIDGE = SCORES[:2]
CONTROL = ['uses_template','kind','log_words','has_code','has_log','env_filled','n_images','n_links',
           'self_structured','is_contributor','weekend','month']
CATEGORICAL = {'kind','month','repo'}
CORRELATES = SCORES+['vader_compound','uses_template','self_structured','kind_bug','log_words',
                     'has_code','has_log','env_filled','n_images','n_links','is_contributor','weekend']
TIME = ['resp_24h','resp_7d','resp_30d']
INCLUDE = {'strat_tfidf_mean':'B2 strategies + TF-IDF','tfidf_reg_mean':'TF-IDF ridge',
           'strat_cls_mean':'strategies classifier','tfidf_cls_mean':'TF-IDF classifier',
           'top_quartile':'B2 Q4 versus Q1','vader_neg':'VADER negativity'}
Z95 = stats.norm.ppf(.975)


def to_bit(values):
    return pd.to_numeric(values.replace({'True':1,'False':0,True:1,False:0}),errors='coerce')


def response_source(filename):
    header = pd.read_csv(filename,nrows=0).columns
    fields = KEY+['repo','created_at','author_association','first_any_hours','first_maint_hours',
                  'first_any_complete','first_maint_complete','resp_24h','resp_7d','resp_30d','maint_7d']
    d=pd.read_csv(filename,usecols=lambda col: col in fields,low_memory=False)
    for name,raw in [('resp','any'),('maint','maint')]:
        for label,h in ([('24h',24),('7d',168),('30d',720)] if name=='resp' else [('7d',168)]):
            col=f'{name}_{label}'
            if col not in header:
                d[col]=(d[f'first_{raw}_hours']<=h).astype(float).where(to_bit(d[f'first_{raw}_complete']).eq(1))
    return d


def load(args):
    p=response_source(args.probability)
    e=response_source(args.expansion)
    # 중복 이슈는 확률표본에서 확인한 최신 응답 우선
    d=pd.concat([p,e],ignore_index=True).drop_duplicates(KEY)
    d['in_probability']=pd.MultiIndex.from_frame(d[KEY]).isin(pd.MultiIndex.from_frame(p[KEY]))
    d['in_expansion']=pd.MultiIndex.from_frame(d[KEY]).isin(pd.MultiIndex.from_frame(e[KEY]))
    features=pd.read_csv(args.features,low_memory=False)
    if features.duplicated(KEY).any():
        raise ValueError('Duplicate feature keys')
    features=features[[c for c in features.columns if c not in d or c in KEY]]
    d=d.merge(features,on=KEY,how='left',validate='one_to_one',indicator=True)
    if not (d._merge=='both').all():
        raise ValueError('Missing feature rows')
    d=d.drop(columns='_merge')
    for col in TIME+['maint_7d']:
        d[col]=to_bit(d[col])
    if args.ever:
        ev=pd.read_csv(args.ever,usecols=KEY+['ever_first_any_hours','ever_complete','ever_responded'])
        d=d.merge(ev,on=KEY,how='left',validate='one_to_one')
        d['resp_ever']=to_bit(d.ever_responded).where(to_bit(d.ever_complete)==1)
        d['log_hours_ever']=np.log10(d.ever_first_any_hours.where(d.resp_ever==1)+1/60)
    d['log_hours_30d']=np.log10(d.first_any_hours.where(d.resp_30d==1)+1/60)
    d['kind_bug']=(d.kind=='bug').astype(float)
    for col in CONTROL:
        if col not in CATEGORICAL:
            d[col]=to_bit(d[col])
    scales=[]
    for col in SCORES+['vader_neg']:
        mean,std=d[col].mean(),d[col].std()
        scales.append(dict(term=col,source_n=int(d[col].notna().sum()),mean=mean,sd=std))
        d['z_'+col]=(d[col]-mean)/std
    return d,scales


def assign_quartile(vals):
    # 기존 qcut 경계 사용, 구분 불가 사분위는 결측
    try:
        return pd.qcut(vals,4,labels=[1,2,3,4]).astype(float)
    except ValueError:
        return pd.Series(np.nan,index=vals.index)


def base_sample(d):
    b=d.loc[(d.excluded==0)&(d.dup==0)&(d.n_sent.fillna(0)>0)&d[B2].notna()].copy()
    b['quartile']=b.groupby('repo')[B2].transform(assign_quartile)
    b['top_quartile']=(b.quartile==4).astype(float).where(b.quartile.isin([1,4]))
    return b


def safe_spearman(x,y):
    x=np.asarray(x,float);y=np.asarray(y,float)
    complete=np.isfinite(x)&np.isfinite(y)
    x,y=x[complete],y[complete]
    if len(x)<3 or np.ptp(x)==0 or np.ptp(y)==0:
        return np.nan,np.nan,len(x)
    result=stats.spearmanr(x,y)
    return result.statistic,result.pvalue,len(x)


class Model:
    def __init__(self,frame,outcome,controls,linear=False):
        self.linear=linear
        self.outcome=outcome
        self.controls=list(dict.fromkeys(controls))
        self.frame=frame.dropna(subset=[outcome]+self.controls)
        self.n_input=len(self.frame)
        self.trimmed=0
        self.reason=''
        # 완전분리 범주는 절편이 발산하고 점수 기울기에 기여하지 않음
        if not linear:
            self._remove_pure_levels()
        self.n=len(self.frame)
        self.y=self.frame[outcome].to_numpy(float)
        if self.n<4 or np.ptp(self.y)==0:
            self.reason='empty_or_constant_outcome'
            return
        self.nuis=self._design()
        if self.n<=self.nuis.shape[1]+1:
            self.reason='insufficient_residual_df'

    def _remove_pure_levels(self):
        if not self.controls or len(self.frame)==0:
            return
        d=self.frame
        candidates=[c for c in self.controls if c in CATEGORICAL or d[c].nunique()==2]
        while len(d) and candidates:
            keep=np.ones(len(d),dtype=bool)
            for c in candidates:
                if d[c].nunique()<=1:
                    continue
                status=d.groupby(c,observed=True)[self.outcome].agg(['min','max'])
                degenerate=status.index[status['min']==status['max']]
                if len(degenerate):
                    keep &= ~d[c].isin(degenerate).to_numpy()
            if keep.all():
                break
            d=d.iloc[keep]
        self.frame=d
        self.trimmed=self.n_input-len(d)

    def _design(self):
        cols=[np.ones((len(self.frame),1))]
        for c in self.controls:
            x=self.frame[c]
            if x.nunique()<2:
                continue
            if c in CATEGORICAL:
                cols.append(pd.get_dummies(x,drop_first=True,dtype=float).to_numpy())
            else:
                vals=x.to_numpy(float)
                cols.append(((vals-vals.mean())/vals.std())[:,None])
        raw=np.column_stack(cols)
        # 중복 통제 변수로 인한 특이성 방지
        if len(self.frame)>1500:
            raw=sparse.csr_matrix(raw)
            gram=(raw.T@raw).toarray()
            _,r,piv=linalg.qr(gram,mode='economic',pivoting=True,check_finite=False)
            rank=np.sum(abs(np.diag(r))>max(abs(r[0,0]),1)*1e-11)
            return raw[:,np.sort(piv[:rank])]
        _,r,piv=linalg.qr(raw,mode='economic',pivoting=True,check_finite=False)
        rank=np.sum(abs(np.diag(r))>max(abs(r[0,0]),1)*1e-10)
        return raw[:,np.sort(piv[:rank])]

    def fit(self,term):
        out=dict(n=self.n,n_input=self.n_input,pure_level_rows_removed=self.trimmed)
        if self.reason:
            return dict(**out,status=self.reason)
        x=self.frame[term].to_numpy(float)
        if not np.isfinite(x).all():
            smaller=Model(self.frame[self.frame[term].notna()],self.outcome,self.controls,self.linear)
            return smaller.fit(term)
        if np.ptp(x)<1e-12:
            return dict(**out,status='constant_exposure')
        A=sparse.hstack([sparse.csr_matrix(x[:,None]),self.nuis],format='csr') if sparse.issparse(self.nuis) else np.column_stack([x,self.nuis])
        if not self.linear and self.frame[term].nunique()==2:
            tab=pd.crosstab(self.frame[term],self.frame[self.outcome])
            if tab.size!=4 or (tab.to_numpy()==0).any():
                return dict(**out,status='separated_exposure')
        try:
            ans=self._ols(A) if self.linear else self._logistic(A)
            return dict(**out,**ans)
        except (np.linalg.LinAlgError,ValueError,FloatingPointError) as err:
            return dict(**out,status='singular_or_nonfinite_information')

    @staticmethod
    def cross(A,w=None):
        if sparse.issparse(A):
            B=A if w is None else A.multiply(w[:,None])
            return (A.T@B).toarray()
        return A.T@A if w is None else A.T@(A*w[:,None])

    def _ols(self,A):
        H=self.cross(A)
        factor=linalg.cho_factor(H,check_finite=False)
        b=linalg.cho_solve(factor,A.T@self.y,check_finite=False)
        res=self.y-A@b
        df=len(self.y)-A.shape[1]
        u=np.zeros(A.shape[1]);u[0]=1
        se=np.sqrt(linalg.cho_solve(factor,u,check_finite=False)[0]*np.dot(res,res)/df)
        c=stats.t.ppf(.975,df)
        return dict(status='ok',coef=b[0],se=se,lo=b[0]-c*se,hi=b[0]+c*se,p=2*stats.t.sf(abs(b[0]/se),df))

    def _logistic(self,A):
        b=np.zeros(A.shape[1]);y=self.y
        ll=-len(y)*np.log(2.)
        for _ in range(45):
            eta=A@b
            p=expit(eta);w=p*(1-p)
            H=self.cross(A,w)
            factor=linalg.cho_factor(H,check_finite=False)
            score=A.T@(y-p)
            step=linalg.cho_solve(factor,score,check_finite=False)
            if not np.isfinite(step).all() or np.max(np.abs(b))>35:
                return dict(status='separation_or_nonconvergence')
            if np.max(np.abs(step))<1e-7:
                u=np.zeros(len(b));u[0]=1
                se=np.sqrt(linalg.cho_solve(factor,u,check_finite=False)[0])
                if not np.isfinite(se) or se>50:
                    return dict(status='unidentified_exposure')
                beta=b[0]
                return dict(status='ok',coef=beta,se=se,OR=np.exp(beta),lo=np.exp(beta-Z95*se),
                            hi=np.exp(beta+Z95*se),p=2*stats.norm.sf(abs(beta/se)))
            alpha=1.
            for _ in range(20):
                proposed=b+alpha*step
                eta=A@proposed
                new_ll=np.sum(y*eta-np.logaddexp(0.,eta))
                if new_ll>=ll-1e-9:
                    break
                alpha*=.5
            else:
                return dict(status='line_search_failed')
            b,ll=proposed,new_ll
        return dict(status='separation_or_nonconvergence')


def wilson(hits,n):
    if not n:
        return np.nan,np.nan
    center=(hits+Z95**2/2)/(n+Z95**2)
    half=Z95*np.sqrt(hits*(1-hits/n)+Z95**2/4)/(n+Z95**2)
    return max(0.,center-half),min(1.,center+half)


def frequency(g):
    result=dict(n=len(g),polite_mean=g[B2].mean(),polite_sd=g[B2].std(),template_rate=g.uses_template.mean())
    for col in TIME+['maint_7d']+(['resp_ever'] if 'resp_ever' in g else []):
        result[col+'_known']=int(g[col].notna().sum())
        result[col+'_yes']=int(g[col].sum())
        result[col+'_rate']=g[col].mean()
        result[col+'_lo'],result[col+'_hi']=wilson(result[col+'_yes'],result[col+'_known'])
    for col in ['log_hours_30d','log_hours_ever']:
        if col in g:
            x=g[col].dropna()
            h=10**x-1/60
            result[col+'_n']=len(x)
            result[col+'_median_hours']=h.median()
            result[col+'_p90_hours']=h.quantile(.9)
            result[col+'_skew_raw']=stats.skew(h) if len(h)>2 and h.nunique()>1 else np.nan
            result[col+'_skew_log']=stats.skew(x) if len(x)>2 and x.nunique()>1 else np.nan
    return result


def describe_project(g):
    tab=[]
    for q,row in g.dropna(subset=['quartile']).groupby('quartile'):
        tab.append(dict(quartile=int(q),**frequency(row),self_structured=row.self_structured.mean()))
    ext=g.dropna(subset=['top_quartile','resp_7d'])
    xt=pd.crosstab(ext.top_quartile,ext.resp_7d).reindex(index=[0.,1.],columns=[0.,1.],fill_value=0)
    if (xt.sum(axis=1)>0).all() and (xt.sum(axis=0)>0).all():
        chisq=stats.chi2_contingency(xt)
        chi_p=chisq.pvalue
    else:
        chi_p=np.nan
    extra=dict(**frequency(g),quartile_chi2_p=chi_p,q4_minus_q1_7d_pp=100*(ext.loc[ext.quartile==4,'resp_7d'].mean()-ext.loc[ext.quartile==1,'resp_7d'].mean()))
    low=ext.loc[ext.top_quartile==0,'resp_7d']; high=ext.loc[ext.top_quartile==1,'resp_7d']
    extra.update(q1_known_n=len(low),q4_known_n=len(high))
    if len(low) and len(high):
        p1,p4=low.mean(),high.mean()
        l1,u1=wilson(low.sum(),len(low));l4,u4=wilson(high.sum(),len(high))
        extra.update(q4_minus_q1_lo_pp=100*(p4-p1-np.hypot(p4-l4,u1-p1)),
                     q4_minus_q1_hi_pp=100*(p4-p1+np.hypot(u4-p4,p1-l1)))
    stratcol='self_structured' if g.repo.iloc[0]=='denoland/deno' else 'uses_template'
    strata=[]
    for (use,kind),h in ext.groupby([stratcol,'kind']):
        low=h.loc[h.top_quartile==0,'resp_7d'];high=h.loc[h.top_quartile==1,'resp_7d']
        strata.append(dict(stratifier=stratcol,value=use,kind=kind,n_low=len(low),n_high=len(high),
                           rate_low=low.mean(),rate_high=high.mean(),diff_pp=100*(high.mean()-low.mean()),
                           both_groups_at_least_30=min(len(high),len(low))>=30))
    for var in ['uses_template','self_structured']:
        extra[var+'_polite_rho']=safe_spearman(g[B2],g[var])[0]
        extra[var+'_resp7_if_present']=g.loc[g[var]==1,'resp_7d'].mean()
        extra[var+'_resp7_if_absent']=g.loc[g[var]==0,'resp_7d'].mean()
    corr=[]
    for var in CORRELATES:
        for out in ['resp_7d','resp_24h','log_hours_30d']+(['log_hours_ever'] if 'log_hours_ever' in g else []):
            rho,p,n=safe_spearman(g[var],g[out])
            corr.append(dict(var=var,outcome=out,rho=rho,p=p,n=n))
    for out in ['log_hours_30d','log_hours_ever']:
        if out not in g:continue
        low=g.loc[g.top_quartile==0,out].dropna();high=g.loc[g.top_quartile==1,out].dropna()
        extra[out+'_mann_whitney_p']=stats.mannwhitneyu(high,low).pvalue if len(low) and len(high) else np.nan
    return extra,tab,corr,strata


def fitted(g, pooled, sensitivity=False):
    prefix=['repo'] if pooled else []
    template='self_structured' if not pooled and g.repo.iloc[0]=='denoland/deno' else 'uses_template'
    levels={'project_only' if pooled else 'simple':prefix,'template':prefix+[template],'full':prefix+CONTROL}
    primary_out=['resp_7d','resp_24h','resp_30d']+(['resp_ever'] if 'resp_ever' in g else [])
    rows=[]
    for name,controls in levels.items():
        if sensitivity and name!='full':
            continue
        for out in primary_out+(['maint_7d'] if pooled and name=='full' else []):
            terms=[B2] if sensitivity or out=='maint_7d' else ([B2,RIDGE] if out!='resp_7d' else SCORES+['vader_neg','top_quartile'])
            full=Model(g,out,controls)
            for term in terms:
                if term=='top_quartile':
                    fit=Model(g[g.top_quartile.notna()],out,controls).fit('top_quartile')
                else:
                    fit=full.fit('z_'+term)
                rows.append(dict(model=name,outcome=out,term=term,scale='odds_ratio',**fit))
        if sensitivity or name=='template':
            continue
        for out in ['log_hours_30d','log_hours_ever']:
            if out not in g:continue
            speed=Model(g,out,controls,linear=True)
            for term in (SCORES if pooled else (B2,RIDGE)):
                rows.append(dict(model=name,outcome=out,term=term,scale='log10_hours',**speed.fit('z_'+term)))
    return rows


def cmh(g):
    mats=[]
    informative_n=0
    extremes=g.dropna(subset=['top_quartile','resp_7d'])
    for _,r in extremes.groupby('repo',sort=False):
        a=np.bincount((r.top_quartile*2+r.resp_7d).to_numpy(int),minlength=4).reshape(2,2)[::-1,::-1]
        if (a.sum(axis=0)==0).any() or (a.sum(axis=1)==0).any():
            continue
        mats.append(a);informative_n+=int(a.sum())
    row=dict(total_extreme_n=len(extremes),informative_n=informative_n,informative_projects=len(mats))
    if not mats:
        return row
    t=StratifiedTable(np.stack(mats,axis=2))
    with np.errstate(all='ignore'):
        lo,hi=t.oddsratio_pooled_confint()
        return dict(**row,OR=t.oddsratio_pooled,lo=lo,hi=hi,p=t.test_null_odds().pvalue,
                    breslow_day_p=t.test_equal_odds().pvalue)


def random_meta(values):
    # 저장소별 log OR의 DL 랜덤효과 평균, 수정 Hartung–Knapp 구간
    b=values.coef.to_numpy();v=values.se.to_numpy()**2
    k=len(b)
    if k<2:
        return dict(k=k)
    w=1/v
    mean=np.average(b,weights=w)
    Q=np.dot(w,(b-mean)**2)
    c=w.sum()-np.dot(w,w)/w.sum()
    tau2=max(0.,(Q-k+1)/c)
    wr=1/(tau2+v)
    mu=np.average(b,weights=wr)
    se=np.sqrt(max(1.,np.dot(wr,(b-mu)**2)/(k-1))/wr.sum())
    crit=stats.t.ppf(.975,k-1)
    return dict(k=k,Q=Q,Q_p=stats.chi2.sf(Q,k-1),I2_pct=100*max(0.,1-(k-1)/Q) if Q>0 else 0,
                tau2=tau2,meta_OR=np.exp(mu),lo=np.exp(mu-crit*se),hi=np.exp(mu+crit*se),p=2*stats.t.sf(abs(mu/se),k-1))


def write_project_summary(out, allrows, fits):
    frequency = pd.DataFrame(allrows['project_frequency'])
    frequency = frequency.loc[frequency.cohort.eq('union')].drop(columns='cohort')

    main = fits.query("cohort == 'union' and term == @B2 and outcome == 'resp_7d' and model == 'full'")
    main = main[['repo', 'n', 'OR', 'lo', 'hi', 'p', 'p_bh_across_projects', 'status']]
    main = main.rename(columns={'p_bh_across_projects': 'p_BH'})

    rates = pd.DataFrame(allrows['quartile_rates'], columns=['cohort', 'repo', 'quartile', 'resp_7d_rate'])
    rates = rates.loc[rates.cohort.eq('union')].pivot(index='repo', columns='quartile', values='resp_7d_rate')
    rates = rates.reindex(columns=[1, 4]).rename(columns={1: 'q1_resp7', 4: 'q4_resp7'})

    summary = frequency.merge(main, on='repo', validate='one_to_one', suffixes=('', '_model'))
    summary = summary.merge(rates, on='repo', how='left', validate='one_to_one')
    summary['previously_studied'] = summary.repo.str.lower().isin(OLD)
    summary.to_csv(out / 'project_summary.csv', index=False)


def write_model_summaries(out, allrows):
    models=pd.DataFrame(allrows['pooled_models'])
    projects=pd.DataFrame(allrows['project_models'])
    project_status=(projects.groupby(['cohort','term','outcome','model','status'],dropna=False)
                    .size().rename('projects').reset_index())
    project_status.to_csv(out/'project_estimability.csv',index=False)
    key=models[(models.term==B2)&(models.model=='full')].copy()
    key.to_csv(out/'primary_pooled_summary.csv',index=False)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--features', required=True, type=Path)
    p.add_argument('--probability', type=Path, default=PROBABILITY_ISSUES)
    p.add_argument('--expansion', type=Path, default=EXPANSION_ISSUES)
    p.add_argument('--ever',type=Path)
    p.add_argument('--out',type=Path,default=Path(__file__).resolve().parent/'results'/'classic')
    args=p.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    data,scales=load(args)
    pd.DataFrame(scales).to_csv(args.out/'score_scales.csv',index=False)
    groups={'union':data,'probability156_unweighted':data[data.in_probability],'expansion57':data[data.in_expansion],
            'novel_projects':data[~data.repo.str.lower().isin(OLD)]}
    allrows={name:[] for name in ['cohorts','project_frequency','quartile_rates','correlations','template_kind_strata',
                                'project_models','pooled_models','cmh','score_agreement','meta']}
    cache={}
    for cohort,frame in groups.items():
        b=base_sample(frame)
        allrows['cohorts'].append(dict(cohort=cohort,input_n=len(frame),input_projects=frame.repo.nunique(),
                                      analyzed_projects=b.repo.nunique(),excluded=int((frame.excluded!=0).sum()),
                                      dup_in_input=int((frame.dup==1).sum()),absent_score=int(frame[B2].isna().sum()),
                                      **frequency(b)))
        for repo,g in b.groupby('repo',sort=True):
            cache_key=(repo,tuple(g.index))
            if cache_key not in cache:
                desc,quart,corr,strata=describe_project(g)
                cache[cache_key]=(desc,quart,corr,strata,fitted(g,False))
            desc,quart,corr,strata,models=cache[cache_key]
            for name,rows in [('project_frequency',[desc]),('quartile_rates',quart),('correlations',corr),
                              ('template_kind_strata',strata),('project_models',models)]:
                allrows[name].extend(dict(cohort=cohort,repo=repo,**r) for r in rows)
        for label,variant,short in [('base',b,False),('without_CONTRIBUTOR',base_sample(frame[frame.is_contributor==0]),True)]:
            pooledrows=fitted(variant,True,sensitivity=short)
            allrows['pooled_models'].extend(dict(cohort=cohort,sample=label,**r) for r in pooledrows)
            allrows['cmh'].append(dict(cohort=cohort,sample=label,**cmh(variant)))
        for x in SCORES:
            for y in SCORES+['log_words','vader_compound','uses_template','n_sent']:
                rho,pv,n=safe_spearman(b[x],b[y])
                allrows['score_agreement'].append(dict(cohort=cohort,x=x,y=y,rho=rho,p=pv,n=n))
        print(f'Finished {cohort}: {len(b)} scored observations, {b.repo.nunique()} projects',flush=True)
        for name,rows in allrows.items():
            if rows:pd.DataFrame(rows).to_csv(args.out/(name+'.csv'),index=False)
    fits=pd.DataFrame(allrows['project_models'])
    fits['p_bh_across_projects']=np.nan
    ok=fits.status.eq('ok')&fits.p.notna()
    for _,rows in fits[ok].groupby(['cohort','term','model','outcome']):
        fits.loc[rows.index,'p_bh_across_projects']=stats.false_discovery_control(rows.p.to_numpy(),method='bh')
    fits.to_csv(args.out/'project_models.csv',index=False)
    write_project_summary(args.out, allrows, fits)
    meta=fits[(fits.term==B2)&(fits.scale=='odds_ratio')]
    for dims,x in meta.groupby(['cohort','outcome','model']):
        ok=x[(x.status=='ok')&x.coef.notna()&x.se.notna()&(x.se>0)]
        allrows['meta'].append(dict(cohort=dims[0],outcome=dims[1],model=dims[2],total_projects=len(x),
                                    usable_issues=int(ok.n.sum()),**random_meta(ok)))
    pd.DataFrame(allrows['meta']).to_csv(args.out/'meta.csv',index=False)
    write_model_summaries(args.out, allrows)
    docs=dict(primary='7-day first non-author, non-bot response. ever secondary, with observation time varying by issue.',
              speed='OLS log10(first human reply hours + 1/60) among replies in indicated observation horizon.',
              scale='1 SD of each score in the full deduplicated combined input; Q4 vs Q1 cuts recomputed within each cohort and repository.',
              regression='Unweighted issue-level logistic models. Pooled includes repository fixed effects. Conventional MLE/OLS intervals condition on sampled issues and covariates; no survey-design or cluster correction here.',
              numeric='Constant/aliased controls removed. Rows in pure nuisance-factor levels removed identified iteratively (limiting zero score-slope information); input and retained n recorded. Nonfinite/separated/unconverged slopes not reported.',
              controls=CONTROL,
              sparse='Per-project month-adjusted models can have few informative rows. Per-project meta-analysis describes only estimable project coefficients; cohorts overlap.',
              meta='DerSimonian-Laird inverse-variance random effects, modified Hartung–Knapp t intervals using max(1,residual dispersion); exploratory Q and I-squared.',
              duplicates='Collection excluded duplicate-closed issues before sampling. Their population cannot be reconstructed by toggling the post-analysis flag.',
              multiplicity='Raw p values are exploratory. Per-project models also report Benjamini-Hochberg q for each cohort/term/model/outcome family of estimable projects. Rates have Wilson intervals; Q4-Q1 rate differences have Newcombe intervals.',
              same_issue='Where source cohorts overlap, response metadata from probability sample take precedence. Membership remains in both.',
              score_models=INCLUDE)
    (args.out/'methods.json').write_text(json.dumps(docs,indent=2,ensure_ascii=False)+'\n')


if __name__=='__main__':
    with threadpool_limits(limits=1):
        main()
