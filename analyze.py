import warnings

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from scipy import stats
from statsmodels.stats.contingency_tables import StratifiedTable

warnings.filterwarnings("ignore")
pd.set_option("display.width", 220)
pd.set_option("display.max_columns", 30)

REPOS = ["deno", "go", "ollama", "open-webui"]
MEASURES = [("polite_z", "B2 전략+TF-IDF"), ("tfidf_reg_z", "A' TF-IDF 회귀"), ("strat_cls_z", "B 전략만"), ("tfidf_cls_z", "A TF-IDF 분류")]
MAIN = "polite_z"
CONTROL_VARS = ["uses_template", "kind", "log_words", "has_code", "has_log", "env_filled", "n_images", "n_links",
                "self_structured", "is_contributor", "weekend", "month"]
def controls(df, extra=()):
    # 표본에서 두 값 이상인 통제 변수만
    terms = list(extra)
    for v in CONTROL_VARS:
        if df[v].nunique() < 2:
            continue
        terms.append(f"C({v})" if v in ("kind", "month") else v)
    return " + ".join(terms)


def load():
    d = pd.read_csv("data/issues_prepared.csv", low_memory=False)
    m = pd.read_csv("data/scores_methods.csv")
    d = d.merge(m, on=["repo", "number"], how="left")
    d["polite"] = d["strat_tfidf_mean"]
    d["polite_max"] = d["strat_tfidf_max"]
    for src, dst in [("polite", "polite_z"), ("tfidf_reg_mean", "tfidf_reg_z"), ("strat_cls_mean", "strat_cls_z"),
                     ("tfidf_cls_mean", "tfidf_cls_z"), ("vader_neg", "vader_neg_z")]:
        d[dst] = (d[src] - d[src].mean()) / d[src].std()
    return d


def base_sample(d, include_dup=False):
    b = d[(d["excluded"] == 0) & (d["n_sent"].fillna(0) > 0)]
    if not include_dup:
        b = b[b["dup"] == 0]
    b = b.copy()
    # 저장소 내 정중함 사분위 (낮음 1, 높음 4)
    b["polite_q"] = b.groupby("repo_short")["polite"].transform(lambda x: pd.qcut(x, 4, labels=[1, 2, 3, 4])).astype(int)
    b["hi"] = (b["polite_q"] == 4).astype(int)
    b["lo"] = (b["polite_q"] == 1).astype(int)
    return b


def logit_or(df, outcome, term, rhs_extra="", label=""):
    formula = f"{outcome} ~ {term}" + (f" + {rhs_extra}" if rhs_extra else "")
    try:
        res = smf.logit(formula, data=df).fit(disp=0, maxiter=200)
        return dict(model=label, term=term, outcome=outcome, OR=np.exp(res.params[term]),
                    lo=np.exp(res.conf_int().loc[term][0]), hi=np.exp(res.conf_int().loc[term][1]), p=res.pvalues[term], n=int(res.nobs))
    except Exception as e:
        return dict(model=label, term=term, outcome=outcome, OR=np.nan, lo=np.nan, hi=np.nan, p=np.nan, n=len(df), err=str(e)[:60])


def ols_coef(df, outcome, term, rhs_extra="", label=""):
    formula = f"{outcome} ~ {term}" + (f" + {rhs_extra}" if rhs_extra else "")
    res = smf.ols(formula, data=df).fit()
    lo, hi = res.conf_int().loc[term]
    return dict(model=label, term=term, outcome=outcome, coef=res.params[term], lo=lo, hi=hi, p=res.pvalues[term], n=int(res.nobs))


def per_repo(b):
    rows_or, rows_speed, rows_rate, rows_corr = [], [], [], []
    for r in REPOS:
        g = b[b["repo_short"] == r]
        q = g.groupby("polite_q").agg(n=("number", "size"), polite=("polite", "mean"), resp_24h=("resp_24h", "mean"),
                                      resp_7d=("resp_7d", "mean"), resp_30d=("resp_30d", "mean"), uses_template=("uses_template", "mean"),
                                      self_structured=("self_structured", "mean"))
        q["median_hours"] = g[g.responded == 1].groupby("polite_q")["first_any_hours"].median()
        q.insert(0, "repo", r)
        rows_rate.append(q.reset_index())
        ext = g[g.polite_q.isin([1, 4])]
        tmpl_term = "uses_template" if r != "deno" else "self_structured"
        for term, tname in MEASURES + [("hi", "B2 상위25% vs 하위25%"), ("vader_neg_z", "VADER 부정(1SD)")]:
            df_ = ext if term == "hi" else g
            for rhs, lab in [("", "단순"), (tmpl_term, "+템플릿"), (controls(df_), "+모든 통제")]:
                for out in ["resp_7d", "resp_24h", "resp_30d"]:
                    if out != "resp_7d" and term not in (MAIN, "tfidf_reg_z"):
                        continue
                    o = logit_or(df_, out, term, rhs, lab)
                    o.update(repo=r, measure=tname)
                    rows_or.append(o)
        gr = g[g["responded"] == 1]
        for term, tname in MEASURES[:2]:
            for rhs, lab in [("", "단순"), (controls(gr), "+모든 통제")]:
                o = ols_coef(gr, "log_hours", term, rhs, lab); o.update(repo=r, measure=tname); rows_speed.append(o)
        cols = ["polite", "tfidf_reg_mean", "strat_cls_mean", "vader_compound", "uses_template", "self_structured", "kind_bug",
                "log_words", "has_code", "has_log", "env_filled", "n_images", "n_links", "is_contributor", "weekend"]
        gg = g.assign(kind_bug=(g.kind == "bug").astype(int))
        for c in cols:
            if gg[c].nunique() < 2:
                continue
            for out in ["resp_7d", "resp_24h"]:
                rho, p = stats.spearmanr(gg[c], gg[out])
                rows_corr.append(dict(repo=r, var=c, outcome=out, rho=rho, p=p))
            rho, p = stats.spearmanr(gg.loc[gg.responded == 1, c], gg.loc[gg.responded == 1, "log_hours"])
            rows_corr.append(dict(repo=r, var=c, outcome="log_hours(응답받은 이슈)", rho=rho, p=p))
    return pd.DataFrame(rows_or), pd.DataFrame(rows_speed), pd.concat(rows_rate, ignore_index=True), pd.DataFrame(rows_corr)


def pooled(b, label="기본"):
    rows = []
    ext = b[b.polite_q.isin([1, 4])]
    tabs = [pd.crosstab(g["hi"], g["resp_7d"]).reindex(index=[1, 0], columns=[1, 0]).values for _, g in ext.groupby("repo_short")]
    st = StratifiedTable(np.stack(tabs, axis=2))
    lo_, hi_ = st.oddsratio_pooled_confint()
    rows.append(dict(sample=label, measure="B2 상위25% vs 하위25%", model="CMH(레포 층화)", outcome="resp_7d", OR=st.oddsratio_pooled, lo=lo_, hi=hi_,
                     p=st.test_null_odds().pvalue, n=len(ext)))
    for term, tname in MEASURES + [("hi", "B2 상위25% vs 하위25%"), ("vader_neg_z", "VADER 부정(1SD)")]:
        df_ = ext if term == "hi" else b
        for rhs, lab in [("C(repo_short)", "+레포"), ("C(repo_short) + uses_template", "+레포+템플릿"), (controls(df_, ["C(repo_short)"]), "+레포+모든 통제")]:
            for out in ["resp_7d", "resp_24h", "resp_30d"]:
                if out != "resp_7d" and term not in (MAIN, "tfidf_reg_z"):
                    continue
                o = logit_or(df_, out, term, rhs, lab); o.update(sample=label, measure=tname); rows.append(o)
    o = logit_or(b, "maint_7d", MAIN, controls(b, ["C(repo_short)"]), "+레포+모든 통제"); o.update(sample=label, measure="B2 (메인테이너 응답 기준)"); rows.append(o)
    gr = b[b.responded == 1]
    for term, tname in MEASURES[:2]:
        o = ols_coef(gr, "log_hours", term, controls(gr, ["C(repo_short)"]), "+레포+모든 통제")
        rows.append(dict(sample=label, measure=tname, model="+레포+모든 통제", outcome="log_hours", OR=np.nan, coef=o["coef"], lo=o["lo"], hi=o["hi"], p=o["p"], n=o["n"]))
    return pd.DataFrame(rows)


def main():
    d = load()
    b = base_sample(d)
    or_tab, speed_tab, rate_tab, corr_tab = per_repo(b)
    pooled_tab = pooled(b, "기본")
    pooled_dup = pooled(base_sample(d, include_dup=True), "중복 포함")
    pooled_none = pooled(base_sample(d[d.is_contributor == 0]), "CONTRIBUTOR 제외")
    or_tab.to_csv("results/or_by_repo.csv", index=False)
    speed_tab.to_csv("results/speed_by_repo.csv", index=False)
    rate_tab.to_csv("results/rates_by_repo.csv", index=False)
    corr_tab.to_csv("results/spearman_by_repo.csv", index=False)
    pd.concat([pooled_tab, pooled_dup, pooled_none]).to_csv("results/pooled.csv", index=False)
    print("기존 4개 저장소의 분석표를 results/에 저장했다.")


if __name__ == "__main__":
    main()
