"""Draw a reproducible, outcome-blind sample from official GitHub issue inventories."""
import argparse
import concurrent.futures as cf
import csv
import hashlib
import json
import re
import sqlite3
import time
from collections import Counter, defaultdict
from pathlib import Path

from bulk_eligibility import eligible, osi_license
from bulk_fetch import fetch_batch
from live_frame import fetch_frame
from quality_filter import screen_reason

BASE = Path(__file__).resolve().parent
SEED = "issue-politeness-10000-v1"
BANDS = {"small":3334, "medium":3333, "large":3333}
CAP = 200

def rank(repo, number):
    return hashlib.sha256(f"{SEED}:{repo}:{number}".encode()).digest()

def candidates():
    meta=json.loads((BASE/"metadata.json").read_text())
    with (BASE/"candidates.tsv").open() as f:
        by_name={x["repo_name"]:x["band"] for x in csv.DictReader(f, delimiter="\t")}
    reviews=json.loads((BASE/"scope_review.json").read_text())
    seen=set()
    rows=defaultdict(list)
    for r in json.loads((BASE/"candidates.json").read_text()):
        m=meta.get(r)
        if not m or m["isPrivate"] or m["isFork"] or not m["hasIssuesEnabled"]:
            continue
        lic=(m["licenseInfo"] or {}).get("spdxId")
        if not osi_license(lic) or m["databaseId"] in seen:
            continue
        review=reviews.get(m["nameWithOwner"],reviews.get(r))
        if review is None or review["exclude"]:
            continue
        seen.add(m["databaseId"])
        rows[by_name[r]].append((m["nameWithOwner"],lic,m["databaseId"]))
    return rows

def quarter(date):
    return f"{date[:4]}Q{(int(date[5:7])-1)//3+1}"

def plan(repo, limit):
    frame=fetch_frame(repo)
    counts=Counter(quarter(r["created_at"]) for r in frame if not r["exclusion_reason"] and r["created_at"]<"2026-10")
    groups=defaultdict(list)
    for r in frame:
        if not r["exclusion_reason"]:
            groups[r["created_at"][:7]].append(r["number"])
    valid=sum(map(len,groups.values()))
    diag=dict(frame=len(frame),eligible=valid,quarters=dict(sorted(counts.items())),eligible_by_month={k:len(v) for k,v in sorted(groups.items())})
    if sum(v>=3 for v in counts.values())<6 or not valid:
        return [],diag
    # 월별 비례 배분, 소수점 잔여는 최대 나머지법
    n=min(limit,valid)
    allocations={m:n*len(g)//valid for m,g in groups.items()}
    order=sorted(groups,key=lambda m:(-(n*len(groups[m])%valid),m))
    for m in order[:n-sum(allocations.values())]:
        allocations[m]+=1
    selected=[]
    for m,g in sorted(groups.items()):
        selected.extend(sorted(g,key=lambda k:rank(repo,k))[:allocations[m]])
    return selected,diag

def write_atomic(path,obj):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=1))
    tmp.replace(path)

def hydrate(db,repo,nums):
    existing={n:json.loads(v) for n,v in db.execute("select number,payload from hydration where repo=?",(repo,))}
    pending=[n for n in nums if n not in existing]
    for off in range(0,len(pending),40):
        part=pending[off:off+40]
        rows=fetch_batch([(repo,n) for n in part])
        with db:
            for r in rows:
                db.execute("insert or replace into hydration values(?,?,?)",(repo,r["number"],json.dumps(r,ensure_ascii=False)))
                existing[r["number"]]=r
    return existing

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--band",choices=BANDS,required=True)
    p.add_argument("--prefetch-ranks", type=int, nargs="+", help="Prepare numbered repositories ahead of ordered sample acceptance (zero-based).")
    args=p.parse_args()
    band=args.band
    db=sqlite3.connect(BASE/f"{band}.sqlite")
    db.execute("create table if not exists hydration(repo text,number integer,payload text not null,primary key(repo,number))")
    db.execute("create table if not exists final_sample(repo text,number integer,primary key(repo,number))")
    markers=json.loads((BASE/"scope_row_markers.json").read_text())
    projects=candidates()[band]
    if args.prefetch_ranks:
        for i in args.prefetch_ranks:
            repo=projects[i][0]
            nums,_=plan(repo,CAP)
            hydrate(db,repo,nums)
            print(f"Prepared {repo} ({len(nums)} issues)",flush=True)
        return
    log=[]
    total=0
    start=time.monotonic()
    with cf.ThreadPoolExecutor(max_workers=2) as pool:
        futures={}
        for i,(repo,license_id,repo_id) in enumerate(projects):
            if total>=BANDS[band]:
                break
            for j in range(i,min(i+2,len(projects))):
                if j not in futures:
                    futures[j]=pool.submit(fetch_frame,projects[j][0])
            futures.pop(i).result()
            desired=min(CAP,BANDS[band]-total)
            nums,diag=plan(repo,desired)
            record=dict(repo=repo,repo_id=repo_id,band=band,license=license_id,**diag)
            existing=hydrate(db,repo,nums)
            accepted=[n for n in nums if existing[n]["fetch_status"]=="ok" and existing[n]["response_complete"] and eligible(existing[n]) and not screen_reason(existing[n])]
            pattern=markers.get(repo,{}).get("title_regex")
            if pattern:
                accepted=[n for n in accepted if not re.search(pattern,existing[n]["title"])]
            with db:
                db.execute("delete from final_sample where repo=?",(repo,))
                db.executemany("insert or ignore into final_sample values(?,?)",[(repo,n) for n in accepted])
            total+=len(accepted)
            record.update(drawn=len(nums),accepted=len(accepted))
            log.append(record)
            write_atomic(BASE/f"{band}_final.json",log)
            print(f"{band} {repo} {len(accepted)}/{len(nums)} total={total}/{BANDS[band]} elapsed={time.monotonic()-start:.1f}s",flush=True)
        for fut in futures.values():
            fut.cancel()
    if total!=BANDS[band]:
        raise RuntimeError(f"Insufficient eligible candidates: {total}")
if __name__=="__main__":
    main()
