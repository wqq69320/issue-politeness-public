# 2단계 후보의 루트와 라이선스 파일 확인
import json
import re
import sys
from pathlib import Path
P=Path(__file__).resolve().parent
sys.path.insert(0,str(P.parent))
from bulk_fetch import api
from osi_supplement import osi_license
from live_frame import _write

def request(repos,fields):
    parts=[]
    for i,(repo,md) in enumerate(repos):
        owner,name=repo.split('/')
        body=fields(repo,md)
        parts.append(f'r{i}:repository(owner:{json.dumps(owner)},name:{json.dumps(name)}){{{body}}}')
    return api(['graphql'],{'query':'{'+' '.join(parts)+'}'})['data']

def gather():
    phase=json.loads((P/'phase2.json').read_text())
    metadata=json.loads((P/'phase2_meta.json').read_text())
    out=P/'license_material.json'
    result=json.loads(out.read_text()) if out.exists() else {}
    review_ids={str(x["repo_id"]) for file in (P/"checks").glob("*.json") if (x:=json.loads(file.read_text())).get("status")=="review"}
    to_do=[]
    for r in phase:
        m=metadata.get(r)
        if not m or (m.get('recent') or m['issues'])['totalCount']<18 or osi_license((m.get('licenseInfo') or {}).get('spdxId')) or str(m['databaseId']) in result:
            continue
        ref=(((m.get('defaultBranchRef') or {}).get('target') or {}).get('oid'))
        if ref and (str(m['databaseId']) in review_ids or (m.get('recent') or m['issues'])['totalCount']>=90):
            to_do.append((r,dict(ref=ref,rid=m['databaseId'])))
    to_do.sort(key=lambda pair:str(pair[1]["rid"]) not in review_ids)
    for start in range(0,len(to_do),8):
        batch=to_do[start:start+8]
        tree=request(batch,lambda r,m:'root:object(expression:'+json.dumps(m['ref']+':')+'){... on Tree{entries{name type}}}')
        for i,(r,m) in enumerate(batch):
            entries=((tree.get('r'+str(i)) or {}).get('root') or {}).get('entries') or []
            m['names']=[z['name'] for z in entries if z['type']=='blob' and
                (z['name'].lower().startswith(('license','licence','copying','copyright','readme')) or z['name'] in ('package.json','pyproject.toml','Cargo.toml','DESCRIPTION'))][:18]
            m['dirs']=[z['name'] for z in entries if z['type']=='tree' and z['name'].lower() in ('licenses','licences','legal','copyright','licensing')]
        def fields(r,m):
            return ' '.join('l'+str(j)+':object(expression:'+json.dumps(m['ref']+':'+name)+'){... on Blob{oid text isTruncated}}' for j,name in enumerate(m['names'])) or 'databaseId'
        files=request(batch,fields)
        for i,(r,m) in enumerate(batch):
            loaded={}
            for j,name in enumerate(m['names']):
                f=(files.get('r'+str(i)) or {}).get('l'+str(j))
                if not f or not f.get('text') or f.get('isTruncated'):
                    continue
                text=f['text']
                if name.lower().startswith('readme'):
                    # README에서 라이선스 문구와 주변 문맥만 저장
                    lines=text.splitlines()
                    indices={k for ix,l in enumerate(lines) if re.search(r'licen[cs](?:e|ed|ing)|공개 라이선스|许可证|許可證',l,re.I)
                             for k in range(max(0,ix-1),min(len(lines),ix+4))}
                    text='\n'.join(lines[k] for k in sorted(indices))
                loaded[name]=dict(oid=f['oid'],text=text[:185000])
            result[str(m['rid'])]=dict(repo=r,ref=m['ref'],dirs=m['dirs'],files=loaded)
        _write(out,result)
    print('new',len(to_do),'total',len(result))

if __name__=='__main__':
    gather()
