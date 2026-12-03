"""Reproduce the four published issue-level politeness measures from raw releases.

의존성 버전은 results/measurement/environment.json에 있다.
"""
import os
import sys
import json
import hashlib
import sqlite3
import contextlib
import re
from pathlib import Path
from collections import defaultdict
from multiprocessing import get_context

from sources import ROOT, EXPANSION, PROBABILITY, EXPANSION_ISSUES, PROBABILITY_ISSUES

HERE = Path(__file__).resolve().parent
HISTORY = Path(os.environ.get("BATCH_HISTORY", HERE / "historical_templates.json")).resolve()
CACHE = HERE / "cache"
OUTPUT = HERE / "results/measurement"
BASE = ROOT
for folder in (CACHE,OUTPUT):
    folder.mkdir(exist_ok=True, parents=True)
for var in ("MPLCONFIGDIR", "XDG_CACHE_HOME"):
    os.environ.setdefault(var, str(CACHE))
for var in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[var] = "1"
import numpy as np
import pandas as pd
import joblib
from scipy.stats import spearmanr
from sklearn.model_selection import KFold, GridSearchCV, StratifiedKFold, cross_val_score
sys.path.insert(0,str(BASE))
with contextlib.chdir(BASE):
    import prep
    import train_politeness as train
with contextlib.chdir(HERE):
    import score_methods as methods

MODELS = [methods.TfidfCls, methods.TfidfReg, methods.StratCls, methods.StratTfidf]
KEY = ["repo_id","number"]
ID = ["repo","number"]
NPROC = int(os.environ.get("TEXT_WORKERS","3"))
NLP = PS = None
def log(*s):
    print(*s,flush=True)

def init_nlp():
    global NLP,PS
    import spacy
    from convokit import PolitenessStrategies
    NLP = spacy.load("en_core_web_sm", disable=["ner"])
    PS = PolitenessStrategies(verbose=0)

def parse_batch(texts):
    records = []
    for txt, doc in zip(texts,NLP.pipe([t.strip() for t in texts],batch_size=64), strict=True):
        values = PS.transform_utterance(txt, spacy_nlp=lambda _: doc).meta["politeness_strategies"]
        assert len(values)==21
        records.append((txt,bytes(values[k] for k in sorted(values))))
    return records

def strategy_matrix(raw):
    # 길이 제한은 전략 파서에만 적용
    texts = [str(t)[:2000] for t in raw]
    db = sqlite3.connect(CACHE/"strategies-v1.sqlite",timeout=120)
    db.execute("CREATE TABLE IF NOT EXISTS strategies (text TEXT PRIMARY KEY, vec BLOB NOT NULL) WITHOUT ROWID")
    found = dict(db.execute("SELECT text,vec FROM strategies"))
    missing = list(dict.fromkeys(t for t in texts if t not in found))
    if missing:
        log("Parsing distinct sentence/request texts",len(missing))
        batches = [missing[s:s+256] for s in range(0,len(missing),256)]
        with get_context("spawn").Pool(NPROC, initializer=init_nlp) as pool:
            for j,res in enumerate(pool.imap_unordered(parse_batch,batches)):
                db.executemany("INSERT OR IGNORE INTO strategies VALUES (?,?)",res)
                db.commit()
                found.update(res)
                if j%16==0: log("Parsed approx", min((j+1)*256,len(missing)), "of",len(missing))
    db.close()
    return np.frombuffer(b"".join(found[t] for t in texts),dtype=np.uint8).reshape(-1,21)

def train_models():
    with contextlib.chdir(BASE):
        corpus = train.load_corpus().reset_index(drop=True)
    X = strategy_matrix(corpus.text.tolist())
    scores = {m.name:np.zeros(len(corpus)) for m in MODELS}
    for tr,te in KFold(5,shuffle=True,random_state=42).split(corpus):
        for m in MODELS:
            scores[m.name][te] = m().fit(corpus.iloc[tr],X[tr]).predict(corpus.text.iloc[te],X[te])
    rows = []
    for name,p in scores.items():
        r = {"method":name,"evaluation":"recomputed 5-fold out-of-fold, seed 42",
             "spearman_all":spearmanr(p,corpus.score).statistic}
        for dom in ["SE","Wiki"]:
            mask=corpus.domain.eq(dom)
            r[f"spearman_{dom}"]=spearmanr(p[mask],corpus.score[mask]).statistic
        lab=corpus.y.notna()
        r["quartile_acc"]=((p[lab]>np.median(p[lab])).astype(int)==corpus.y[lab].astype(int)).mean()
        rows.append(r)
    vr=pd.read_csv(BASE/"results/method_validity.csv")
    tr=vr.query('method=="transformer"').iloc[0].to_dict()
    tr["evaluation"]="published zero-shot reference, corpus only, not rerun"
    rows.append(tr)
    pd.DataFrame(rows).merge(vr,on="method",suffixes=("","_published")).to_csv(OUTPUT/"method_validity.csv",index=False)
    final=[m().fit(corpus,X) for m in MODELS]
    lab=corpus.dropna(subset=["y"])
    cv=StratifiedKFold(5,shuffle=True,random_state=42)
    grid=GridSearchCV(train.make_pipe(),{"lr__C":[0.3,1,3,10]},cv=cv,scoring="accuracy").fit(lab.text,lab.y.astype(int))
    best=grid.best_params_["lr__C"]
    rep={"n_corpus":len(corpus),"n_train":len(lab),"best_C":best,"cv_accuracy_all":grid.best_score_,
         "grid_accuracies":dict(zip(["0.3","1","3","10"],grid.cv_results_["mean_test_score"]))}
    for dom in ["SE","Wiki"]:
        inside=lab.domain.eq(dom)
        p=train.make_pipe().set_params(lr__C=best)
        rep[f"cv_accuracy_{dom}"]=cross_val_score(p,lab.text[inside],lab.y[inside].astype(int),cv=cv).mean()
        p.fit(lab.text[inside],lab.y[inside].astype(int))
        rep[f"train_{dom}_test_other"]=(p.predict(lab.text[~inside])==lab.y[~inside]).mean()
    rep["published"]=json.loads((BASE/"data/ml_cv_report.json").read_text())
    (OUTPUT/"ml_cv_report.json").write_text(json.dumps(rep,indent=2))
    joblib.dump((final,grid.best_estimator_),CACHE/"models.joblib")
    log("Corpus/training finished",len(corpus))


# 응답 여부 없이 확장한 기존 4곳의 템플릿 사전
ENV = re.compile(r"\b(?:operating system|system info(?:rmation)?|environment|platform|architecture|device model|browser|version(?:s)?|cpu|gpu|installation method|installation type)\b|^(?:os|os/architecture|distro|device|hardware|distribution|build number)$",re.I)
LOG = re.compile(r"\b(?:logs?|stack ?trace|stacktrace|debug output|console output|crash report|traceback)\b",re.I)
CHECK = re.compile(r"\b(?:checklist|check list|before submitting|confirmation|acknowledgements?|acknowledgments?|prerequisites?|screenshots?)\b",re.I)
KIND_BUG = re.compile(r"(?:^|[\W_])(?:bug(?:s|report)?|defect|regression)(?:$|[\W_])",re.I)
KIND_FEAT = re.compile(r"(?:^|[\W_])(?:feat(?:ure)?(?:s|request)?|enhancement|proposal|suggestion)(?:$|[\W_])",re.I)
LABEL_BUG = re.compile(r"^(?:(?:type|kind|t)\s*[:/\-]\s*)?(?:bugs?|bug report|defect|regression)$",re.I)
LABEL_FEAT = re.compile(r"^(?:(?:type|kind|t)\s*[:/\-]\s*)?(?:feature(?: request)?|enhancement|suggestion|proposal|new feature)$",re.I)

def configure(raw, include_quarterly=True, write_audit=True):
    snapshots=defaultdict(list)
    for folder in (EXPANSION, PROBABILITY):
        for r in json.loads((folder / "templates.json").read_text()):
            snapshots[r["repo"]].append(("current",r))
    if include_quarterly:
        for r in json.loads(HISTORY.read_text()):
            snapshots[r["repo"]].append(("quarterly",r))
    audit=[]
    for repo,g in raw.groupby("repo",sort=True):
        legacy=prep.REPO_SHORT.get(repo)
        prep.REPO_SHORT[repo]=repo
        heads_dict=dict(prep.TEMPLATES.get(legacy,{}))
        kinds=dict(prep.TEMPLATE_KIND.get(legacy,{}))
        env=set(prep.ENV_SECTIONS.get(legacy,[]))
        logs=set(prep.LOG_SECTIONS.get(legacy,[]))
        meta=set(prep.META_SECTIONS.get(legacy,set()))
        combos={tuple(h) for h in heads_dict.values()}
        for state,r in snapshots[repo]:
            for name,detail in sorted((r.get("templates") or {}).items()):
                heads=[prep._norm(h) for h in detail.get("headings",[]) if h.strip()]
                if not heads or tuple(heads) in combos:
                    continue
                combos.add(tuple(heads))
                key=state+"/"+name
                heads_dict[key]=heads
                label=Path(name).name+" "+str(detail.get("name") or "")
                if KIND_BUG.search(label) and not KIND_FEAT.search(label):
                    kinds[key]="bug"
                elif KIND_FEAT.search(label) and not KIND_BUG.search(label):
                    kinds[key]="feature"
                for h in heads:
                    # 버전 경험을 묻는 서술형 질문 유지
                    if ENV.search(h) and (len(h.split())<=8 or re.match(r"^(?:what|which) (?:is |are |version|operating system)",h)):
                        env.add(h)
                    if LOG.search(h) and len(h.split())<=10:
                        logs.add(h)
                    if CHECK.search(h) and len(h.split())<=10:
                        meta.add(h)
        labs=sorted({x for s in g.labels.dropna().astype(str) for x in s.split("|") if x})
        rules=list(prep.LABEL_KIND.get(legacy,[]))
        rules.extend((x,"bug") for x in labs if LABEL_BUG.fullmatch(x))
        rules.extend((x,"feature") for x in labs if LABEL_FEAT.fullmatch(x))
        prep.TEMPLATES[repo]=heads_dict; prep.TEMPLATE_KIND[repo]=kinds
        prep.ENV_SECTIONS[repo]=sorted(env); prep.LOG_SECTIONS[repo]=sorted(logs)
        prep.META_SECTIONS[repo]=meta|env|logs
        prep.LABEL_KIND[repo]=list(dict.fromkeys(rules))
        audit.append({"repo":repo,"templates_with_headings":len(heads_dict),"field_headings_total":len(set().union(*heads_dict.values()) if heads_dict else set()),
                      "env_sections":json.dumps(sorted(env)),"log_sections":json.dumps(sorted(logs)),
                      "meta_sections":json.dumps(sorted(prep.META_SECTIONS[repo])),"label_rules":json.dumps(prep.LABEL_KIND[repo])})
    if write_audit:
        pd.DataFrame(audit).to_csv(OUTPUT/"template_field_rules.csv",index=False)
    assert len(raw.repo.unique())==len(audit)

def read_releases():
    fields=["repo","number","repo_id","issue_id","title","body","created_at","state_reason","author_association","author_is_bot",
            "issue_type","labels","opening_text_recovered","opening_title","opening_body"]
    parts=[]
    for cohort, path in (("expansion", EXPANSION_ISSUES), ("probability", PROBABILITY_ISSUES)):
        d=pd.read_csv(path,usecols=fields,keep_default_na=False)
        assert not d.duplicated(KEY).any()
        d["source"]=cohort
        parts.append(d)
    d=pd.concat(parts,ignore_index=True)
    memberships=pd.crosstab([d.repo_id,d.number],d.source).rename(columns=lambda x:"in_"+x)
    overlaps=d[d.duplicated(KEY,keep=False)]
    assert overlaps.groupby(KEY).issue_id.nunique().max()==1 if len(overlaps) else True
    d=d.drop_duplicates(KEY,keep="last").merge(memberships,on=KEY,validate="one_to_one").reset_index(drop=True)
    assert not d.issue_id.duplicated().any()
    d.author_is_bot=d.author_is_bot.astype(str).str.lower().isin(["1","true"])
    # prep.build용 임시 응답값, 텍스트 변수에는 미사용
    d["first_any_hours"]=np.nan;d["first_maint_hours"]=np.nan
    return d

COLUMNS=["repo_short","text","matched_template","uses_template","n_headings","self_structured","kind","kind_source",
         "ex_maintainer","ex_bot","ascii_ratio","ex_non_english","n_words","ex_too_short","dup","ex_auto","excluded",
         "has_code","n_code_blocks","has_log","env_filled","n_images","n_links","title_words","log_words",
         "is_contributor","vader_compound","vader_neg","month","weekend","hour_utc"]

def canonical(raw):
    return raw.str.replace("\r\n","\n",regex=False).str.replace("\r","\n",regex=False)

def legacy_ml_texts(d):
    # 기존 ml_scores.csv 재현용으로 본문 로그 줄 제거만 생략
    pattern=prep.LOG_LINE_RE
    try:
        prep.LOG_LINE_RE=re.compile(r"(?!)")
        return [prep.human_text(b,r)[0] for b,r in zip(d.body.fillna(""),d.repo_short)]
    finally:
        prep.LOG_LINE_RE=pattern

def prepare():
    raw=read_releases()
    configure(raw)
    current=raw.drop(columns=["opening_body","opening_title"]).copy()
    opening=raw[raw.opening_text_recovered.eq(1)].copy()
    opening["body"]=opening.opening_body; opening["title"]=opening.opening_title
    opening=opening.drop(columns=["opening_body","opening_title"])
    # 마크다운·제목만 바뀐 경우 원문 비교 결과 유지
    open_mask=raw.opening_text_recovered.eq(1)
    raw["opening_current_body_identical"]=pd.array(np.where(open_mask,raw.body==raw.opening_body,None),dtype="boolean")
    raw["opening_current_title_identical"]=pd.array(np.where(open_mask,raw.title==raw.opening_title,None),dtype="boolean")
    logs=[]
    for label,d in [("current",current),("opening",opening)]:
        d["body"]=canonical(d.body.fillna(""))
        d["title"]=canonical(d.title.fillna(""))
        path=CACHE/(label+"_prep_input.csv.gz")
        d.to_csv(path,index=False)
        log("Running original prep",label,len(d))
        f=prep.build(path)
        f["legacy_ml_text"]=legacy_ml_texts(f)
        cols=KEY+["title","legacy_ml_text"]+COLUMNS
        f[cols].to_parquet(CACHE/(label+"_prep.parquet"),index=False)
        logs.append((label,len(f),int(f.uses_template.sum()),int(f.excluded.sum())))
    raw[KEY+["repo","issue_id","in_expansion","in_probability","source","opening_text_recovered","opening_current_body_identical","opening_current_title_identical"]].to_parquet(CACHE/"membership.parquet",index=False)
    log("Prepared",logs)

def score(ds,models,ml):
    texts=ds.text.fillna("")
    sentences=[];indices=[]
    for i,t in enumerate(texts):
        ss=train.sentences(t);indices.extend([i]*len(ss));sentences.extend(ss)
    row_index,unique_sentences=pd.factorize(pd.Series(sentences),sort=False)
    counts=len(unique_sentences)
    log("Sentence occurrences / distinct",len(sentences),counts)
    strategy=strategy_matrix(unique_sentences)
    scores={m.name:m.predict(unique_sentences,strategy)[row_index] for m in models}
    outcomes=pd.DataFrame(scores);outcomes["index"]=indices
    means=outcomes.groupby("index").agg(["mean","max"])
    means.columns=[f"{a}_{b}" for a,b in means]
    means["n_sent"]=outcomes.groupby("index").size()
    legacy=ds.legacy_ml_text.fillna("")
    ml_indices=[];ml_sentences=[]
    for i,t in enumerate(legacy):
        ss=train.sentences(t)
        ml_indices.extend([i]*len(ss));ml_sentences.extend(ss)
    probs=ml.predict_proba(ml_sentences)[:,1]
    temp=pd.DataFrame({"i":ml_indices,"p":probs,"polite":(probs>0.5).astype(float)}).groupby("i")
    mm=temp.p.agg(ml_mean="mean",ml_min="min",ml_max="max",ml_n_sent="size").join(temp.polite.mean().rename("ml_share_polite"))
    scored=ds.drop(columns=["legacy_ml_text"]).reset_index(drop=True).join(means).join(mm)
    scored["ml_doc"]=ml.predict_proba((ds.title.fillna("")+". "+legacy).str.strip())[:,1]
    for c in ["n_sent","ml_n_sent"]:
        scored[c]=scored[c].fillna(0).astype(int)
    return scored

def build_features():
    models,ml=joblib.load(CACHE/"models.joblib")
    membership=pd.read_parquet(CACHE/"membership.parquet")
    for prefix in ["current","opening"]:
        d=pd.read_parquet(CACHE/(prefix+"_prep.parquet"))
        ds=score(d,models,ml).drop(columns=["title"])
        if prefix=="opening":
            ds=ds.rename(columns={c:"opening_"+c for c in ds.columns if c not in KEY})
        membership=membership.merge(ds,on=KEY,how="left",validate="one_to_one")
    assert membership.strat_tfidf_mean.notna().equals(membership.n_sent.gt(0))
    assert membership.opening_n_sent.notna().equals(membership.opening_text_recovered.eq(1))
    tmp=HERE/"features.tmp.csv.gz"
    membership.to_csv(tmp,index=False)
    tmp.replace(HERE/"features.csv.gz")
    log("Features completed",len(membership))

if __name__=="__main__" and sys.argv[1:]==["score"]:
    build_features()

def reference_check():
    # 기존 4곳의 템플릿 사전만 사용
    samples=[]
    for path in sorted((BASE/"data").glob("issues_*.csv")):
        src=pd.read_csv(path,low_memory=False)
        samples.append(src.sample(n=24,random_state=20261201))
    data=pd.concat(samples,ignore_index=True)
    data["title"]=canonical(data.title.fillna(""))
    data["body"]=canonical(data.body.fillna(""))
    path=CACHE/"qa_legacy_rows.csv.gz"
    data.to_csv(path,index=False)
    prepared=prep.build(path)
    prepared["legacy_ml_text"]=legacy_ml_texts(prepared)
    trained,ml=joblib.load(CACHE/"models.joblib")
    scored=score(prepared,trained,ml)
    orig=pd.read_csv(BASE/"data/scores_methods.csv").merge(pd.read_csv(BASE/"data/ml_scores.csv"),on=ID,validate="one_to_one")
    cols=[x for x in orig if x not in ID]
    d=scored[ID+cols].merge(orig,on=ID,validate="one_to_one",suffixes=("_here","_published"))
    rows=[]
    for col in cols:
        a=d[col+"_here"];b=d[col+"_published"]
        if col=="n_sent": b=b.fillna(0)
        mask=a.notna()&b.notna()
        dif=(a[mask]-b[mask]).abs()
        rows.append({"field":col,"n_draw":len(d),"n_scored_in_both":int(mask.sum()),
                     "count_same_missingness":int((a.isna()==b.isna()).sum()),
                     "mean_abs_diff":dif.mean(),"max_abs_diff":dif.max(),
                     "n_abs_diff_over_1e-4":int((dif>1e-4).sum())})
    pd.DataFrame(rows).to_csv(OUTPUT/"published_issue_score_check.csv",index=False)
    d.to_csv(OUTPUT/"published_issue_score_check_pairs.csv",index=False)
    log("Validated",len(d),"baseline issues.",rows)

def summarize():
    import importlib.metadata as md
    ds=pd.read_csv(HERE/"features.csv.gz",low_memory=False)
    cols=[m.name+"_mean" for m in MODELS]
    all_stats=[]; correlations=[]; opening=[]; projects=[]; extreme=[]
    for cohort,mask in [("unique_union",np.ones(len(ds),dtype=bool)),("expansion",ds.in_expansion.eq(1)),("probability_unweighted",ds.in_probability.eq(1))]:
        d=ds[mask]
        base=d[d.excluded.eq(0)&d.dup.eq(0)&d.n_sent.gt(0)]
        for c in cols:
            ps=base.groupby("repo")[c].agg(["count","mean","std"])
            projects.extend(dict(cohort=cohort,repo=r,method=c,**row.to_dict()) for r,row in ps.iterrows())
            for rank,nlargest in [("high",True),("low",False)]:
                ends=base.nlargest(3,c) if nlargest else base.nsmallest(3,c)
                for r in ends.itertuples(index=False):
                    extreme.append({"cohort":cohort,"method":c,"tail":rank,"repo":r.repo,"number":r.number,"value":getattr(r,c)})
            all_stats.append(dict(cohort=cohort,method=c,source_n=len(d),modelable_n=len(base),
                                   n_projects=base.repo.nunique(),**base[c].describe(percentiles=[.01,.25,.5,.75,.99]).to_dict()))
            for v in cols+["n_sent","log_words","vader_compound","uses_template"]:
                correlations.append(dict(cohort=cohort,method=c,covariate=v,n=len(base),spearman_rho=base[c].corr(base[v],method="spearman")))
        recovered=d.opening_text_recovered.eq(1)
        eligible=(d.excluded.eq(0)&d.dup.eq(0)&d.n_sent.gt(0)&d.opening_excluded.eq(0)&d.opening_dup.eq(0)&d.opening_n_sent.gt(0))
        changed=(d.opening_current_body_identical.eq(False)|d.opening_current_title_identical.eq(False))
        for stratum,valid in [("all_pairs",recovered),("changed_raw_title_or_body",recovered&changed)]:
            p=d[valid&eligible]
            for c in cols:
                diff=p[c]-p["opening_"+c]
                opening.append(dict(cohort=cohort,pair_stratum=stratum,method=c,source_n=len(d),n_opening_recovered=int(recovered.sum()),
                                    n_pairs_in_stratum=int(valid.sum()),n_modelable_pairs=len(p),
                                    spearman_rho=p[c].corr(p["opening_"+c],method="spearman"),mean_current_minus_opening=diff.mean(),
                                    median_abs_diff=diff.abs().median(),p90_abs_diff=diff.abs().quantile(.9),
                                    mean_abs_diff=diff.abs().mean(),fraction_abs_diff_gt_0_05=diff.abs().gt(.05).mean()))
    for filename,rows in [("score_summary",all_stats),("score_correlations",correlations),("opening_current_agreement",opening),
                          ("score_means_by_project",projects),("extreme_issue_ids",extreme)]:
        pd.DataFrame(rows).to_csv(OUTPUT/(filename+".csv"),index=False)
    report=json.loads((OUTPUT/"ml_cv_report.json").read_text())
    report.update(n_issues_scored_current=int(ds.n_sent.gt(0).sum()),n_current_sentences=int(ds.n_sent.sum()),
                  n_older_ml_current_sentences=int(ds.ml_n_sent.sum()),n_older_ml_opening_sentences=int(ds.opening_ml_n_sent.sum()),
                  n_issues_scored_opening=int(ds.opening_n_sent.gt(0).sum()),n_opening_sentences=int(ds.opening_n_sent.sum()))
    model=joblib.load(CACHE/"models.joblib")[1]
    coef=model.named_steps["lr"].coef_[0];vocab=model.named_steps["tfidf"].get_feature_names_out()
    report.update(top_polite_terms=vocab[np.argsort(coef)[-20:]][::-1].tolist(),top_impolite_terms=vocab[np.argsort(coef)[:20]].tolist())
    (OUTPUT/"ml_cv_report.json").write_text(json.dumps(report,indent=2))
    env={"python":sys.version,"packages":{name:md.version(name) for name in ["numpy","pandas","scipy","scikit-learn","spacy","en-core-web-sm","convokit","vaderSentiment","pyarrow","statsmodels"]},
         "original_files_sha256":{str(name):hashlib.sha256((BASE/name).read_bytes()).hexdigest() for name in ["prep.py","score_methods.py","train_politeness.py","data/corpus/stack-exchange.annotated.csv","data/corpus/wikipedia.annotated.csv"]},
         "source_issues_sha256":{path.name:hashlib.sha256(path.read_bytes()).hexdigest()
                                 for path in (EXPANSION_ISSUES, PROBABILITY_ISSUES)},
         "quarterly_template_snapshot_sha256":hashlib.sha256(HISTORY.read_bytes()).hexdigest(),
         "default_text":"current title/body with CRLF/CR expanded to LF before regexes; original prep strips headings, metadata, code, log lines and markup; issue score averages parsed sentences with >=3 words from cleaned body only",
         "historical_ml":"The earlier ml_* scores retain unfenced log lines. The four main scores remove them.",
         "opening_text":"Strict recovered opening title/body only; project template definitions and issue type/labels/author associations are observed metadata; historical labels at issue creation unknown.",
         "template_matching":"Current and quarterly default-branch variants union, same heading matching threshold as original. Does not establish a form was active on issue creation. Headings must use #, ## or ###. Field/issue-type dictionaries generalized using lexical rules, enumerated in template_field_rules.csv. No-heading templates cannot match.",
         "corpus_validity":"Author-labeled GitHub politeness outcomes unavailable. Corpus validation asks how an issue-text proxy tracks human politeness judgments on Stack Exchange/Wikipedia requests.",
         "reference_only":"Transformer results come from the corpus check. Earlier rule-based counts are in legacy_rule_features.csv.gz.",
         "method_association":"See results/classic/pooled_models.csv and project_models.csv for comparison models. Results/measurement descriptive summaries are unweighted; probability-sample population models are separate."}
    (OUTPUT/"environment.json").write_text(json.dumps(env,indent=2))

if __name__=="__main__" and sys.argv[1:]==["summarize"]:
    summarize()

def template_sensitivity():
    raw=read_releases()
    configure(raw,include_quarterly=False,write_audit=False)
    prime=pd.read_parquet(CACHE/"current_prep.parquet").set_index(KEY)
    rows=[]
    for r in raw.itertuples(index=False):
        body=r.body.replace("\r\n","\n").replace("\r","\n")
        cleaned,headings=prep.human_text(body,r.repo)
        name,_=prep.match_template(headings,r.repo)
        joint=prime.loc[(r.repo_id,r.number)]
        rows.append({"repo":r.repo,"in_probability":r.in_probability,"in_expansion":r.in_expansion,
                     "current_templates_match":bool(name),"pooled_templates_match":bool(joint.uses_template),
                     "changed_match_status":bool(name)!=bool(joint.uses_template),
                     "changed_prepared_body":cleaned!=joint.text,
                     "changed_issue_kind":prep.kind_of(r.repo,name,r.issue_type,r.labels)[0]!=joint.kind})
    df=pd.DataFrame(rows)
    groups=["current_templates_match","pooled_templates_match","changed_match_status","changed_prepared_body","changed_issue_kind"]
    grouped=[]
    for cohort,g in [("unique_union",df),("expansion",df[df.in_expansion.eq(1)]),("probability_unweighted",df[df.in_probability.eq(1)])]:
        grouped.append(dict(cohort=cohort,issues=len(g),**g[groups].sum().to_dict()))
    pd.DataFrame(grouped).to_csv(OUTPUT/"current_vs_quarterly_template_sensitivity.csv",index=False)


def add_rules():
    # 정리된 본문에 기존 지표 규칙 적용
    defs=json.loads((HERE/"legacy_rules.json").read_text())["definitions"]
    feats=pd.read_csv(HERE/"features.csv.gz",low_memory=False,keep_default_na=False)
    existing_rules=[]
    for prefix,label in [("","current"),("opening_","opening")]:
        d=pd.read_parquet(CACHE/(label+"_prep.parquet"))
        low=(d.title.fillna("")+"\n"+d.text.fillna("")).str.lower()
        res=d[KEY].copy()
        for dictionary,target,abbr in [("POLITE","polite","p_"),("RUDE","rude","r_")]:
            fields=[]
            for k,p in defs[dictionary].items():
                cname=prefix+abbr+k
                res[cname]=low.str.contains(p,regex=True,flags=re.M).astype(int)
                fields.append(cname)
            count=prefix+target+"_n";res[count]=res[fields].sum(axis=1)
            res[prefix+"is_"+target]=res[count].gt(0).astype(int)
        fields=[c for c in res.columns if c not in KEY]
        feats=feats.drop(columns=[c for c in fields if c in feats])
        feats=feats.merge(res,on=KEY,how="left",validate="one_to_one")
        existing_rules+=fields
    feats[KEY+existing_rules].to_csv(OUTPUT/"legacy_rule_features.csv.gz",index=False)
    rows=[]
    for co,idx in [("unique_union",np.ones(len(feats),dtype=bool)),("expansion",feats.in_expansion==1),("probability_unweighted",feats.in_probability==1)]:
        sub=feats[idx&(feats.excluded==0)&(feats.dup==0)&(feats.n_sent>0)]
        for m in [cl.name for cl in MODELS]:
            rows.append(dict(cohort=co,method=m,n=len(sub),spearman_vs_polite_n=pd.to_numeric(sub[m+"_mean"]).corr(sub.polite_n,method="spearman")))
    pd.DataFrame(rows).to_csv(OUTPUT/"legacy_rule_agreement.csv",index=False)


def method_associations():
    # 분석 표본의 점수 표준편차로 계수 환산
    results=HERE/"results/classic"
    scores=[m.name+"_mean" for m in MODELS]
    feats=pd.read_csv(HERE/"features.csv.gz",usecols=KEY+scores+["n_sent","excluded","dup","in_probability","in_expansion","repo"])
    scales=pd.read_csv(results/"score_scales.csv").set_index("term")
    for term in scores:
        if not np.isclose(scales.loc[term,"sd"],feats[term].std(),rtol=1e-10,atol=1e-12):
            raise ValueError("Classic coefficient scales do not match frozen features.")
    base=feats[feats.n_sent.gt(0)&feats.excluded.eq(0)&feats.dup.eq(0)]
    cohorts={"union":base,"probability156_unweighted":base[base.in_probability.eq(1)],"expansion57":base[base.in_expansion.eq(1)],
             "novel_projects":base[~base.repo.str.lower().isin(["golang/go","denoland/deno","ollama/ollama","open-webui/open-webui"])]}
    for file,target in [("pooled_models","method_or"),("project_models","method_or_by_project")]:
        d=pd.read_csv(results/(file+".csv"))
        keep=d.term.isin(scores)
        if file=="pooled_models":
            keep &= d["sample"].eq("base")&((d.outcome.eq("resp_7d")&d.model.isin(["project_only","full"]))|(d.outcome.eq("log_hours_ever")&d.model.eq("full")))
        else:
            keep &= d.model.eq("full")&d.outcome.eq("resp_7d")
        d=d[keep].copy()
        if set(d.cohort)!=set(cohorts):
            raise ValueError("Classic outputs have not finished.")
        original_sd=d.term.map(scales.sd)
        adjusted_sd=[cohorts[c][t].std() for c,t in zip(d.cohort,d.term)]
        fac=adjusted_sd/original_sd
        d["score_sd_after_exclusions"]=adjusted_sd
        for fld in ["coef","se"]:
            d[fld]*=fac
        is_or=d.scale.eq("odds_ratio")
        for fld in ["lo","hi"]:
            d.loc[~is_or,fld]*=fac[~is_or]
            d.loc[is_or,fld]=np.exp(np.log(d.loc[is_or,fld])*fac[is_or])
        d.loc[is_or,"OR"]=np.exp(d.loc[is_or,"coef"])
        d.to_csv(OUTPUT/(target+".csv"),index=False)
    log("측정 방식별 회귀표 저장")


if __name__=="__main__":
    import argparse
    stages={"train":train_models,"prepare":prepare,"score":build_features,"check":reference_check,
            "summarize":summarize,"rules":add_rules,"templates":template_sensitivity,"compare":method_associations}
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage",choices=list(stages))
    stages[parser.parse_args().stage]()
