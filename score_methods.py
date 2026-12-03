import json
import os
import re
import sys
import time

import numpy as np
import pandas as pd
from scipy import stats
from scipy.sparse import csr_matrix, hstack
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.model_selection import KFold
from sklearn.preprocessing import StandardScaler

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from train_politeness import load_corpus, sentences  # noqa: E402

SEED = 42
os.makedirs("data/cache", exist_ok=True)
T0 = time.time()


def log(*a):
    print(f"[{(time.time()-T0)/60:5.1f}분]", *a, flush=True)


def strategies(texts, cache):
    # ConvoKit 정중함 전략 21개의 0/1 행렬
    if os.path.exists(cache):
        return pd.read_parquet(cache)
    import spacy
    from convokit import PolitenessStrategies
    nlp = spacy.load("en_core_web_sm", disable=["ner"])
    ps = PolitenessStrategies(verbose=0)
    rows = []
    for i, t in enumerate(texts):
        try:
            u = ps.transform_utterance(str(t)[:2000], spacy_nlp=nlp)
            rows.append(u.meta["politeness_strategies"])
        except Exception:
            rows.append({})
        if (i + 1) % 20000 == 0:
            log(f"  전략 추출 {i+1}/{len(texts)}")
    df = pd.DataFrame(rows).fillna(0).astype(np.int8)
    df.columns = [c.replace("feature_politeness_==", "").replace("==", "") for c in df.columns]
    df.to_parquet(cache)
    return df


def transformer_scores(texts, cache, batch=64):
    # polite-guard 4등급 확률의 기대값 (0~1)
    if os.path.exists(cache):
        return pd.read_parquet(cache)["score"].values
    import torch
    from transformers import pipeline
    dev = "mps" if torch.backends.mps.is_available() else -1
    clf = pipeline("text-classification", model="Intel/polite-guard", device=dev, top_k=None, truncation=True, max_length=128)
    w = {"impolite": 0.0, "neutral": 1 / 3, "somewhat polite": 2 / 3, "polite": 1.0}
    out = np.zeros(len(texts))
    texts = [str(t)[:1000] for t in texts]
    for s in range(0, len(texts), batch):
        res = clf(texts[s:s + batch], batch_size=batch)
        for j, r in enumerate(res):
            out[s + j] = sum(w[d["label"]] * d["score"] for d in r)
        if (s // batch) % 200 == 0:
            log(f"  트랜스포머 {s}/{len(texts)}")
    pd.DataFrame({"score": out}).to_parquet(cache)
    return out


def tfidf():
    return TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True)


class TfidfCls:
    name = "tfidf_cls"
    def fit(self, c, s=None):
        lab = c.dropna(subset=["y"])
        self.v = tfidf().fit(lab.text)
        self.m = LogisticRegression(C=1, max_iter=2000).fit(self.v.transform(lab.text), lab.y.astype(int))
        return self
    def predict(self, texts, s=None):
        return self.m.predict_proba(self.v.transform(texts))[:, 1]


class TfidfReg:
    name = "tfidf_reg"
    def fit(self, c, s=None):
        self.v = tfidf().fit(c.text)
        self.m = Ridge(alpha=1.0).fit(self.v.transform(c.text), c.score)
        self.ref = np.sort(c.score.values)          # 사람 평가 분포를 기준으로 백분위 변환
        return self
    def predict(self, texts, s=None):
        p = self.m.predict(self.v.transform(texts))
        return np.searchsorted(self.ref, p) / len(self.ref)


class StratCls:
    name = "strat_cls"
    def fit(self, c, s):
        lab = c.y.notna()
        self.sc = StandardScaler().fit(s[lab.values])
        self.m = LogisticRegression(C=1, max_iter=2000).fit(self.sc.transform(s[lab.values]), c.y[lab].astype(int))
        return self
    def predict(self, texts, s):
        return self.m.predict_proba(self.sc.transform(s))[:, 1]


class StratTfidf:
    name = "strat_tfidf"
    def fit(self, c, s):
        lab = c.y.notna()
        self.v = tfidf().fit(c.text[lab])
        self.sc = StandardScaler().fit(s[lab.values])
        X = hstack([self.v.transform(c.text[lab]), csr_matrix(self.sc.transform(s[lab.values]))])
        self.m = LogisticRegression(C=1, max_iter=3000).fit(X, c.y[lab].astype(int))
        return self
    def predict(self, texts, s):
        X = hstack([self.v.transform(texts), csr_matrix(self.sc.transform(s))])
        return self.m.predict_proba(X)[:, 1]


def main():
    c = load_corpus().reset_index(drop=True)
    log(f"코퍼스 {len(c)}건. 전략 추출 시작")
    s_corpus = strategies(c.text.tolist(), "data/cache/strat_corpus.parquet")
    cols = list(s_corpus.columns)
    log(f"코퍼스 전략 {s_corpus.shape}")

    kf = KFold(5, shuffle=True, random_state=SEED)
    models = [TfidfCls, TfidfReg, StratCls, StratTfidf]
    oof = {M.name: np.zeros(len(c)) for M in models}
    for k, (tr, te) in enumerate(kf.split(c)):
        ctr, cte = c.iloc[tr], c.iloc[te]
        for M in models:
            m = M().fit(ctr, s_corpus.iloc[tr].values)
            oof[M.name][te] = m.predict(cte.text, s_corpus.iloc[te].values)
        log(f"  폴드 {k+1}/5 완료")
    log("트랜스포머: 코퍼스 채점")
    oof["transformer"] = transformer_scores(c.text.tolist(), "data/cache/transformer_corpus.parquet")

    rows = []
    for name, p in oof.items():
        r = {"method": name, "spearman_all": stats.spearmanr(p, c.score)[0]}
        for dom in ["SE", "Wiki"]:
            m = c.domain == dom
            r[f"spearman_{dom}"] = stats.spearmanr(p[m], c.score[m])[0]
        lab = c.y.notna()
        r["quartile_acc"] = ((p[lab] > np.median(p[lab])).astype(int) == c.y[lab].astype(int)).mean()
        rows.append(r)
    val = pd.DataFrame(rows).sort_values("spearman_all", ascending=False)
    val.to_csv("results/method_validity.csv", index=False)
    log("\n[코퍼스 타당성: 사람 점수와의 스피어만 ρ / 상·하위 25% 정확도]\n" + val.round(3).to_string(index=False))

    d = pd.read_csv("data/issues_prepared.csv", low_memory=False, usecols=["repo", "number", "text"])
    d["text"] = d["text"].fillna("")
    sents, idx = [], []
    for i, t in enumerate(d.text):
        for s_ in sentences(t):
            sents.append(s_)
            idx.append(i)
    log(f"이슈 {len(d)}건 → 문장 {len(sents)}개. 전략 추출 시작")
    s_sent = strategies(sents, "data/cache/strat_sentences.parquet").reindex(columns=cols, fill_value=0)
    log("문장 전략 완료. 최종 모델 학습·채점")
    preds = {}
    for M in models:
        m = M().fit(c, s_corpus.values)
        preds[M.name] = m.predict(sents, s_sent.values)
    if os.environ.get("SKIP_TRANSFORMER") != "1":
        log("트랜스포머: 문장 채점")
        preds["transformer"] = transformer_scores(sents, "data/cache/transformer_sentences.parquet")

    sdf = pd.DataFrame(preds)
    sdf["i"] = idx
    agg = sdf.groupby("i").agg(["mean", "max"])
    agg.columns = [f"{a}_{b}" for a, b in agg.columns]
    agg["n_sent"] = sdf.groupby("i").size()
    out = d[["repo", "number"]].join(agg)
    out.to_csv("data/scores_methods.csv", index=False)
    log(f"저장: data/scores_methods.csv ({(out.n_sent > 0).sum()}건 채점)")
    log("[이슈 점수 요약]\n" + out[[c_ for c_ in out.columns if c_.endswith("_mean")]].describe().round(3).to_string())


if __name__ == "__main__":
    main()
