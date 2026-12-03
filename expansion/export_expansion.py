"""Export completed batches; prepare a manifest for collecting optional opening snapshots."""
import argparse
import csv
import datetime as dt
import gzip
import json
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

BASE=Path(__file__).resolve().parent
BANDS=("small","medium","large")

def read_sample():
    projects={}
    issues=[]
    for band in BANDS:
        log=BASE/f"{band}_final.json"
        if not log.exists():
            continue
        with sqlite3.connect(BASE/f"{band}.sqlite") as db:
            for p in json.loads(log.read_text()):
                if not p["accepted"]:
                    continue
                repo=p["repo"]
                rows=[json.loads(v) for v, in db.execute(
                    "select h.payload from hydration h join final_sample s using(repo,number) where h.repo=? order by number",(repo,))]
                if len(rows)!=p["accepted"]:
                    raise ValueError(f"Sample ledger mismatch for {repo}")
                projects[repo]=p
                issues.extend(rows)
    return projects,issues

def make_manifest(issues):
    numbers=defaultdict(list)
    for r in issues:
        numbers[r["repo"]].append(r["number"])
    return [{"repo":repo,"numbers":sorted(nums)} for repo,nums in sorted(numbers.items())]

def read_opening(repo):
    path=BASE/"opening"/(repo.replace("/","+")+".json.gz")
    with gzip.open(path,"rt",encoding="utf-8") as f:
        records=json.load(f)["records"]
    rows=defaultdict(set)
    for r in records:
        rows[r["number"]].add((r["created_at"],r["title"],r["body"]))
    return rows

def iso(s):
    return dt.datetime.fromisoformat(s.replace("Z","+00:00"))

def export(out):
    projects,issues=read_sample()
    if len(issues)!=10000:
        raise ValueError(f"Expected 10000 fetched issues, got {len(issues)}")
    out.mkdir(exist_ok=True,parents=True)
    template_rows=[]
    open_count=Counter()
    numeric_fields=("author_is_bot","author_known","response_complete","first_any_complete","first_maint_complete","labels_complete")
    with gzip.open(out/"issues_10000.csv.gz","wt",encoding="utf-8",newline="") as f:
        writer=None
        repo=None
        for row in issues:
            if repo!=row["repo"]:
                repo=row["repo"]
                opening=read_opening(repo)
                template_path=BASE/"templates"/(repo.replace("/","+")+".json")
                template_rows.append(json.loads(template_path.read_text()))
            info=projects[repo]
            row.update(activity_band=info["band"],license_spdx=info["license"],repo_id=info["repo_id"])
            for col in numeric_fields:
                row[col]=int(row[col])
            for col,hours in (("resp_24h",24),("resp_7d",168),("resp_30d",720)):
                row[col]=int(row["first_any_hours"] is not None and row["first_any_hours"]<=hours)
            row.update(opening_text_recovered=0,opening_title=None,opening_body=None)
            candidates=opening.get(row["number"],set())
            if len(candidates)==1:
                stamp,title,body=next(iter(candidates))
                offset=abs((iso(row["created_at"])-iso(stamp+"+00:00")).total_seconds())
                if offset<=300 and title and body:
                    row.update(opening_text_recovered=1,opening_title=title,opening_body=body)
                    open_count[repo]+=1
            if writer is None:
                writer=csv.DictWriter(f,fieldnames=list(row))
                writer.writeheader()
            writer.writerow(row)
    with (out/"projects.csv").open("w",encoding="utf-8",newline="") as f:
        writer=csv.writer(f)
        writer.writerow(("repo","repo_id","activity_band","license_spdx","github_issues_in_window","eligible_before_draw","quarterly_eligible_counts","sampled","retained","opening_snapshots"))
        for r,p in projects.items():
            writer.writerow((r,p["repo_id"],p["band"],p["license"],p["frame"],p["eligible"],json.dumps(p["quarters"],sort_keys=True),p["drawn"],p["accepted"],open_count[r]))
    (out/"templates.json").write_text(json.dumps(template_rows,ensure_ascii=False,indent=1))
    print(f"{len(issues)} issues, {len(projects)} projects, {sum(open_count.values())} archived opening bodies")

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest",type=Path)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    if args.manifest:
        args.manifest.write_text(json.dumps(make_manifest(read_sample()[1]),indent=1))
    if args.out:
        export(args.out)
