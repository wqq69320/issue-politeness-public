# 최초 공개 이슈의 작성 시각으로 부적격 여부 확인
import json
import os
import subprocess
import tempfile
from pathlib import Path

P = Path(__file__).resolve().parent
CUTOFF = "2025-07-01T00:00:00Z"
PROOF = P / "oldest_issue_bounds.json"

def store(path, value, *, exclusive=False):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
        tmp=Path(f.name)
    try:
        if exclusive:
            try:
                os.link(tmp,path)
            except FileExistsError:
                return False
        else:
            os.replace(tmp,path)
        return True
    finally:
        tmp.unlink(missing_ok=True)

def main():
    phase=json.loads((P/"phase2.json").read_text())
    pending=[(r,x['repo_id']) for r,x in phase.items() if not (P/'checks'/f"{x['repo_id']}.json").exists()]
    if not pending:
        print("All phase-two projects already have decisions.")
        return
    meta=json.loads((P/'phase2_meta.json').read_text())
    known=json.loads((P/'window_rows.json').read_text())
    prior=PROOF.exists() and json.loads(PROOF.read_text()) or {}
    fields=[]
    for i,(r,_) in enumerate(pending):
        owner,name=r.split('/',1)
        fields.append(f'r{i}:repository(owner:{json.dumps(owner)},name:{json.dumps(name)}){{databaseId nameWithOwner isPrivate issues(first:1,orderBy:{{field:CREATED_AT,direction:ASC}}){{nodes{{number createdAt}}}}}}')
    subprocess_result=subprocess.run(['gh','api','--hostname','github.com','graphql','-f','query={'+' '.join(fields)+'}'],capture_output=True,text=True,check=True)
    response=json.loads(subprocess_result.stdout)
    if response.get('errors'):raise RuntimeError('Partial GitHub response; no decisions written')
    updates={}
    for i,(repo,rid) in enumerate(pending):
        live=response['data']['r'+str(i)]
        if not live or live['isPrivate'] or live['databaseId']!=rid or live['nameWithOwner'].casefold()!=repo.casefold():
            continue
        nodes=live['issues']['nodes']
        if len(nodes)!=1:continue
        first=nodes[0]
        if any(x['created_at']<first['createdAt'] and x['repo'].casefold()==repo.casefold() for x in known):
            raise ValueError(f"Oldest issue conflicts with a known visible opening for {repo}")
        evidence=dict(repo_id=rid,repo=live['nameWithOwner'],source='GitHub GraphQL repository.issues(first:1,orderBy:{field:CREATED_AT,direction:ASC}); no states or date filter',issue_number=first['number'],created_at=first['createdAt'],cutoff=CUTOFF,proves_ineligible=first['createdAt']>=CUTOFF)
        prior[str(rid)]=evidence
        if evidence['proves_ineligible']:
            updates[rid]=dict(repo=repo,repo_id=rid,status='ineligible',reason='oldest_issue_after_two_study_quarters',metadata=meta[repo],license_spdx=None,N_eligible=None,pi_issue_given_repo=None,quarter_counts=None,selected=[],oldest_issue_bound=evidence)
    store(PROOF,prior)
    written=[rid for rid,check in updates.items() if store(P/'checks'/f'{rid}.json',check,exclusive=True)]
    print(f"Checked {len(pending)} missing candidates; certified {len(updates)}; new decision IDs {written}")

if __name__=='__main__':main()
