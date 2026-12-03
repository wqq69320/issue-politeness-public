"""공개 저장소와 조직의 기본 이슈 양식을 수집한다."""
import argparse
import json
import re
from pathlib import Path

import yaml

from bulk_fetch import api, now, QueryTooLarge

MODERN = ".github/ISSUE_TEMPLATE"
LEGACY = (".github/ISSUE_TEMPLATE.md", "ISSUE_TEMPLATE.md", "docs/ISSUE_TEMPLATE.md")
BLOB = "... on Blob { oid isTruncated text }"
TREE = "... on Tree { entries { name type } }"
SNAPSHOT = "isPrivate nameWithOwner defaultBranchRef { name target { oid } }"


def read_batched(items, result, make_fields):
    if not items:
        return
    clauses = []
    for i, (repo, value) in enumerate(items):
        owner, name = repo.split("/", 1)
        clauses.append(f"r{i}:repository(owner:{json.dumps(owner)},name:{json.dumps(name)}){{{make_fields(value)}}}")
    try:
        doc = api(["graphql"], {"query":"{" + " ".join(clauses) + "}"}, splittable=len(items)>1)
    except QueryTooLarge:
        cut = len(items)//2
        read_batched(items[:cut], result, make_fields)
        read_batched(items[cut:], result, make_fields)
        return
    for i, (repo, _) in enumerate(items):
        result[repo] = doc["data"][f"r{i}"]


def batched(mapping, make_fields):
    result = {}
    items = list(mapping.items())
    for i in range(0,len(items),20):
        read_batched(items[i:i+20],result,make_fields)
    return result


def file_field(alias, sha, path, selection):
    return f"{alias}:object(expression:{json.dumps(sha+':'+path)}) {{ {selection} }}"


def listing_fields(sha):
    fields = [file_field("folder", sha, MODERN, TREE)]
    fields += [file_field("old"+str(n), sha, p, "... on Blob { oid }") for n,p in enumerate(LEGACY)]
    return " ".join(fields)


def parse_template(path, text):
    if path.lower().endswith((".yaml", ".yml")):
        spec = yaml.safe_load(text)
        if not isinstance(spec,dict) or not isinstance(spec.get("body"),list):
            raise ValueError("Missing YAML issue form body list")
        labels = []
        for field in spec["body"]:
            if isinstance(field,dict) and field.get("type") != "markdown":
                label = (field.get("attributes") or {}).get("label")
                if isinstance(label,str) and label.strip():
                    labels.append(label.strip())
        return "issue_form", str(spec.get("name") or Path(path).name), labels
    fm = re.match(r"\A---[ \t]*\r?\n(.*?)\r?\n---(?:\r?\n|$)",text,re.S)
    info = yaml.safe_load(fm[1]) if fm else {}
    body = text[fm.end():] if fm else text
    # 코드 예제와 HTML 안내문의 제목 제외
    body = re.sub(r"<!--.*?-->", "", body, flags=re.S)
    body = re.sub(r"(?ms)^(\x60{3,}|~{3,})[^\n]*\n.*?^\1[ \t]*$", "", body)
    labels = [m[1].strip().strip("#").strip() for m in re.finditer(r"^#{1,6}[ \t]+(.+?)\s*$",body,re.M)]
    return "markdown", str((info or {}).get("name") or Path(path).name), labels


def collect(names):
    owners = {r.split("/")[0]+"/.github" for r in names}
    targets = sorted(set(names) | owners)
    snapshots = batched(dict.fromkeys(targets), lambda _:SNAPSHOT)
    public = {r: v["defaultBranchRef"]["target"]["oid"] for r,v in snapshots.items()
              if v and not v["isPrivate"] and v["defaultBranchRef"]}
    listing = batched(public, listing_fields)
    paths, configs = {}, {}
    for repo,r in listing.items():
        if r is None:
            raise RuntimeError(f"Repository became unreadable during template lookup: {repo}")
        entries = (r["folder"] or {}).get("entries") or []
        files = [e["name"] for e in entries if e["type"]=="blob"]
        configs[repo] = [f"{MODERN}/{n}" for n in files if n.lower() in ("config.yml","config.yaml")]
        paths[repo] = [f"{MODERN}/{n}" for n in files if n.lower().endswith((".md",".yaml",".yml"))
                       and f"{MODERN}/{n}" not in configs[repo]]
        if not paths[repo] and not configs[repo]:
            paths[repo] = [p for i,p in enumerate(LEGACY) if (r["old"+str(i)] or {}).get("oid")][:1]
    needed = {r:(public[r],p) for r,p in paths.items() if p}
    contents = batched(needed, lambda val:" ".join(file_field("f"+str(i),val[0],p,BLOB) for i,p in enumerate(val[1])))
    timestamp = now().isoformat()
    for repo in names:
        upstream = repo.split("/")[0]+"/.github"
        scope, src = "local", repo
        if repo not in public:
            scope, src = "repository_unavailable", None
        elif not (paths[repo] or configs[repo]):
            if upstream in public and (paths[upstream] or configs[upstream]):
                scope, src = "owner_default", upstream
            else:
                scope, src = "none", None
        record = dict(repo=repo, collected_at=timestamp, current_snapshot_only=True,
                      repo_branch=(snapshots.get(repo) or {}).get("defaultBranchRef"),
                      scope=scope, source_repo=src, source_commit=public.get(src),
                      config_files=configs.get(src,[]),templates={})
        for i,path in enumerate(paths.get(src,[])):
            blob = (contents.get(src) or {}).get(f"f{i}") or {}
            details = dict(file_oid=blob.get("oid"))
            if blob.get("isTruncated") or blob.get("text") is None:
                details["parse_error"] = "Content missing or truncated"
            else:
                try:
                    kind,title,labels = parse_template(path,blob["text"])
                    details.update(kind=kind,name=title,headings=labels)
                except (ValueError,AttributeError,TypeError,yaml.YAMLError) as exc:
                    details["parse_error"] = type(exc).__name__
            record["templates"][path] = details
        yield record


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repos",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    args=p.parse_args()
    raw=args.repos.read_text()
    try:
        entries=json.loads(raw)
    except ValueError:
        entries=raw.splitlines()
    names=list(dict.fromkeys((s if isinstance(s,str) else s["repo"]).strip() for s in entries))
    if any(not re.fullmatch(r"[\w.-]+/[\w.-]+", r) for r in names):
        raise ValueError("Expected public GitHub repository owner/name strings")
    args.out.mkdir(parents=True,exist_ok=True)
    records=list(collect(names))
    for record in records:
        target = args.out/(record["repo"].replace("/","+")+".json")
        temp = target.with_suffix(".tmp")
        temp.write_text(json.dumps(record,ensure_ascii=False,indent=2)+"\n")
        temp.replace(target)
    print(f"Saved {len(records)} repository snapshots with {sum(len(r['templates']) for r in records)} templates")


if __name__=="__main__":
    main()
