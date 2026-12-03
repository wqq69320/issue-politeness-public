"""기간에 해당하는 이슈 목록을 가져온다."""

import argparse
import concurrent.futures
import fcntl
import hashlib
import json
import os
import tempfile
from pathlib import Path

from bulk_fetch import api
from bulk_eligibility import exclusion_reason, is_english

START = "2025-01-01T00:00:00Z"
END = "2026-10-28T00:00:00Z"  # 종료일 미포함
ROOT = Path(__file__).resolve().parent / "frames" / "eligible-v1"

QUERY = """query ($owner:String!,$name:String!,$cursor:String,$since:DateTime!){
  repository(owner:$owner,name:$name){
    databaseId nameWithOwner
    issues(first:100,after:$cursor,filterBy:{since:$since},orderBy:{field:CREATED_AT,direction:DESC}){
      nodes{number createdAt body authorAssociation author{login __typename} stateReason}
      pageInfo{endCursor hasNextPage}
    }
  }
}"""


def _write(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as file:
        json.dump(record, file, separators=(",", ":"))
        temp = file.name
    os.replace(temp, path)


def _query(repo, cursor):
    owner, name = repo.split("/")
    result = api(["graphql"], {"query": QUERY, "variables": {
        "owner": owner, "name": name, "cursor": cursor, "since": START,
    }})
    repository = result["data"]["repository"]
    if repository is None:
        raise RuntimeError(f"Repository unavailable: {repo}")
    return repository


def fetch_frame(repo):
    # 공개 이슈 번호와 작성 시각, 최신순
    owner, name = repo.split("/")
    if any(not part or part in (".", "..") for part in (owner, name)):
        raise ValueError("Invalid full repository name")
    # 이름 충돌 방지용 해시
    key = hashlib.sha256(repo.lower().encode()).hexdigest()[:12]
    folder = ROOT / f"{owner}__{name}-{key}"
    folder.mkdir(parents=True, exist_ok=True)
    final = folder / "frame.json"
    with (folder / "collect.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if final.exists():
            payload = json.loads(final.read_text())
            if (payload["start"], payload["end_exclusive"]) != (START, END):
                raise RuntimeError(f"Cache window mismatch: {repo}")
            return payload["issues"]
        cursor = None
        page_no = 0
        seen = {}
        previous_date = None
        database_id = None
        while True:
            page_no += 1
            page_file = folder / f"page-{page_no:05}.json"
            if page_file.exists():
                page = json.loads(page_file.read_text())
                if page["input_cursor"] != cursor or page["start"] != START:
                    raise RuntimeError(f"Cache cursor mismatch: {repo}, page {page_no}")
            else:
                repository = _query(repo, cursor)
                conn = repository["issues"]
                compact = []
                for issue in conn["nodes"]:
                    row = {"number": issue["number"], "createdAt": issue["createdAt"]}
                    if START <= issue["createdAt"] < END:
                        english = is_english(issue["body"])
                        row.update(english=english, exclusion_reason=exclusion_reason(issue, english=english))
                    compact.append(row)
                page = {"start": START, "input_cursor": cursor, "repo_id": repository["databaseId"],
                        "nodes": compact, "page_info": conn["pageInfo"]}
                _write(page_file, page)
            if database_id is None:
                database_id = page["repo_id"]
            elif database_id != page["repo_id"]:
                raise RuntimeError(f"Repository identity changed: {repo}")
            reached_start = False
            for issue in page["nodes"]:
                date = issue["createdAt"]
                if previous_date and date > previous_date:
                    raise RuntimeError(f"Issue connection not ordered by creation date: {repo}")
                previous_date = date
                if date < START:
                    reached_start = True
                elif date < END:
                    number = issue["number"]
                    if number in seen:
                        raise RuntimeError(f"Duplicate issue in GitHub frame: {repo}#{number}")
                    seen[number] = {"number": number, "created_at": date, "english": issue["english"],
                                    "exclusion_reason": issue["exclusion_reason"]}
            info = page["page_info"]
            if reached_start or not info["hasNextPage"]:
                break
            if not page["nodes"] or not info["endCursor"] or info["endCursor"] == cursor:
                raise RuntimeError(f"Pagination made no progress: {repo}")
            cursor = info["endCursor"]
        rows = list(seen.values())
        _write(final, {"repo": repo, "repo_id": database_id, "start": START, "end_exclusive": END, "issues": rows})
        return rows


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repos", nargs="+")
    p.add_argument("--workers", type=int, default=3)
    args = p.parse_args()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        tasks = {pool.submit(fetch_frame, r): r for r in args.repos}
        for task in concurrent.futures.as_completed(tasks):
            print(tasks[task], len(task.result()), flush=True)


if __name__ == "__main__":
    main()
