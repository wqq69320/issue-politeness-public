# 미확인 라이선스와 고정 SPDX 원문 대조, 정확히 일치한 근거만 저장
import hashlib
import json
import re
from pathlib import Path

from bulk_fetch import api
from bulk_eligibility import osi_license

BASE = Path(__file__).resolve().parent
SPDX_REF = "v3.28.0"
IDS = ["MIT","Apache-2.0","BSD-3-Clause","BSD-2-Clause","ISC","MPL-2.0","EPL-2.0",
       "GPL-2.0-only","GPL-3.0-only","AGPL-3.0-only","LGPL-2.1-only","LGPL-3.0-only",
       "BSL-1.0","Unlicense","Zlib","0BSD","EUPL-1.2"]
# GNU 공통 배포 조건만으로는 only/or-later 구분 불가
GENERIC_GNU = {k:k.replace("-only","") for k in IDS if k.endswith("-only")}
NAMES = ("LICENSE","LICENSE.md","LICENSE.txt","COPYING","COPYING.md","COPYING.txt","LICENCE","LICENCE.md","LICENCE.txt")


def norm(text):
    return " ".join(text.replace("\ufeff","").split())


def fetch_objects(groups):
    fragments = []
    for i,(repo, paths,ref) in enumerate(groups):
        owner,name=repo.split("/")
        objs=[]
        for j,path in enumerate(paths):
            objs.append(f'b{j}:object(expression:{json.dumps(ref+":"+path)}){{... on Blob{{oid text isTruncated}}}}')
        fragments.append(f'r{i}:repository(owner:{json.dumps(owner)},name:{json.dumps(name)}){{'+" ".join(objs)+"}")
    data=api(["graphql"],{"query":"{"+" ".join(fragments)+"}"})["data"]
    return [{path:row for j,path in enumerate(paths) if (row:=(data.get(f"r{i}") or {}).get(f"b{j}")) and row.get("text") and not row["isTruncated"]}
            for i,(_,paths,_) in enumerate(groups)]


def main():
    docs = fetch_objects([("spdx/license-list-data",["text/"+k+".txt" for k in IDS],SPDX_REF)])[0]
    if len(docs)!=len(IDS):
        raise RuntimeError("Incomplete SPDX canonical reference set")
    canonical={norm(blob["text"]):GENERIC_GNU.get(Path(name).stem,Path(name).stem) for name,blob in docs.items()}
    meta=json.loads((BASE/"metadata.json").read_text())
    names=[k for k,r in meta.items() if r and not r.get("isPrivate") and (r.get("licenseInfo") or {}).get("spdxId") in (None,"NOASSERTION")]
    dest=BASE/"license_audit.json"
    audit=json.loads(dest.read_text()) if dest.exists() else {}
    pending=[k for k in names if k not in audit]
    for offset in range(0,len(pending),10):
        repos=pending[offset:offset+10]
        batches=fetch_objects([(r,NAMES,"HEAD") for r in repos])
        for repo,files in zip(repos,batches):
            proven=[]
            for name,blob in files.items():
                hit=canonical.get(norm(blob["text"]))
                if hit and osi_license(hit):
                    proven.append(dict(path=name,oid=blob["oid"],spdx_id=hit))
            # 루트의 라이선스 파일이 모두 같은 원문과 일치할 때만 채택
            good=len(files)>0 and len(proven)==len(files) and len({x["spdx_id"] for x in proven})==1
            audit[repo]=dict(spdx_id=proven[0]["spdx_id"] if good else None,
                exact_matches=proven,root_files_found=list(files),reference=SPDX_REF)
        tmp=dest.with_suffix(".tmp")
        tmp.write_text(json.dumps(audit,indent=1)+"\n")
        tmp.replace(dest)
    print("Examined",len(audit),"confirmed",sum(bool(r["spdx_id"]) for r in audit.values()))

if __name__=="__main__":
    main()
