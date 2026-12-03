# 기존 4곳과 신규 210곳 통합 분석
import sys, types, warnings
from pathlib import Path
import numpy as np, pandas as pd
import statsmodels.formula.api as smf
from scipy import stats
from statsmodels.stats.contingency_tables import StratifiedTable

ROOT = Path(__file__).resolve().parents[1]
BA = ROOT / 'batch_analysis'
OUT = ROOT / 'unified' / 'results'; OUT.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(BA))
warnings.filterwarnings('ignore')

CONTROL = ['uses_template','kind','log_words','has_code','has_log','env_filled','n_images','n_links',
           'self_structured','is_contributor','weekend','month']
CAT = ['repo','kind','month']
OLD = {'denoland/deno','golang/go','ollama/ollama','open-webui/open-webui'}
COLS = ['repo','number','strat_tfidf_mean','tfidf_reg_mean']+CONTROL+['resp_24h','resp_7d','resp_30d','maint_7d','log_hours']


def load():
    o = pd.read_csv(BA/'baseline_features.csv.gz', low_memory=False)
    o = o[(o.excluded==0)&(o.dup==0)&(o.n_sent.fillna(0)>0)].copy()
    o['log_hours'] = o.log_hours.where(o.resp_30d==1)          # 30일 안에 응답받은 이슈만 속도 분석에 포함
    o['tfidf_reg_mean'] = np.nan
    sm = pd.read_csv(ROOT/'data/scores_methods.csv')
    o = o.drop(columns='tfidf_reg_mean').merge(sm[['repo','number','tfidf_reg_mean']], on=['repo','number'], how='left')
    o['cohort_original'] = 1; o['cohort_prob'] = 0; o['cohort_exp'] = 0

    import analysis as A
    from sources import EXPANSION_ISSUES, PROBABILITY_ISSUES
    args = types.SimpleNamespace(probability=PROBABILITY_ISSUES, expansion=EXPANSION_ISSUES,
                                 features=BA/'features.csv.gz', ever=BA/'responses.csv.gz')
    n, _ = A.load(args)
    n = A.base_sample(n)
    n = n[~n.repo.isin(OLD)].copy()                             # Deno 중복 제외
    n['log_hours'] = n.log_hours_30d
    n['cohort_original'] = 0
    n['cohort_prob'] = n.in_probability.astype(int); n['cohort_exp'] = n.in_expansion.astype(int)
    d = pd.concat([o[COLS+['cohort_original','cohort_prob','cohort_exp']], n[COLS+['cohort_original','cohort_prob','cohort_exp']]], ignore_index=True)
    for c in ['uses_template','has_code','has_log','self_structured','is_contributor','weekend','resp_24h','resp_7d','resp_30d','maint_7d']:
        d[c] = pd.to_numeric(d[c], errors='coerce')
    d['kind'] = d.kind.fillna('other').astype(str); d['month'] = d.month.astype(str)
    d['kind_bug'] = (d.kind=='bug').astype(int)
    sd = d.strat_tfidf_mean.std(); mu = d.strat_tfidf_mean.mean()
    d['polite_z'] = (d.strat_tfidf_mean-mu)/sd
    d['ridge_z'] = (d.tfidf_reg_mean-d.tfidf_reg_mean.mean())/d.tfidf_reg_mean.std()
    d['q'] = d.groupby('repo').strat_tfidf_mean.transform(lambda x: pd.qcut(x, 4, labels=False, duplicates='drop')+1 if x.nunique()>=4 else np.nan)
    d['hi'] = (d.q==4).astype(float).where(d.q.isin([1,4]))
    return d, mu, sd


COHORTS = {
    '기존 4곳': lambda d: d.cohort_original==1,
    '확률표본 155곳': lambda d: d.cohort_prob==1,
    '신규 210곳': lambda d: d.cohort_original==0,
    '전체 214곳': lambda d: d.index==d.index,
}


def trim(df, y, cats):
    # 응답 결과가 한쪽뿐인 범주를 반복 제외해 완전분리 방지
    df = df.dropna(subset=[y]).copy()
    while True:
        before = len(df)
        for c in cats:
            m = df.groupby(c)[y].transform('mean')
            df = df[(m>0)&(m<1)]
        if len(df)==before: return df


def logit(df, y, term, stage):
    rhs = {'단순': '', '+템플릿': ' + uses_template', '+모든 통제': ' + ' + ' + '.join(f'C({c})' if c in CAT else c for c in CONTROL)}[stage]
    cats = ['repo'] + (['kind','month'] if stage=='+모든 통제' else [])
    g = trim(df.dropna(subset=[term]), y, cats)
    f = f'{y} ~ {term} + C(repo)' + rhs if g.repo.nunique()>1 else f'{y} ~ {term}' + rhs
    r = smf.logit(f, data=g).fit(disp=0, maxiter=300, method='lbfgs' if g.repo.nunique()>60 else 'newton')
    b, se = r.params[term], r.bse[term]
    return dict(OR=np.exp(b), lo=np.exp(b-1.96*se), hi=np.exp(b+1.96*se), p=r.pvalues[term], n=int(r.nobs), repos=g.repo.nunique())


def ols(df, term, full):
    g = df.dropna(subset=['log_hours', term])
    rhs = ' + '.join(f'C({c})' if c in CAT else c for c in CONTROL) if full else ''
    f = f'log_hours ~ {term} + C(repo)' + (' + '+rhs if rhs else '')
    r = smf.ols(f, data=g).fit()
    b, se = r.params[term], r.bse[term]
    return dict(coef=b, lo=b-1.96*se, hi=b+1.96*se, p=r.pvalues[term], n=int(r.nobs), ratio=10**b)


def cmh(df, y='resp_7d'):
    tabs = []
    for _, g in df.dropna(subset=['hi', y]).groupby('repo'):
        t = pd.crosstab(g.hi, g[y]).reindex(index=[1.0,0.0], columns=[1.0,0.0], fill_value=0).values
        if (t.sum(1)>0).all() and (t.sum(0)>0).all(): tabs.append(t)
    st = StratifiedTable(np.stack(tabs, axis=2)); lo, hi = st.oddsratio_pooled_confint()
    return dict(OR=st.oddsratio_pooled, lo=lo, hi=hi, p=st.test_null_odds().pvalue, repos=len(tabs), het_p=st.test_equal_odds().pvalue)


def within_spearman(df, x, y):
    # 저장소 안 백분위 순위를 중심화한 뒤 상관 계산
    g = df.dropna(subset=[x, y])
    rx = g.groupby('repo')[x].rank(pct=True); ry = g.groupby('repo')[y].rank(pct=True)
    rx = rx - rx.groupby(g.repo).transform('mean'); ry = ry - ry.groupby(g.repo).transform('mean')
    r, p = stats.pearsonr(rx, ry)
    return r, p, len(g)


def main():
    d, _, _ = load()
    rows, speed, rates, corr = [], [], [], []
    for name, sel in COHORTS.items():
        g = d[sel(d)]
        print(f"{name}: 이슈 {len(g):,}건", flush=True)
        for term, tn in [('polite_z','B2'), ('ridge_z',"A' 회귀")]:
            for y in ['resp_7d','resp_24h','resp_30d','maint_7d']:
                for st in ['단순','+템플릿','+모든 통제']:
                    if (y!='resp_7d' or term!='polite_z') and st!='+모든 통제': continue
                    o = logit(g, y, term, st); o.update(cohort=name, measure=tn, outcome=y, stage=st); rows.append(o)
        c = cmh(g); c.update(cohort=name); rows.append(dict(cohort=name, measure='B2 상위25% vs 하위25%', outcome='resp_7d', stage='CMH(레포 층화)', **{k:c[k] for k in ['OR','lo','hi','p','repos']}))
        for full in [False, True]:
            s = ols(g, 'polite_z', full); s.update(cohort=name, stage='+모든 통제' if full else '단순'); speed.append(s)
        q = g.dropna(subset=['q']).groupby('q').agg(n=('resp_7d','size'), resp_7d=('resp_7d','mean'), template=('uses_template','mean')).reset_index(); q['cohort'] = name; rates.append(q)
        for v, lab in [('polite_z','정중함 점수(B2)'),('uses_template','템플릿 사용'),('self_structured','자체 구조화'),('kind_bug','버그 이슈'),('log_words','글 길이(log)'),
                       ('has_code','코드 블록'),('has_log','로그 첨부'),('env_filled','환경 정보 칸 수'),('n_images','이미지 수'),('n_links','링크 수'),('is_contributor','작성자 CONTRIBUTOR'),('weekend','주말 작성')]:
            r1, p1, n1 = within_spearman(g, v, 'resp_7d'); r2, p2, n2 = within_spearman(g, v, 'log_hours')
            corr.append(dict(cohort=name, var=lab, rho_resp=r1, p_resp=p1, rho_speed=r2, p_speed=p2))
    pd.DataFrame(rows).to_csv(OUT/'odds_ratios.csv', index=False)
    pd.DataFrame(speed).to_csv(OUT/'speed.csv', index=False)
    pd.concat(rates).to_csv(OUT/'quartile_rates.csv', index=False)
    pd.DataFrame(corr).to_csv(OUT/'within_repo_spearman.csv', index=False)


if __name__ == '__main__':
    main()
