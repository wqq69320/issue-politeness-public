"""Recover opening text for sampled public repository issue numbers in the public event archive."""
import concurrent.futures
import gzip
import json
import re
import subprocess
from pathlib import Path

BASE = Path(__file__).resolve().parent

def opening_rows(repo, numbers):
    if not re.fullmatch(r"[\w.-]+/[\w.-]+",repo):
        raise ValueError(repo)
    numbers=sorted(set(int(n) for n in numbers))
    wanted=",".join(map(str,numbers))
    query=f"""SELECT number, created_at, title,body FROM github_events
        WHERE event_type='IssuesEvent' AND repo_name='{repo}' AND action='opened'
        AND created_at >= '2025-01-01' AND created_at < '2026-10-28' AND number IN ({wanted})
        FORMAT JSONEachRow"""
    result=subprocess.run(["curl","--retry","3","--max-time","90","-fsSG",
        "https://play.clickhouse.com/","--data-urlencode","user=play","--data-urlencode","query="+query],
        check=True,capture_output=True,text=True)
    return [json.loads(line) for line in result.stdout.splitlines() if line]

def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    entries=json.loads(args.manifest.read_text())
    args.out.mkdir(parents=True,exist_ok=True)
    def fetch(entry):
        repo=entry["repo"]
        path=args.out/(repo.replace("/","+")+".json.gz")
        numbers=entry["numbers"]
        if path.exists():
            with gzip.open(path,"rt") as f:
                if json.load(f)["requested"]==numbers:
                    return
        records=opening_rows(repo,numbers)
        temp=path.with_suffix(".tmp")
        with gzip.open(temp,"wt",encoding="utf-8") as f:
            json.dump({"requested":numbers,"records":records},f,ensure_ascii=False)
        temp.replace(path)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(fetch,entries))
if __name__=="__main__":
    main()
