"""Read-only verification of the finalized issue CSV (gzip or plain UTF-8).

Print a JSON report and exit nonzero on any failed hard check. English screening
is rerun from body text. Missing author_known cannot independently verify identity.
"""
import argparse
import csv
import datetime as dt
import gzip
import hashlib
import json
import math
import statistics
import sys
from collections import Counter
from pathlib import Path

from quality_filter import screen_reason
from bulk_eligibility import exclusion_reason, osi_license

QUOTAS = {"small":3334, "medium":3333, "large":3333}
ORIGINAL = {"denoland/deno","golang/go","ollama/ollama","open-webui/open-webui"}
REQUIRED = set("""repo number issue_id created_at observed_hours author_association author_is_bot
body first_any_hours first_maint_hours resp_24h resp_7d resp_30d license_spdx activity_band""".split())
START = dt.datetime(2025,1,1,tzinfo=dt.timezone.utc)
END = dt.datetime(2026,10,28,tzinfo=dt.timezone.utc)


def timestamp(s):
    value = dt.datetime.fromisoformat(s.strip().replace("Z","+00:00"))
    if value.tzinfo is None:
        raise ValueError("Timestamp lacks timezone")
    return value


def boolean(s):
    lookup = {"true":True,"false":False,"1":True,"0":False}
    return lookup[s.strip().lower()]


def hours(raw):
    if raw == "":
        return None
    f = float(raw)
    if not math.isfinite(f) or f < 0:
        raise ValueError("Invalid duration")
    return f


def audit(path):
    failures = Counter()
    cases = []
    def bad(check, issue=""):
        failures[check]+=1
        if len(cases)<15:
            cases.append([check, issue])

    with path.open("rb") as f:
        sha = hashlib.file_digest(f,"sha256").hexdigest()
    bands, projects, associations = Counter(), Counter(), Counter()
    months, created_days, project_attributes = Counter(), [], {}
    positive = Counter()
    duplicates, node_ids = set(), set()
    optional_checks = {}
    n = 0
    with (gzip.open if path.suffix == ".gz" else open)(path,"rt",encoding="utf-8-sig",newline="") as f:
        rows = csv.DictReader(f)
        columns = rows.fieldnames or []
        if not REQUIRED <= set(columns) or len(columns) != len(set(columns)):
            return {"ok":False,"columns":columns,"missing":sorted(REQUIRED-set(columns)),"error":"schema"}
        for field in ("author_known","state_reason","response_complete","collected_at"):
            optional_checks[field] = field in columns
        for row in rows:
            n += 1
            repo = row["repo"].strip().lower()
            number = row["number"]
            issue = f"{repo}#{number}"
            if None in row or any(v is None for v in row.values()):
                bad("malformed_row",issue)
                continue
            if len(repo.split("/"))!=2 or not all(repo.split("/")) or not number.isdigit() or int(number)<=0:
                bad("invalid_repo_or_number",issue)
            key = (repo,int(number)) if number.isdigit() else (repo,number)
            if key in duplicates:
                bad("duplicate_repo_number",issue)
            duplicates.add(key)
            node = row["issue_id"].strip()
            if not node or node in node_ids:
                bad("empty_or_duplicate_issue_id",issue)
            node_ids.add(node)
            if repo in ORIGINAL:
                bad("original_project_overlap",issue)
            lic, band = row["license_spdx"], row["activity_band"]
            if not osi_license(lic):
                bad("unapproved_license",issue)
            if project_attributes.setdefault(repo,(lic,band)) != (lic,band):
                bad("inconsistent_repo_attributes",issue)
            bands[band] += 1
            projects[repo] += 1
            associations[row["author_association"]] += 1
            try:
                opened = timestamp(row["created_at"])
                if not START <= opened < END:
                    bad("created_outside_window", issue)
                day = opened.astimezone(dt.timezone.utc).date().isoformat()
                months[day[:7]] += 1
                created_days.append(day)
                obs = hours(row["observed_hours"])
                if obs is None or obs < 720:
                    bad("observation_under_30_days",issue)
                if optional_checks["collected_at"]:
                    elapsed = (timestamp(row["collected_at"])-opened).total_seconds()/3600
                    if obs is None or abs(elapsed-obs)>0.051:
                        bad("observed_vs_collected_time",issue)
                bot = boolean(row["author_is_bot"])
                known = boolean(row["author_known"]) if optional_checks["author_known"] else True
                if bot or not known or (optional_checks["response_complete"] and not boolean(row["response_complete"])):
                    bad("unknown_author_bot_or_incomplete_outcome", issue)
                reason = exclusion_reason({**row,"author_is_bot":bot,"author_known":known})
                reason = reason or screen_reason(row)
                if reason:
                    bad("eligibility_"+reason,issue)
                any_t, maint_t = hours(row["first_any_hours"]), hours(row["first_maint_hours"])
                if any(t is not None and (t>720 or obs is None or t>obs) for t in (any_t,maint_t)):
                    bad("response_outside_observation",issue)
                if maint_t is not None and (any_t is None or any_t > maint_t):
                    bad("maintainer_before_first_person",issue)
                for field, cutoff in (("resp_24h",24),("resp_7d",168),("resp_30d",720)):
                    v = row[field]
                    expected = str(int(any_t is not None and any_t <= cutoff))
                    if v != expected:
                        bad(field+"_inconsistent_with_hours",issue)
                    positive[field] += v == "1"
            except (ValueError,KeyError,OverflowError):
                bad("invalid_timestamp_numeric_or_boolean",issue)
    if n != 10000:
        bad("row_count")
    if dict(bands)!=QUOTAS:
        bad("band_quota")
    for repo, size in projects.items():
        if size>200:
            bad("repo_exceeds_cap",repo)
    month_counts = list(months.values())
    notes = []
    if projects:
        top_share = max(projects.values()) / max(n,1)
        if top_share > .02:
            notes.append("A single repository accounts for over 2% of all rows.")
    if len(month_counts)!=22:
        notes.append("At least one study month has no sampled issues.")
    if month_counts and max(month_counts)>3*statistics.median(month_counts):
        notes.append("A month exceeds three times the median monthly sample size.")
    return dict(ok=not failures,rows=n,unique_issues=len(duplicates),unique_node_ids=len(node_ids),
                projects=len(projects),max_per_project=max(projects.values(),default=0),sha256=sha,
                earliest=min(created_days,default=None),latest=max(created_days,default=None),
                activity_band=dict(bands),author_associations=dict(associations),positive=dict(positive),
                per_month=dict(sorted(months.items())),largest_projects=projects.most_common(5),
                optional_fields_verified=optional_checks,notes=notes,failed_checks=dict(failures),example_failures=cases)


if __name__ == "__main__":
    csv.field_size_limit(sys.maxsize)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input",type=Path)
    args = p.parse_args()
    report = audit(args.input)
    print(json.dumps(report,sort_keys=True,indent=2))
    sys.exit(0 if report["ok"] else 1)
