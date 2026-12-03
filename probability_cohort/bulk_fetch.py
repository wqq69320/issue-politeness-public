"""여러 이슈의 본문과 개설 후 30일 내 첫 응답을 조회한다."""
import argparse
import collections
import datetime as dt
import json
import sqlite3
import subprocess
import time

MAINT = {"OWNER", "MEMBER", "COLLABORATOR"}
HORIZON = 30 * 24
ACTOR = "author { __typename login } authorAssociation"
ISSUE_FIELDS = f"""number id title body createdAt closedAt state stateReason lastEditedAt
    repository {{nameWithOwner isPrivate}} {ACTOR} issueType {{name}} labels(first:100) {{ nodes {{name}} totalCount }}
    reactions {{totalCount}}"""
API_CALLS = collections.Counter()


def now():
    return dt.datetime.now(dt.timezone.utc)


def date(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def bot(actor):
    return actor.get("__typename", actor.get("type")) == "Bot" or actor.get("login", "").lower().endswith("[bot]")


class QueryTooLarge(RuntimeError):
    # 실패한 고비용 쿼리는 나눠서 재시도
    pass


def api(args, payload=None, splittable=False):
    passed = json.dumps(payload) if payload is not None else None
    cmd = ["gh", "api", "--hostname", "github.com", *args]
    if passed is not None:
        cmd.extend(["--input", "-"])
    for attempt in range(5):
        API_CALLS["graphql" if args[0] == "graphql" else "rest"] += 1
        try:
            p = subprocess.run(cmd, input=passed, text=True, capture_output=True, timeout=130)
        except subprocess.TimeoutExpired as exc:
            if splittable:
                raise QueryTooLarge("GitHub batch timed out") from exc
            if attempt == 4:
                raise
            time.sleep(2 ** attempt)
            continue
        try:
            data = json.loads(p.stdout)
        except ValueError:
            data = None
        if p.returncode == 0:
            return data
        errors = data.get("errors") if isinstance(data, dict) else None
        if errors and isinstance(data.get("data"), dict) and all(e.get("type") == "NOT_FOUND" for e in errors):
            return data
        msg = (p.stderr.strip() or str(data))[:500]
        lower = msg.lower()
        if args[0] != "rate_limit" and "rate limit" in lower and "secondary" not in lower and attempt < 4:
            status = api(["rate_limit"])
            resource = "graphql" if args[0] == "graphql" else "core"
            quota = status["resources"][resource]
            if quota["remaining"] == 0:
                time.sleep(max(5, quota["reset"] - time.time() + 3))
                continue
        reduce_batch = ("timeout", "timed out", "something went wrong", "504", "502",
                        "node limit", "resource limit", "exceeds the maximum", "query complexity")
        if splittable and any(x in lower for x in reduce_batch):
            raise QueryTooLarge(msg)
        retry_errors = ("timeout", "timed out", "502", "503", "504", "something went wrong",
                        "connection reset", "error connecting", "temporary failure", "tls handshake timeout", "unexpected eof", "secondary rate limit", "429")
        if any(x in lower for x in retry_errors) and attempt < 4:
            delay = 60 if "rate limit" in lower or "429" in lower else 2
            time.sleep(delay * (2 ** attempt))
            continue
        raise RuntimeError(msg)
    raise RuntimeError("GitHub API retries exhausted")


def connection(n, cursor=None):
    after = ",after:" + json.dumps(cursor) if cursor else ""
    return f"comments(first:{n}{after}) {{totalCount pageInfo {{hasNextPage endCursor}} nodes {{createdAt {ACTOR}}}}}"


def query_page(jobs, with_issue):
    groups = collections.defaultdict(list)
    for idx, job in enumerate(jobs):
        repo, num = job["repo"], int(job["number"])
        fields = ISSUE_FIELDS if with_issue else ""
        comm = connection(8 if with_issue else 100, job.get("cursor"))
        groups[repo].append(f'i{idx}:issue(number:{num}){{{fields} {comm}}}')
    fragments = []
    for k,(repo,fields) in enumerate(groups.items()):
        owner, name = repo.split("/")
        fragments.append(f'r{k}:repository(owner:{json.dumps(owner)},name:{json.dumps(name)}){{' + " ".join(fields) + "}")
    data = api(["graphql"], {"query": "query {" + " ".join(fragments) + "}"}, splittable=len(jobs)>1)["data"]
    mapped = {}
    for bucket in (data or {}).values():
        mapped.update(bucket or {})
    return [mapped.get(f"i{i}") for i in range(len(jobs))]


def query_jobs(jobs, with_issue):
    try:
        return query_page(jobs, with_issue)
    except QueryTooLarge:
        cut = len(jobs) // 2
        return query_jobs(jobs[:cut], with_issue) + query_jobs(jobs[cut:], with_issue)


def basis(repo, it, when):
    a = it["author"] or {}
    labels = it["labels"]
    return dict(repo=repo, number=it["number"], issue_id=it["id"], title=it["title"], body=it["body"] or "",
                created_at=it["createdAt"], closed_at=it["closedAt"], last_edited_at=it["lastEditedAt"],
                state=it["state"].lower(), state_reason=(it["stateReason"] or "").lower(),
                author_association=it["authorAssociation"], author_known=bool(a.get("login")),
                author_is_bot=bot(a) if a.get("login") else None, issue_type=(it["issueType"] or {}).get("name", ""),
                labels="|".join(x["name"] for x in labels["nodes"]), labels_complete=len(labels["nodes"])==labels["totalCount"],
                n_comments=it["comments"]["totalCount"], n_reactions=it["reactions"]["totalCount"],
                collected_at=when.isoformat(), observed_hours=(when-date(it["createdAt"])).total_seconds()/3600,
                first_any_hours=None, first_maint_hours=None, first_any_complete=True, first_maint_complete=True,
                response_window_hours=HORIZON, n_comments_examined=0, fetch_status="ok")


def consume(job, conn):
    row = job["row"]
    for c in conn["nodes"]:
        stamp = date(c["createdAt"])
        if job.get("last") is not None and stamp < job["last"]:
            raise RuntimeError("Nonchronological issue comment connection")
        job["last"] = stamp
        hours = (stamp - job["opened"]).total_seconds()/3600
        if hours < 0:
            raise RuntimeError("Comment predates issue opening")
        if hours > HORIZON:
            return False
        row["n_comments_examined"] += 1
        a = c["author"] or {}
        is_maint = c["authorAssociation"] in MAINT
        if not a.get("login") or not job["opener"] or a.get("login")=="ghost" or job["opener"]=="ghost":
            if row["first_any_hours"] is None:
                row["first_any_complete"] = False
            if is_maint and row["first_maint_hours"] is None:
                row["first_maint_complete"] = False
            continue
        if a["login"].lower() == job["opener"].lower() or bot(a):
            continue
        if row["first_any_hours"] is None:
            row["first_any_hours"] = hours
        if is_maint and row["first_maint_hours"] is None:
            row["first_maint_hours"] = hours
        if row["first_maint_hours"] is not None:
            return False
    if conn["pageInfo"]["hasNextPage"]:
        cursor = conn["pageInfo"]["endCursor"]
        if not cursor or cursor == job.get("cursor"):
            raise RuntimeError("GitHub returned a stuck comment cursor")
        job["cursor"] = cursor
        return True
    return False


def finish(job):
    row = job["row"]
    for kind in ("any","maint"):
        if not row[f"first_{kind}_complete"]:
            row[f"first_{kind}_hours"] = None
    row["response_complete"] = row["first_any_complete"] and row["first_maint_complete"]


def fetch_batch(pairs):
    # 입력 순서 유지, 누락·이동 이슈는 unavailable
    if not pairs:
        return []
    jobs = [dict(repo=r,number=int(n)) for r,n in pairs]
    nodes = query_jobs(jobs, True)
    when = now()
    pending = []
    for j,it in zip(jobs,nodes):
        if it is None:
            j["row"] = dict(repo=j["repo"], number=j["number"], fetch_status="unavailable", response_complete=False)
            continue
        source = it["repository"]
        if source["isPrivate"] or source["nameWithOwner"].lower() != j["repo"].lower() or it["number"] != j["number"]:
            j["row"] = dict(repo=j["repo"], number=j["number"], fetch_status="repository_changed", response_complete=False)
            continue
        j["row"] = basis(j["repo"], it, when)
        j["opener"] = (it["author"] or {}).get("login")
        j["opened"] = date(it["createdAt"])
        if consume(j,it["comments"]):
            pending.append(j)
        else:
            finish(j)
    while pending:
        nodes = query_jobs(pending,False)
        again = []
        for j,it in zip(pending,nodes):
            if it is None:
                j["row"]["fetch_status"] = "unavailable"
                j["row"]["response_complete"] = False
            elif consume(j,it["comments"]):
                again.append(j)
            else:
                finish(j)
        pending = again
    return [j["row"] for j in jobs]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selected", required=True)
    ap.add_argument("--db", required=True)
    ap.add_argument("--batch-size", type=int, default=40)
    opt = ap.parse_args()
    with open(opt.selected) as src:
        candidates = [(r["repo"], int(r["number"])) for r in json.load(src)]
    con = sqlite3.connect(opt.db)
    con.execute("CREATE TABLE IF NOT EXISTS issues(repo TEXT,number INTEGER,payload TEXT,PRIMARY KEY(repo,number))")
    done = set(con.execute("SELECT repo,number FROM issues"))
    todo = list(dict.fromkeys(k for k in candidates if k not in done))
    for i in range(0,len(todo),opt.batch_size):
        rows = fetch_batch(todo[i:i+opt.batch_size])
        with con:
            con.executemany("INSERT OR REPLACE INTO issues VALUES(?,?,?)",[(r["repo"],r["number"],json.dumps(r)) for r in rows])
        print(f"{i+len(rows)}/{len(todo)} records, API calls {dict(API_CALLS)}",flush=True)


if __name__ == "__main__":
    main()
