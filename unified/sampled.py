# 고정 해시 순서로 저장소당 최대 100건 추출
import hashlib, sys
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
import unified as U

CAP = 100
OUT = U.OUT / 'sampled100'; OUT.mkdir(parents=True, exist_ok=True)


def draw(d):
    h = (d.repo + '#' + d.number.astype(str)).map(lambda s: int(hashlib.sha256(s.encode()).hexdigest()[:12], 16))
    s = d.assign(_h=h).sort_values('_h').groupby('repo', group_keys=False).head(CAP).drop(columns='_h').copy()
    s['q'] = s.groupby('repo').strat_tfidf_mean.transform(lambda x: pd.qcut(x, 4, labels=False, duplicates='drop') + 1 if x.nunique() >= 4 else np.nan)
    s['hi'] = (s.q == 4).astype(float).where(s.q.isin([1, 4]))
    return s


def main():
    d, _, _ = U.load()
    s = draw(d)
    rows, speed, rates = [], [], []
    for name, sel in U.COHORTS.items():
        g = s[sel(s)]
        print(f"{name}: 이슈 {len(g):,}건", flush=True)
        for term, tn in [('polite_z', 'B2'), ('ridge_z', "A' 회귀")]:
            for y in ['resp_7d', 'resp_24h', 'resp_30d', 'maint_7d']:
                for st in ['단순', '+템플릿', '+모든 통제']:
                    if (y != 'resp_7d' or term != 'polite_z') and st != '+모든 통제': continue
                    try:
                        o = U.logit(g, y, term, st)
                    except Exception as e:
                        print(f"{name} {tn} {y} {st}: {type(e).__name__}", file=sys.stderr)
                        continue
                    o.update(cohort=name, measure=tn, outcome=y, stage=st); rows.append(o)
        for full in [False, True]:
            sp = U.ols(g, 'polite_z', full); sp.update(cohort=name, stage='+모든 통제' if full else '단순'); speed.append(sp)
        q = g.dropna(subset=['q']).groupby('q').agg(n=('resp_7d', 'size'), resp_7d=('resp_7d', 'mean'), template=('uses_template', 'mean')).reset_index(); q['cohort'] = name; rates.append(q)
    pd.DataFrame(rows).to_csv(OUT / 'odds_ratios.csv', index=False)
    pd.DataFrame(speed).to_csv(OUT / 'speed.csv', index=False)
    pd.concat(rates).to_csv(OUT / 'quartile_rates.csv', index=False)
    s[['repo', 'number']].to_csv(OUT / 'sampled_issue_ids.csv', index=False)


if __name__ == '__main__':
    main()
