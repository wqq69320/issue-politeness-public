"""Rebuild original four-repository primary analyses and optional unweighted pooled 214-repo comparison."""
import argparse
import csv
import tempfile
import json
import os
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from sources import ROOT, EXPANSION_ISSUES, PROBABILITY_ISSUES
P=Path(__file__).resolve().parent
NAMES=['denoland/deno','golang/go','ollama/ollama','open-webui/open-webui']
CONTROLS=['repo','uses_template','kind','log_words','has_code','has_log','env_filled','n_images','n_links','self_structured','is_contributor','weekend','month']
SCORE='strat_tfidf_mean'
OUTCOMES=['resp_7d','resp_24h','resp_30d','maint_7d','log_hours']
COLUMNS=['number','excluded','dup','n_sent',SCORE]+CONTROLS+OUTCOMES
def old_rows(repo):
    out=P/'baseline_features.csv.gz'
    if out.exists() and not os.environ.get('REBUILD_BASELINE'):return pd.read_csv(out)
    os.chdir(repo);sys.path.insert(0,str(repo))
    import prep
    raw=[]
    csv.field_size_limit(sys.maxsize)
    for name in NAMES:
        source=repo/'data'/('issues_'+name.replace('/','_')+'.csv')
        # collect_multi's original merge read each source using universal newlines.
        with source.open(encoding='utf-8',newline=None) as inp, tempfile.NamedTemporaryFile(mode='w',suffix='.csv',encoding='utf-8',newline='') as tmp:
            rows=csv.reader(inp); csv.writer(tmp).writerows(rows); tmp.flush()
            raw.append(prep.build(tmp.name))
    d=pd.concat(raw,ignore_index=True)
    scores=pd.read_csv(repo/'data'/'scores_methods.csv',usecols=['number','repo','n_sent',SCORE])
    d=d.merge(scores,on=['repo','number'],validate='one_to_one',how='left')
    assert len(d)==26734
    d[COLUMNS].to_csv(out, index=False)
    return d[COLUMNS]
def models(d,cohort):
    from analysis import Model
    d=d.copy()
    sd=d[SCORE].std();d['score_z']=(d[SCORE]-d[SCORE].mean())/sd
    use=d.loc[d.excluded.eq(0)&d.dup.eq(0)&d.n_sent.gt(0)&d[SCORE].notna()].copy()
    results=[]
    for response in OUTCOMES:
        m=Model(use,response,CONTROLS,linear=response=='log_hours')
        result=m.fit('score_z')
        results.append(dict(cohort=cohort,response=response,scale_sd=sd,
            unique_issues=len(d),analytic_issues=len(use),analytic_projects=use.repo.nunique(),**result))
    return results
def run(repo, combined):
    repo = repo.resolve()
    arg_features=P/'features.csv.gz'
    baseline=old_rows(repo)
    results=models(baseline,'original4')
    official=pd.read_csv(repo/'results'/'pooled.csv')
    for x in results:
        ref=official[(official['sample']=='기본')&(official['outcome']==x['response'])&(official['model']=='+레포+모든 통제')&((official['term']=='polite_z') | (official['measure'].isin(['B2 전략+TF-IDF','B2 (메인테이너 응답 기준)'])))]
        if x['response']=='log_hours':ref=ref[ref['measure']=='B2 전략+TF-IDF']
        assert len(ref)==1,(x['response'],len(ref))
        which='coef' if x['response']=='log_hours' else 'OR'
        x['published_estimate']=ref[which].iloc[0]
        assert np.isclose(x[which],x['published_estimate'],atol=2e-5),x
    if combined:
        from analysis import response_source
        features=pd.read_csv(arg_features)
        new=pd.concat([response_source(PROBABILITY_ISSUES), response_source(EXPANSION_ISSUES)],ignore_index=True).drop_duplicates(['repo_id','number'])
        new=new.merge(features,on=['repo_id','number'],how='left',suffixes=('','_feature'),validate='one_to_one')
        ev=pd.read_csv(P/'responses.csv.gz');new=new.merge(ev,on=['repo_id','number'],validate='one_to_one')
        new['log_hours']=np.log10(new.ever_first_any_hours.where(new.ever_responded.eq(1))+1/60)
        new=new[~new.repo.str.lower().isin(NAMES)].copy()
        c=pd.concat([baseline,new[COLUMNS]],ignore_index=True)
        assert len(c)==50366 and not c.duplicated(['repo','number']).any() and c.repo.nunique()==214
        results+=models(c,'original4_and_new210')
    dest=P/'results'/'baseline_comparison.csv';pd.DataFrame(results).to_csv(dest,index=False)
    print([(r['cohort'],r['response'],round(r.get('OR',r['coef']),5),r['n']) for r in results],flush=True)
if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, default=ROOT)
    parser.add_argument('--combined', action='store_true')
    args = parser.parse_args()
    run(args.repo, args.combined)
