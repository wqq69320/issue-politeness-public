# 고정 난수로 프로젝트 선정, 이슈 ID와 응답 결측 유지
import argparse
import concurrent.futures as cf
import csv
import gzip
import json
import sqlite3
from collections import Counter
from pathlib import Path
from stage2 import rank, DESIGN
from allocation import allocate
from screen import DEFAULT_SEED
from weights import occupied_minutes, inclusion
from bulk_fetch import fetch_batch
from metadata_stage import save

P=Path(__file__).resolve().parent

def all_eligible():
    draws=json.loads((P/"phase2.json").read_text())
    decisions=json.loads((P/"scope_decisions.json").read_text()) if (P/"scope_decisions.json").exists() else {}
    eligible=[]
    for repo,meta in draws.items():
        p=P/"checks"/(str(meta["repo_id"])+".json")
        if not p.exists():raise ValueError(f"Unscreened {repo}")
        row=json.loads(p.read_text())
        rule=decisions.get(str(meta["repo_id"]),{})
        if row["status"]=="eligible" and not rule.get("exclude"):
            row["q2"]=meta['q'];row["research_scope"]=rule.get("reason","Project issues within operational frame")
            eligible.append(row)
    return eligible

def freeze():
    eligible=all_eligible()
    for row in eligible:
        frame=json.loads((P/Path(row["frame_path"])).read_text())
        if not frame["complete"]:raise ValueError("Partial frame")
        sets=occupied_minutes([{"created_at":x[1]} for x in frame["rows"]])
        row["pi_window"]=inclusion(sets)
        row["minute_occupancy"]=[len(s) for s in sets]
    chosen,roster=allocate(eligible,80,DESIGN["phase3_seed"])
    save(P/"selection_roster.json",roster)
    for row in chosen:
        row["repo_weight"]=1/(row["pi_window"]*row["q2"]*row["q3"])
        row["issue_weight"]=row["repo_weight"]/row["pi_issue_given_repo"]
    save(P/"selected_projects.json",chosen)
    return chosen

def schema():
    db=sqlite3.connect(P/"outcomes.sqlite",timeout=60)
    db.execute('create table if not exists observations(repo_id integer,number integer,data text, primary key(repo_id,number))')
    db.commit()
    return db

def hydrate(pr):
    # 프로젝트마다 별도 연결, 묶음 완료 후 커밋
    db=schema(); nums=[s["number"] for s in pr["selected"]]
    done={r[0] for r in db.execute("select number from observations where repo_id=?",(pr["repo_id"],))}
    pending=[n for n in nums if n not in done]
    for off in range(0,len(pending),35):
        part=pending[off:off+35]
        rows=fetch_batch([(pr["repo"],n) for n in part])
        if [r["number"] for r in rows]!=part:raise ValueError("Mismatched identifiers")
        with db:
            db.executemany('insert or replace into observations values(?,?,?)',[(pr["repo_id"],r["number"],json.dumps(r,ensure_ascii=False)) for r in rows])
    db.close()
    return pr['repo']

def export(projects):
    db=schema(); data=[]
    for pr in projects:
        available={n:json.loads(v) for n,v in db.execute("select number,data from observations where repo_id=?",(pr["repo_id"],))}
        for s in pr["selected"]:
            row=available[s["number"]]
            row.update(repo_id=pr["repo_id"],N_eligible=pr["N_eligible"],license_spdx=pr["license_spdx"],pi_window=pr["pi_window"],
                       q2=pr["q2"],q3=pr["q3"],pi_issue_given_repo=pr["pi_issue_given_repo"],repo_weight=pr["repo_weight"],issue_weight=pr["issue_weight"])
            if row.get("created_at",s["created_at"])!=s["created_at"]:raise ValueError("Issue creation time changed")
            row["created_at"]=s["created_at"]
            for kind,raw in (("resp","any"),("maint","maint")):
                for label,t in (("24h",24),("7d",168),("30d",720)):
                    row[f"{kind}_{label}"]=(int(row[f"first_{raw}_hours"] is not None and row[f"first_{raw}_hours"]<=t)
                      if row.get("fetch_status")=="ok" and row.get(f"first_{raw}_complete") else None)
            data.append(row)
    fields=list(dict.fromkeys(k for r in data for k in r))
    with gzip.open(P/"issue_sample.csv.gz","wt",encoding="utf-8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(data)
    assert len(data)==len({(r["repo_id"],r["number"]) for r in data})==sum(min(100,r["N_eligible"]) for r in projects)
    print(len(projects),len(data),Counter(r['fetch_status'] for r in data),flush=True)

def main():
    projects=freeze()
    with cf.ThreadPoolExecutor(max_workers=4) as pool:
        for _ in pool.map(hydrate,projects):pass
    export(projects)
if __name__=="__main__":main()
