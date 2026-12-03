"""GitHub에서 이슈와 첫 답변을 수집한다. 실행할 때 시작일, 종료일, 저장소 이름을 넘긴다."""
import csv
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

API = "https://api.github.com"
MAINTAINER = {"OWNER", "MEMBER", "COLLABORATOR"}
OUT_DIR = "data"


def get_token():
    tok = os.environ.get("GITHUB_TOKEN")
    if tok:
        return tok
    try:
        return subprocess.run(["gh", "auth", "token"], capture_output=True,
                              text=True, check=True).stdout.strip()
    except Exception:
        return None


TOKEN = get_token()


def fetch(url, raw=False):
    # GET 결과와 다음 페이지 URL 반환, 일시 오류·호출 제한 시 재시도
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "issue-research"}
    if raw:
        headers["Accept"] = "application/vnd.github.raw"
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    tries = 0
    while True:
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                body = r.read()
                data = body.decode("utf-8", "replace") if raw else json.loads(body)
                link = r.headers.get("Link", "")
                remaining = int(r.headers.get("X-RateLimit-Remaining", "1"))
                reset = int(r.headers.get("X-RateLimit-Reset", "0"))
        except urllib.error.HTTPError as e:
            if e.code in (403, 429):
                reset = int(e.headers.get("X-RateLimit-Reset", time.time() + 60))
                wait = max(reset - time.time(), 5) + 2
                print(f"  호출 한도 도달, {wait:.0f}초 대기", flush=True)
                time.sleep(wait)
                continue
            if e.code == 404:
                return None, None
            if e.code >= 500 and tries < 5:
                tries += 1
                time.sleep(5 * tries)
                continue
            raise
        except (urllib.error.URLError, TimeoutError):
            if tries < 5:
                tries += 1
                time.sleep(5 * tries)
                continue
            raise
        if remaining == 0:
            time.sleep(max(reset - time.time(), 0) + 2)
        nxt = None
        for part in link.split(","):
            if 'rel="next"' in part:
                nxt = part[part.find("<") + 1:part.find(">")]
        return data, nxt


def parse_time(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def template_headings(repo):
    # 이슈 양식에서 본문에 표시되는 필드 제목 추출
    listing, _ = fetch(f"{API}/repos/{repo}/contents/.github/ISSUE_TEMPLATE")
    out = {}
    if not isinstance(listing, list):
        return out
    for f in listing:
        name = f.get("name", "")
        if name.lower() == "config.yml" or not re.search(r"\.(ya?ml|md)$", name, re.I):
            continue
        text, _ = fetch(f["url"], raw=True)
        if not text:
            continue
        if name.lower().endswith((".yml", ".yaml")):
            # 이슈 폼은 attributes.label 사용 (markdown 필드 제외)
            heads = []
            blocks = re.split(r"^\s*-\s*type:\s*", text, flags=re.M)[1:]
            for b in blocks:
                if b.strip().startswith("markdown"):
                    continue
                m = re.search(r"^\s*label:\s*[\"']?(.+?)[\"']?\s*$", b, flags=re.M)
                if m:
                    heads.append(m.group(1).strip())
        else:
            body = re.sub(r"^---.*?---", "", text, flags=re.S)
            heads = [h.strip() for h in re.findall(r"^#{1,4}\s+(.+?)\s*$", body, flags=re.M)]
        if heads:
            out[name] = heads
    return out


def collect_issues(repo, start, end):
    url = f"{API}/repos/{repo}/issues?" + urllib.parse.urlencode(
        {"state": "all", "sort": "created", "direction": "desc", "per_page": 100})
    issues, page = [], 0
    while url:
        data, url = fetch(url)
        page += 1
        stop = False
        for it in data or []:
            created = parse_time(it["created_at"])
            if created < start:
                stop = True
                break
            if created > end or "pull_request" in it:
                continue
            issues.append(it)
        if page % 5 == 0 or stop or not url:
            print(f"  이슈 페이지 {page}: 누적 {len(issues)}건", flush=True)
        if stop:
            break
    return issues


def collect_comments(repo, start):
    # 댓글 300페이지 제한에 닿으면 마지막 수정 시각부터 재조회
    # id 기준으로 중복 제거
    cursor = start.strftime("%Y-%m-%dT%H:%M:%SZ")
    seen, comments, page, rounds = set(), [], 0, 0
    while True:
        rounds += 1
        url = f"{API}/repos/{repo}/issues/comments?" + urllib.parse.urlencode(
            {"since": cursor, "sort": "updated", "direction": "asc", "per_page": 100})
        pages_this_round, last_updated, last_len = 0, None, 0
        while url:
            data, url = fetch(url)
            page += 1
            pages_this_round += 1
            data = data or []
            last_len = len(data)
            for c in data:
                if c["id"] not in seen:
                    seen.add(c["id"])
                    comments.append(c)
                last_updated = c["updated_at"]
            if page % 20 == 0:
                print(f"  댓글 페이지 {page}: 누적 {len(comments)}건", flush=True)
        # 마지막 페이지가 가득 차면 이어서 조회
        hit_cap = last_len == 100 and pages_this_round >= 2
        if not hit_cap or last_updated is None or last_updated == cursor:
            break
        print(f"  (페이지 상한 도달 → {last_updated}부터 이어서 받기)", flush=True)
        cursor = last_updated
    print(f"  댓글 완료: {len(comments)}건 ({rounds}회 나눠 받음)", flush=True)
    return comments


def is_bot(user):
    return (user or {}).get("type") == "Bot" or (user or {}).get("login", "").endswith("[bot]")


def first_responses(issue, comments):
    # 작성자·봇을 제외한 첫 응답까지의 시간 (전체, 메인테이너)
    created = parse_time(issue["created_at"])
    author = issue["user"]["login"]
    first_any = first_maint = None
    for c in sorted(comments, key=lambda c: c["created_at"]):
        user = c.get("user") or {}
        if is_bot(user) or user.get("login") == author:
            continue
        hours = (parse_time(c["created_at"]) - created).total_seconds() / 3600
        if first_any is None:
            first_any = hours
        if first_maint is None and c.get("author_association") in MAINTAINER:
            first_maint = hours
        if first_any is not None and first_maint is not None:
            break
    return first_any, first_maint


def build_rows(repo, issues, comments, collected_at):
    by_issue = {}
    for c in comments:
        num = int(c["issue_url"].rsplit("/", 1)[1])
        by_issue.setdefault(num, []).append(c)
    rows = []
    for it in issues:
        cs = by_issue.get(it["number"], [])
        first_any, first_maint = first_responses(it, cs)
        created = parse_time(it["created_at"])
        rows.append({
            "repo": repo,
            "number": it["number"],
            "created_at": it["created_at"],
            "closed_at": it["closed_at"] or "",
            "state": it["state"],
            "state_reason": it.get("state_reason") or "",
            "author_association": it["author_association"],
            "author_is_bot": is_bot(it["user"]),
            "labels": "|".join(l["name"] for l in it["labels"]),
            "issue_type": ((it.get("type") or {}).get("name") or ""),
            "n_comments": it["comments"],
            "n_comments_found": len(cs),
            "n_bot_comments": sum(1 for c in cs if is_bot(c.get("user"))),
            "n_reactions": (it.get("reactions") or {}).get("total_count", 0),
            "first_any_hours": "" if first_any is None else round(first_any, 3),
            "first_maint_hours": "" if first_maint is None else round(first_maint, 3),
            "observed_hours": round((collected_at - created).total_seconds() / 3600, 1),
            "collected_at": collected_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "title": it["title"],
            "body": it["body"] or "",
        })
    return rows


def clean(v):
    # CSV에 섞인 NUL 제거
    return v.replace("\x00", "") if isinstance(v, str) else v


def write_csv(path, rows):
    rows = [{k: clean(v) for k, v in r.items()} for r in rows]
    # 기존 CSV에 없는 열도 포함
    fields = list(rows[0].keys())
    for r in rows:
        for k in r:
            if k not in fields:
                fields.append(k)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, restval="")
        w.writeheader()
        w.writerows(rows)


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        sys.exit(1)
    start = datetime.fromisoformat(sys.argv[1]).replace(tzinfo=timezone.utc)
    end = datetime.fromisoformat(sys.argv[2]).replace(hour=23, minute=59, second=59, tzinfo=timezone.utc)
    repos = sys.argv[3:]
    if not TOKEN:
        print("경고: 토큰이 없어 시간당 60회로 제한됩니다. 'gh auth login' 후 다시 실행하세요.")
        sys.exit(1)
    os.makedirs(OUT_DIR, exist_ok=True)

    for repo in repos:
        slug = repo.replace("/", "_")
        out = os.path.join(OUT_DIR, f"issues_{slug}.csv")
        if os.path.exists(out):
            print(f"[{repo}] 이미 있음 → 건너뜀 ({out})")
            continue
        t0 = time.time()
        print(f"\n[{repo}] 템플릿 확인", flush=True)
        tmpl = template_headings(repo)
        with open(os.path.join(OUT_DIR, f"templates_{slug}.json"), "w", encoding="utf-8") as f:
            json.dump(tmpl, f, ensure_ascii=False, indent=2)
        print(f"  템플릿 {len(tmpl)}개: {', '.join(tmpl) or '없음'}")
        print(f"[{repo}] 이슈 수집", flush=True)
        issues = collect_issues(repo, start, end)
        print(f"[{repo}] 댓글 수집", flush=True)
        comments = collect_comments(repo, start)
        collected_at = datetime.now(timezone.utc)
        rows = build_rows(repo, issues, comments, collected_at)
        if rows:
            short = sum(1 for r in rows if r["n_comments_found"] < r["n_comments"])
            print(f"  검증: 댓글이 덜 받아진 이슈 {short}건 / {len(rows)}건 "
                  f"({short / len(rows):.1%}) — 수집 중 새로 달린 댓글 때문에 몇 건은 정상", flush=True)
            write_csv(out, rows)
        print(f"[{repo}] 완료: 이슈 {len(rows)}건, {(time.time() - t0) / 60:.1f}분 → {out}", flush=True)

    all_rows = []
    for repo in repos:
        p = os.path.join(OUT_DIR, f"issues_{repo.replace('/', '_')}.csv")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                all_rows.extend(csv.DictReader(line.replace("\x00", "") for line in f))
    if all_rows:
        write_csv(os.path.join(OUT_DIR, "all_issues.csv"), all_rows)
        print(f"\n전체 {len(all_rows)}건 → {OUT_DIR}/all_issues.csv")


if __name__ == "__main__":
    csv.field_size_limit(10**9)
    main()
