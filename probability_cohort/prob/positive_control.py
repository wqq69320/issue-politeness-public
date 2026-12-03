"""이미 수집한 이슈 일부가 전역 검색에서도 발견되는지 확인한다."""
import argparse
import collections
import csv
import datetime as dt
import gzip
import hashlib
import json
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from bulk_fetch import api

SEED = "pos-control-quarter-band-v1:20261202"
SEARCH = """issueCount pageInfo{hasNextPage endCursor} nodes{... on Issue{id number createdAt repository{nameWithOwner}}}"""
DIRECT = """... on Issue{id number createdAt repository{nameWithOwner isPrivate isArchived isFork}}"""


def save(path,value):
    p=path.with_suffix(".tmp")
    p.write_text(json.dumps(value,indent=1,ensure_ascii=False)+"\n")
    p.replace(path)


def select(path):
    groups=collections.defaultdict(list)
    csv.field_size_limit(2**31-1)
    with gzip.open(path,"rt",newline="") as f:
        for row in csv.DictReader(f):
            date=row["created_at"]
            quarter=f"{date[:4]}Q{(int(date[5:7])-1)//3+1}"
            c={k:row[k] for k in ("repo","created_at","issue_id","activity_band")}
            c.update(number=int(row["number"]),quarter=quarter)
            groups[(quarter,c["activity_band"])].append(c)
    result=[]
    for key,group in sorted(groups.items()):
        def rank(row):
            key=f"{SEED}|{row['repo']}|{row['number']}"
            return hashlib.sha256(key.encode()).digest()
        # 셀별 고정 순서 섞기, 저장소가 겹치지 않도록 분산
        names=set()
        picked=[]
        ranked=sorted(group,key=rank)
        for row in ranked:
            if row["repo"] not in names and len(picked)<4:
                names.add(row["repo"])
                picked.append(row)
        for row in ranked:
            if len(picked)==4:
                break
            if row not in picked:
                picked.append(row)
        if len(picked)!=4:
            raise ValueError("Insufficient issues in quarter-activity cell")
        result+=picked
    if len(result)!=96:
        raise ValueError("Expected 24 strata, each with four issues")
    return result


def expression(row, repo=None):
    stamp=row["created_at"]
    q=f"is:public is:issue created:{stamp}..{stamp}"
    return q if repo is None else q+f" repo:{repo}"


def query_connection(alias,q,after=None):
    arg=f",after:{json.dumps(after)}" if after else ""
    return f"{alias}:search(query:{json.dumps(q)},type:ISSUE,first:100{arg}){{{SEARCH}}}"


def complete(first,q,stamp):
    items,seen=[],set()
    page=first
    inconsistent=False
    while True:
        for v in page["nodes"]:
            if not v or v.get("createdAt")!=stamp or v["id"] in seen:
                inconsistent=True
                continue
            seen.add(v["id"])
            items.append(v)
        more=page["pageInfo"]
        if not more["hasNextPage"]:
            break
        if len(items)>=1000 or not more["endCursor"]:
            return items,"search_truncated"
        page=api(["graphql"],{"query":"{"+query_connection("continuation",q,more["endCursor"])+"}"})["data"]["continuation"]
    if inconsistent:
        return items,"inconsistent_search_items"
    if len(items)!=first["issueCount"]:
        return items,"count_mismatch"
    return items,None


def batch(controls):
    fields=[]
    for i,row in enumerate(controls):
        fields.append(query_connection(f"s{i}",expression(row)))
        fields.append(f"d{i}:node(id:{json.dumps(row['issue_id'])}){{{DIRECT}}}")
    data=api(["graphql"],{"query":"{"+" ".join(fields)+"}"})["data"]
    results=[]
    for i,row in enumerate(controls):
        direct=data[f"d{i}"]
        repo=(direct or {}).get("repository") or {}
        visible=bool(direct and not repo.get("isPrivate") and direct["id"]==row["issue_id"] and direct["createdAt"]==row["created_at"])
        batch=data[f"s{i}"]
        items,error=complete(batch,expression(row),row["created_at"])
        matched=True if any(x["id"]==row["issue_id"] for x in items) else (None if error else False)
        record=dict(**row,direct_public_match=visible,current_repo=repo.get("nameWithOwner"),archived=repo.get("isArchived"),
                    fork=repo.get("isFork"),found_global=matched,search_issue_count=batch["issueCount"],query_problem=error)
        if visible and matched is not True:
            q=expression(row,repo["nameWithOwner"])
            data2=api(["graphql"],{"query":"{"+query_connection("scoped",q)+"}"})["data"]
            scoped,problem=complete(data2["scoped"],q,row["created_at"])
            record["found_repo_scoped"]=True if any(x["id"]==row["issue_id"] for x in scoped) else (None if problem else False)
            record["scoped_problem"]=problem
        results.append(record)
    return results


def summarize(rows):
    metrics={}
    for name,group in [("all",rows)]+[(f"{a}/{b}",[r for r in rows if r["quarter"]==a and r["activity_band"]==b])
                                      for a,b in sorted({(r["quarter"],r["activity_band"]) for r in rows})]:
        visible=[r for r in group if r["direct_public_match"]]
        metrics[name]=dict(drawn=len(group),direct_visible=len(visible),
                           found_global=sum(r["found_global"] is True for r in visible),
                           confirmed_miss=sum(r["found_global"] is False for r in visible),
                           indeterminate=sum(r["found_global"] is None for r in visible))
    return metrics


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",type=Path,default=HERE.parent.parent/"expansion"/"result"/"issues_10000.csv.gz")
    p.add_argument("--out",type=Path,default=HERE/"positive_controls.json")
    p.add_argument("--retry-indeterminate",action="store_true",help="Recheck malformed search pages and retain preceding diagnostic")
    opt=p.parse_args()
    selection=opt.out.with_name("positive_control_sample.json")
    rows=select(opt.source)
    frame_hash=hashlib.sha256(opt.source.read_bytes()).hexdigest()
    freeze=dict(seed=SEED,source_sha256=frame_hash,issues=rows)
    if selection.exists() and json.loads(selection.read_text())!=freeze:
        raise ValueError("Previously frozen controls differ")
    save(selection,freeze)
    prior=json.loads(opt.out.read_text())["rows"] if opt.out.exists() else []
    retry={(r["repo"],r["number"]):r for r in prior if opt.retry_indeterminate and r["found_global"] is None}
    prior=[r for r in prior if (r["repo"],r["number"]) not in retry]
    hits={(r["repo"],r["number"]):r for r in prior}
    pending=[r for r in rows if (r["repo"],r["number"]) not in hits]
    for i in range(0,len(pending),2):
        update=batch(pending[i:i+2])
        for r in update:
            old=retry.get((r["repo"],r["number"]))
            if old:
                r["initial_query_problem"]=old["query_problem"]
        prior.extend(update)
        out=dict(seed=SEED,source_sha256=frame_hash,last_update_utc=dt.datetime.now(dt.timezone.utc).isoformat(),
                 query="Global GraphQL search for public issues at exact UTC creation second; compare stable issue ID with direct GraphQL node.",
                 sample="Four per quarter and activity band, distinct projects within each cell if feasible; external convenience controls.",
                 planned=len(rows),completed=len(prior),metrics=summarize(prior),rows=prior)
        save(opt.out,out)
        if len(prior)%16==0:
            print(out["metrics"]["all"],flush=True)
        if i+2<len(pending):
            time.sleep(5)


if __name__=="__main__":
    main()
