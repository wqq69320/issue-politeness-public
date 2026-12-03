# 탐색에 걸린 이슈로 프로젝트 용도 확인, 응답은 미사용
import json,subprocess,time
from pathlib import Path
BASE=Path(__file__).resolve().parent
def dump(dest,data):
    tmp=dest.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=1)+'\n')
    tmp.replace(dest)
def collect():
    dest=BASE/'scope_evidence.json'
    data=json.loads(dest.read_text()) if dest.exists() else {}
    phase=json.loads((BASE/'phase2.json').read_text())
    meta=json.loads((BASE/'public_metadata.json').read_text())
    canon={k:(v or {}).get('nameWithOwner',k).lower() for k,v in meta.items()}
    found={}
    for x in json.loads((BASE/'window_rows.json').read_text()):
        found.setdefault(canon.get(x['repo'],x['repo'].lower()),[]).append(x['number'])
    pending=[r for r in sorted(phase,key=lambda r:-phase[r]['lifetime_count']) if str(phase[r]['repo_id']) not in data]
    for start in range(0,len(pending),25):
        group=pending[start:start+25]; parts=[]
        for i,r in enumerate(group):
            a,b=r.split('/'); nums=list(dict.fromkeys(found.get(r.lower(),[])))[:3]
            hits=' '.join(f'i{j}:issue(number:{num}){{number title}}' for j,num in enumerate(nums))
            parts.append(f'r{i}:repository(owner:{json.dumps(a)},name:{json.dumps(b)}){{nameWithOwner databaseId isPrivate description readme:object(expression:"HEAD:README.md"){{...on Blob{{text}}}} {hits} traces:issues(first:3,orderBy:{{field:CREATED_AT,direction:DESC}}){{nodes{{number title}}}}}}')
        for attempt in range(3):
            proc=subprocess.run(['gh','api','--hostname','github.com','graphql','-f','query={'+' '.join(parts)+'}'],capture_output=True,text=True)
            try:
                a=json.loads(proc.stdout)['data'];assert a is not None;break
            except (ValueError,KeyError,AssertionError):
                if attempt==2:raise RuntimeError(proc.stderr[:200])
                time.sleep(2**attempt)
        for i,r in enumerate(group):
            rid=str(phase[r]['repo_id']);z=a.get(f'r{i}')
            if not z or z['isPrivate']:continue
            if z['databaseId']!=int(rid):raise ValueError(r)
            text=((z.get('readme') or {}).get('text') or '')
            data[rid]={'repo':z['nameWithOwner'],'description':z['description'],'readme':text[:2500],'period_examples':[v for k,v in z.items() if k.startswith('i') and k[1:].isdigit() and v],'recent_examples':z['traces']['nodes']}
        dump(dest,data)
        print(len(data),flush=True)
if __name__=='__main__':collect()
