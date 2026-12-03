# 기존 4곳의 통제 변수와 확장 분석 추정치 검증
import argparse
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

import numpy as np
import pandas as pd
import statsmodels.api as sm
from threadpoolctl import threadpool_limits

from analysis import B2, CONTROL, Model, base_sample, cmh


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--original',required=True,type=Path)
    p.add_argument('--out',required=True,type=Path)
    a=p.parse_args()
    source=a.original.resolve();out=a.out.resolve()
    os.chdir(source)
    sys.path.insert(0,str(source))
    import prep
    cached=Path(__file__).resolve().parent/'baseline_features.csv.gz'
    if cached.exists():
        d=pd.read_csv(cached)
    else:
        raw=pd.concat([pd.read_csv(f,low_memory=False) for f in sorted((source/'data').glob('issues_*_*.csv'))],ignore_index=True)
        with patch.object(prep.pd,'read_csv',return_value=raw):
            prepared=prep.build()
        scores=pd.read_csv(source/'data'/'scores_methods.csv')
        d=prepared.merge(scores,on=['repo','number'])
    # 필터링 전 전체 입력으로 중심화·표준화
    d['z_'+B2]=(d[B2]-d[B2].mean())/d[B2].std()
    b=base_sample(d)
    target=pd.read_csv(source/'results'/'pooled.csv')
    target=target[target['sample']=='기본']
    result=[]
    for name,covs in [('+레포',['repo']),('+레포+템플릿',['repo','uses_template']),('+레포+모든 통제',['repo']+CONTROL)]:
        row=target[(target.model==name)&(target.outcome=='resp_7d')&(target.term=='polite_z')].iloc[0]
        fit=Model(b,'resp_7d',covs).fit('z_'+B2)
        result.append(dict(model=name,original_OR=row.OR,current_OR=fit['OR'],current_se=fit['se'],
                           max_abs_interval_diff=max(abs(fit['lo']-row.lo),abs(fit['hi']-row.hi)),n=fit['n']))
    row=target[(target.model=='CMH(레포 층화)')&(target.outcome=='resp_7d')].iloc[0]
    fit=cmh(b)
    result.append(dict(model='CMH',original_OR=row.OR,current_OR=fit['OR'],
                       max_abs_interval_diff=max(abs(fit['lo']-row.lo),abs(fit['hi']-row.hi)),n=fit['informative_n']))
    speed=Model(b[b.log_hours.notna()],'log_hours',['repo']+CONTROL,linear=True).fit('z_'+B2)
    oldspeed=target[(target.measure=='B2 전략+TF-IDF')&(target.outcome=='log_hours')].iloc[0]
    refmodel=Model(b,'resp_7d',['repo']+CONTROL)
    refX=np.column_stack([refmodel.frame['z_'+B2].to_numpy(),refmodel.nuis.toarray()])
    matrix_fit=sm.Logit(refmodel.y,refX).fit(disp=False)
    matrix_gap=abs(matrix_fit.params[0]-np.log(result[2]['current_OR']))
    checks=dict(same_design_statsmodels_beta_error=matrix_gap,sample_n=len(b),matched_primary_models=result,original_speed_coef=oldspeed.coef,
                current_speed_coef=speed['coef'],speed_n=speed['n'],
                max_abs_OR_difference=max(abs(r['current_OR']-r['original_OR']) for r in result))
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(checks,indent=2,ensure_ascii=False)+'\n')
    print(json.dumps(checks,ensure_ascii=False),flush=True)
    if len(b)!=19412 or matrix_gap>1e-8 or checks['max_abs_OR_difference']>1e-5 or abs(speed['coef']-oldspeed.coef)>1e-5:
        raise SystemExit('Reference mismatch')

if __name__=='__main__':
    with threadpool_limits(limits=1):
        main()
