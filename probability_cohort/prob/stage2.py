# 2단계 독립 추출과 적격성 검사
import concurrent.futures as cf
import hashlib
import os
import json
import threading
import time
from pathlib import Path
from screen import screen
from bulk_fetch import api
from metadata_stage import save
P=Path(__file__).resolve().parent
DESIGN=json.loads((P/"design.json").read_text())

def prob(n):
    if n<=500:return .75
    if n<=3000:return .50
    if n<=15000:return .30
    return .12

def rank(seed,idx):
    return int.from_bytes(hashlib.sha256(f"{seed}:{idx}".encode()).digest(),"big")

def screen_save(repo,meta,path):
    if path.exists():
        return json.loads(path.read_text())
    decisions=P/"scope_decisions.json"
    rule=json.loads(decisions.read_text()).get(str(meta["databaseId"]),{}) if decisions.exists() else {}
    if rule.get("exclude"):
        row=dict(repo=repo,repo_id=meta["databaseId"],status="ineligible",reason="scope_exclusion",scope=rule)
    else:
        row=screen(repo,metadata=meta)
    save(path,row)
    return row

def main():
    os.environ["ISSUE_FRAME_BATCHING"]="1"
    pool=cf.ThreadPoolExecutor(max_workers=16)
    checks=P/"checks";checks.mkdir(exist_ok=True)
    mf=P/"phase2_meta.json"
    metas=json.loads(mf.read_text()) if mf.exists() else {}
    futures={}; errors={};retried={}
    while True:
        raw=json.loads((P/"public_metadata.json").read_text())
        picked={}; mapped=set()
        for alias,m in raw.items():
            if not m or m['isPrivate'] or m['databaseId'] in mapped: continue
            mapped.add(m['databaseId'])
            n=m["issues"]["totalCount"]
            rid=m["databaseId"]
            if n>=18 and rank(DESIGN['phase2_seed'],rid)<int(prob(n)*2**256):
                picked[m["nameWithOwner"]]=dict(repo_id=rid,q=prob(n),lifetime_count=n)
        save(P/"phase2.json",picked)
        missing=[k for k in picked if k not in metas]
        if missing:
            for off in range(0,len(missing),16):
                group=missing[off:off+16]
                parts=[]
                for i,name in enumerate(group):
                    owner,leaf=map(json.dumps,name.split("/",1))
                    parts.append(f"r{i}:repository(owner:{owner},name:{leaf}){{databaseId visibility defaultBranchRef{{target{{oid}}}}}}")
                response=api(["graphql"],{"query":"{"+" ".join(parts)+"}"})["data"]
                lookup={m["nameWithOwner"]:m for m in raw.values() if m}
                for i,name in enumerate(group):
                    extra=response.get(f"r{i}")
                    if not extra or extra["databaseId"]!=lookup[name]["databaseId"]:
                        raise RuntimeError("Metadata changed or unavailable: "+name)
                    metas[name]=dict(lookup[name],**{"visibility":extra["visibility"],"defaultBranchRef":extra["defaultBranchRef"]})
                save(mf,metas)
        for key, v in picked.items():
            where=checks/f'{v["repo_id"]}.json'
            if key.casefold()=="microsoft/vscode" and (P/"defer_vscode").exists():continue
            if where.exists() or key in futures or key in errors:continue
            futures[key]=pool.submit(screen_save,key,metas[key],where)
        for key,f in list(futures.items()):
            if not f.done():continue
            del futures[key]
            try:
                row=f.result()
                save(checks/f'{picked[key]["repo_id"]}.json',row)
            except Exception as exc:
                retried[key]=retried.get(key,0)+1
                if retried[key]>=3:errors[key]=str(exc)
                print("retry",key,str(exc)[:180],flush=True)
        states=json.loads((P/"window_status.json").read_text())
        names=json.loads((P/"window_candidates.json").read_text())
        if states['bins_completed']==58 and set(raw)==set(names) and not futures and not errors:
            absent=[x for x in picked.values() if not (checks/f'{x["repo_id"]}.json').exists()]
            if not absent:break
        if errors:save(P/"screen_errors.json",errors)
        time.sleep(2)
    pool.shutdown()
    print("All screen checks finished",len(picked),flush=True)
if __name__=="__main__":main()
