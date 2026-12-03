"""연구 기간의 공개 이슈를 확인하고 저장소 적격 여부를 판정한다."""
import argparse
import collections
import fcntl
import hashlib
import json
import math
import os
import re
import sys
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = HERE.parent
sys.path.insert(0,str(WORK))
from bulk_fetch import api
from bulk_eligibility import exclusion_reason
from osi_supplement import osi_license
from quality_filter import screen_reason
from license_fallback import fetch_objects, IDS, NAMES, SPDX_REF, norm, GENERIC_GNU
from live_frame import START, END, _write

DEFAULT_SEED = "issue-politeness-prob-v1"
CACHE = HERE/"screen-cache-v1"
FIELDS = """databaseId nameWithOwner isPrivate visibility isFork isArchived hasIssuesEnabled
isEmpty createdAt description primaryLanguage{name} licenseInfo{spdxId}
defaultBranchRef{target{oid}}
recent:issues(first:1,filterBy:{since:"2025-01-01T00:00:00Z"}){totalCount}"""
QUERY = """query($owner:String!,$name:String!,$after:String,$since:DateTime!){
 repository(owner:$owner,name:$name){
  databaseId
  issues(first:100,after:$after,filterBy:{since:$since},orderBy:{field:CREATED_AT,direction:DESC}){
   nodes{number createdAt title body stateReason authorAssociation author{login __typename}}
   pageInfo{hasNextPage endCursor}
  }
 }
}"""
QUARTERS = [f"2025Q{i}" for i in (1,2,3,4)] + [f"2026Q{i}" for i in (1,2,3)]


def _slug(name):
    return hashlib.sha256(name.casefold().encode()).hexdigest()[:20]


def metadata_many(repos):
    # 1차 확인용 메타데이터 일괄 조회
    names=list(dict.fromkeys(repos))
    found={}
    for i in range(0,len(names),35):
        batch=names[i:i+35]
        fragments=[]
        for j, full in enumerate(batch):
            owner,name=full.split("/")
            fragments.append(f'r{j}:repository(owner:{json.dumps(owner)},name:{json.dumps(name)}){{{FIELDS}}}')
        result=api(["graphql"],{"query":"{" + " ".join(fragments)+"}"})
        found.update({full:result["data"][f"r{j}"] for j,full in enumerate(batch)})
    return found


@lru_cache(maxsize=1)
def _canonical():
    path=CACHE/"spdx-refs.json"
    if path.exists():
        return json.loads(path.read_text())
    files=fetch_objects([("spdx/license-list-data",["text/"+s+".txt" for s in IDS],SPDX_REF)])[0]
    if len(files)!=len(IDS):
        raise RuntimeError("Missing reference license text")
    refs={hashlib.sha256(norm(x["text"]).encode()).hexdigest():
          GENERIC_GNU.get(Path(name).stem,Path(name).stem) for name,x in files.items()}
    _write(path,refs)
    return refs


def _license(repo, meta, folder):
    spdx=(meta.get("licenseInfo") or {}).get("spdxId")
    if osi_license(spdx):
        return spdx,{"source":"GitHub licenseInfo"}
    manual=HERE/"manual_licenses.json"
    if manual.exists():
        record=json.loads(manual.read_text()).get(str(meta["databaseId"]))
        if record:
            if not record.get("evidence") or not osi_license(record.get("spdx_id")):
                raise ValueError("Manual license decision needs confirmed OSI ID and evidence")
            return record["spdx_id"],record
    commit=(((meta.get("defaultBranchRef") or {}).get("target") or {}).get("oid"))
    path=folder/"license.json"
    if path.exists():
        record=json.loads(path.read_text())
        if record["commit"]==commit:
            return record["spdx_id"],record
    # 수동 검토용 루트 라이선스 근거 저장
    files=fetch_objects([(repo,NAMES,commit)]) [0] if commit else {}
    refs=_canonical() if files else {}
    matches={p:refs.get(hashlib.sha256(norm(x["text"]).encode()).hexdigest()) for p,x in files.items()}
    good=len(set(matches.values()))==1 and all(matches.values())
    known=next(iter(matches.values())) if matches and good else None
    record=dict(source="root license exact normalized comparison",commit=commit,github_spdx=spdx,
                spdx_id=known,paths={p:{"oid":x["oid"],"spdx_id":matches[p]} for p,x in files.items()})
    _write(path,record)
    return known,record


def _quarter(ts):
    return ts[:4]+"Q"+str((int(ts[5:7])-1)//3+1)


def _page(repo, repo_id, cursor, override_marker):
    owner,name=repo.split("/")
    if os.environ.get("ISSUE_FRAME_BATCHING")=="1":
        from page_batch import page
        rr=page(repo,cursor,START)
    else:
        bundle=api(["graphql"],{"query":QUERY,"variables":{"owner":owner,"name":name,"after":cursor,"since":START}})
        rr=bundle["data"]["repository"]
    if rr is None or rr["databaseId"] != repo_id:
        raise RuntimeError("Repository identity changed while reading issues")
    conn=rr["issues"]
    compact=[]
    for issue in conn["nodes"]:
        date=issue["createdAt"]
        reason=None
        if START <= date < END:
            issue["repo"]=repo
            reason=exclusion_reason(issue) or screen_reason(issue)
            if not reason and override_marker and re.search(override_marker,issue["title"]):
                reason="repository_automation_or_registry_marker"
        compact.append([issue["number"], date, reason])
    return dict(input_cursor=cursor, rows=compact, page_info=conn["pageInfo"])


def _build(repo, repo_id, folder):
    final=folder/"inventory.json"
    if final.exists():
        return json.loads(final.read_text())
    marker_file=WORK/"scope_row_markers.json"
    marker=(json.loads(marker_file.read_text()).get(repo,{}) if marker_file.exists() else {}).get("title_regex")
    cursor=last=None
    rows={}
    counts=collections.Counter()
    page_no=0
    while True:
        page_no+=1
        page_path=folder/f"page-{page_no:06d}.json"
        if page_path.exists():
            data=json.loads(page_path.read_text())
        else:
            data=_page(repo,repo_id,cursor,marker)
            _write(page_path,data)
        if data["input_cursor"]!=cursor:
            raise RuntimeError("Checkpoint cursor mismatch")
        for number,date,reason in data["rows"]:
            if last and last<date:
                raise RuntimeError("Issue chronology changed during paging")
            last=date
            if reason is None:
                continue
            if number in rows:
                raise RuntimeError("Repeated issue in repository pagination")
            rows[number]=[number,date,reason]
            if not reason:
                counts[_quarter(date)]+=1
        info=data["page_info"]
        done=not info["hasNextPage"] or (last is not None and last<START)
        # 마지막 이슈보다 뒤의 완전히 확인된 분기만 집계
        # 두 분기 미달이면 6개 분기 조건 충족 불가
        fails=sum(counts[q]<3 for q in QUARTERS if done or (last and q>_quarter(last)))
        if done or fails>=2:
            result=dict(repo=repo,repo_id=repo_id,complete=bool(done),
                        quarter_counts={q:counts[q] for q in QUARTERS},
                        rows=list(rows.values()))
            _write(final,result)
            return result
        if not data["rows"] or not info["endCursor"] or info["endCursor"]==cursor:
            raise RuntimeError("Issue cursor did not advance")
        cursor=info["endCursor"]


def _sample(repo_id, frame, cap, seed):
    population=[(n,d) for n,d,reason in frame["rows"] if not reason]
    scored=sorted(population,key=lambda r: hashlib.sha256(f"{seed}:{repo_id}:{r[0]}".encode()).digest())
    n=len(population)
    return dict(N_eligible=n,pi_issue_given_repo=min(cap,n)/n,
                selected=[dict(number=num,created_at=date) for num,date in scored[:cap]])


def screen(repo, *, cap=100,seed=DEFAULT_SEED,metadata=None):
    if not 1<=cap<=100:
        raise ValueError("cap between 1 and 100")
    if metadata is None:
        metadata=metadata_many([repo])[repo]
    result=dict(repo=repo,repo_id=None,status="ineligible",reason="",license_spdx=None,
                N_eligible=None,quarter_counts=None,pi_issue_given_repo=None,selected=[])
    if not metadata:
        result.update(status="review",reason="repository_unavailable")
        return result
    if "recent" not in metadata and "issues" not in metadata:
        raise ValueError("metadata must include recent.totalCount; obtain it from metadata_many()")
    repo=metadata["nameWithOwner"]
    rid=metadata["databaseId"]
    result.update(repo=repo,repo_id=rid,metadata=metadata)
    if metadata.get("isPrivate") or metadata.get("visibility")!="PUBLIC":
        result["reason"]="not_public"
        return result
    if (metadata.get("recent") or metadata["issues"])["totalCount"]<18:
        result["reason"]="fewer_than_18_issues_in_upper_bound"
        return result
    folder=CACHE/str(rid)
    folder.mkdir(parents=True,exist_ok=True)
    with (folder/"collect.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        frame=_build(repo,rid,folder)
        result.update(quarter_counts=frame["quarter_counts"],frame_path=str(folder/"inventory.json"),
                      frame_complete=frame["complete"],raw_issues_seen=len(frame["rows"]))
        if sum(x>=3 for x in frame["quarter_counts"].values())<6:
            result["reason"]="insufficient_quarters"
            return result
        if not frame["complete"]:
            raise RuntimeError("Cannot sample from a partial eligible frame")
        lic,evidence=_license(repo,metadata,folder)
        result.update(license_spdx=lic,license_evidence=evidence)
        if not lic:
            result.update(status="review",reason="license_requires_review")
            return result
        result.update(status="eligible",reason="",**_sample(rid,frame,cap,seed))
        return result


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("repo")
    p.add_argument("--cap",type=int,default=100)
    p.add_argument("--seed",default=DEFAULT_SEED)
    a=p.parse_args()
    print(json.dumps(screen(a.repo,cap=a.cap,seed=a.seed)))
