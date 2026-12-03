import json
import re

import joblib
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GridSearchCV, StratifiedKFold, cross_val_score
from sklearn.pipeline import Pipeline

SEED = 42


def load_corpus():
    se = pd.read_csv("data/corpus/stack-exchange.annotated.csv")
    wk = pd.read_csv("data/corpus/wikipedia.annotated.csv")
    se["domain"], wk["domain"] = "SE", "Wiki"
    c = pd.concat([se, wk], ignore_index=True)[["domain", "Request", "Normalized Score"]]
    c = c.rename(columns={"Request": "text", "Normalized Score": "score"})
    c["text"] = c["text"].astype(str).str.replace(r"<url>|<link>", " ", regex=True)
    # 커뮤니티별 상·하위 25%
    lab = []
    for dom, g in c.groupby("domain"):
        q1, q3 = g["score"].quantile([0.25, 0.75])
        y = pd.Series(np.nan, index=g.index)
        y[g["score"] >= q3] = 1
        y[g["score"] <= q1] = 0
        lab.append(y)
    c["y"] = pd.concat(lab)
    return c


def make_pipe():
    return Pipeline([
        ("tfidf", TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True, lowercase=True)),
        ("lr", LogisticRegression(max_iter=2000, random_state=SEED)),
    ])


def sentences(text):
    t = re.sub(r"\s+", " ", str(text)).strip()
    if not t:
        return []
    parts = re.split(r"(?<=[.!?])\s+|\n+", t)
    return [p.strip() for p in parts if len(p.split()) >= 3]


def main():
    c = load_corpus()
    lab = c.dropna(subset=["y"]).copy()
    lab["y"] = lab["y"].astype(int)
    print(f"코퍼스 {len(c)}건 → 학습용(상/하위 25%) {len(lab)}건: SE {sum(lab.domain=='SE')}, Wiki {sum(lab.domain=='Wiki')}")

    cv = StratifiedKFold(5, shuffle=True, random_state=SEED)
    grid = GridSearchCV(make_pipe(), {"lr__C": [0.3, 1, 3, 10]}, cv=cv, scoring="accuracy", n_jobs=-1)
    grid.fit(lab["text"], lab["y"])
    best_c = grid.best_params_["lr__C"]
    print(f"최적 C={best_c}, 교차 검증 정확도 {grid.best_score_:.3f}")
    for p, m in zip(grid.cv_results_["params"], grid.cv_results_["mean_test_score"]):
        print(f"   C={p['lr__C']}: {m:.3f}")

    report = {"n_corpus": int(len(c)), "n_train": int(len(lab)), "best_C": best_c,
              "cv_accuracy_all": round(float(grid.best_score_), 4)}
    # 도메인 내부 및 교차 도메인 검증
    for dom in ["SE", "Wiki"]:
        g = lab[lab.domain == dom]
        pipe = make_pipe().set_params(lr__C=best_c)
        acc = cross_val_score(pipe, g["text"], g["y"], cv=cv, scoring="accuracy").mean()
        report[f"cv_accuracy_{dom}"] = round(float(acc), 4)
        other = lab[lab.domain != dom]
        pipe.fit(g["text"], g["y"])
        report[f"train_{dom}_test_other"] = round(float((pipe.predict(other["text"]) == other["y"]).mean()), 4)
    print(json.dumps(report, indent=1))

    model = make_pipe().set_params(lr__C=best_c).fit(lab["text"], lab["y"])
    joblib.dump(model, "data/politeness_model.joblib")

    # 해석용 계수 상·하위 단어
    vocab = np.array(model.named_steps["tfidf"].get_feature_names_out())
    coef = model.named_steps["lr"].coef_[0]
    top_pos = vocab[np.argsort(coef)[-20:]][::-1].tolist()
    top_neg = vocab[np.argsort(coef)[:20]].tolist()
    report["top_polite_terms"] = top_pos
    report["top_impolite_terms"] = top_neg
    print("정중 쪽 상위 단어:", top_pos)
    print("무례 쪽 상위 단어:", top_neg)

    d = pd.read_csv("data/issues_prepared.csv", low_memory=False, usecols=["repo", "number", "title", "text"])
    d["text"] = d["text"].fillna("")
    d["title"] = d["title"].fillna("")
    rows = []
    all_sents, idx = [], []
    for i, (t, tt) in enumerate(zip(d["text"], d["title"])):
        ss = sentences(t)
        for s in ss:
            all_sents.append(s)
            idx.append(i)
    probs = model.predict_proba(all_sents)[:, 1] if all_sents else np.array([])
    sdf = pd.DataFrame({"i": idx, "p": probs})
    agg = sdf.groupby("i")["p"].agg(ml_mean="mean", ml_max="max", ml_min="min", ml_n_sent="size",
                                    ml_share_polite=lambda x: (x > 0.5).mean())
    doc_text = (d["title"] + ". " + d["text"]).str.strip()
    doc_p = model.predict_proba(doc_text)[:, 1]
    out = d[["repo", "number"]].copy()
    out = out.join(agg)
    out["ml_doc"] = doc_p
    out.loc[out["ml_n_sent"].isna(), "ml_n_sent"] = 0
    out.to_csv("data/ml_scores.csv", index=False)
    report["n_issues_scored"] = int((out["ml_n_sent"] > 0).sum())
    report["n_sentences"] = int(len(all_sents))
    with open("data/ml_cv_report.json", "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print(f"이슈 {len(out)}건 중 문장 있는 {report['n_issues_scored']}건 채점, 문장 {len(all_sents)}개 → data/ml_scores.csv")
    print(out[["ml_mean", "ml_max", "ml_doc"]].describe().round(3))


if __name__ == "__main__":
    main()
