import argparse
import json
import os
import subprocess
import time
from pathlib import Path

def main():
    arg = argparse.ArgumentParser()
    arg.add_argument('--limit',type=int,default=600)
    opt=arg.parse_args()
    base=Path(__file__).resolve().parent
    repos=json.loads((base/'candidates.json').read_text())[:opt.limit]
    target=base/'metadata.json'
    metadata=json.loads(target.read_text()) if target.exists() else {}
    missing=[r for r in repos if r not in metadata]
    fields='nameWithOwner databaseId isFork isPrivate isArchived hasIssuesEnabled licenseInfo{spdxId} primaryLanguage{name} repositoryTopics(first:10){nodes{topic{name}}}'
    for start in range(0,len(missing),40):
        names=missing[start:start+40]
        clauses=[]
        for i,repo in enumerate(names):
            owner,name=repo.split('/',1)
            clauses.append(f'r{i}:repository(owner:{json.dumps(owner)},name:{json.dumps(name)}){{{fields}}}')
        query='{'+ ' '.join(clauses)+'}'
        for attempt in range(4):
            p=subprocess.run(['gh','api','graphql','-f','query='+query],capture_output=True,text=True)
            try:
                result=json.loads(p.stdout)
                errors=result.get('errors',[])
                if any(error.get('type') not in ('NOT_FOUND','FORBIDDEN') for error in errors):
                    raise ValueError(str(errors)[:300])
                data=result['data']
                assert all('r'+str(i) in data for i in range(len(names)))
                break
            except (ValueError,KeyError,TypeError,AssertionError) as exc:
                if attempt==3:
                    raise RuntimeError('Metadata query failed: '+p.stderr[:300]) from exc
                time.sleep(3*(attempt+1))
        for i,repo in enumerate(names):
            metadata[repo]=data['r'+str(i)]
        tmp=target.with_suffix('.tmp')
        tmp.write_text(json.dumps(metadata,ensure_ascii=False,indent=1)+'\n')
        os.replace(tmp,target)
        print('Saved',len(metadata),flush=True)
if __name__=='__main__':
    main()
