"""Read current default branch history at study-quarter boundaries and reconstruct template headings."""
import argparse
import concurrent.futures as cf
import csv
from collections import defaultdict,Counter
import hashlib
import json
from pathlib import Path
import sys
from sources import ROOT, EXPANSION, PROBABILITY

sys.path.insert(0, str(ROOT / 'expansion'))
from bulk_fetch import api,QueryTooLarge
from bulk_templates import parse_template
P=Path(__file__).resolve().parent
CACHE=P/'history_cache'
DATES=['2024-12-31','2025-03-31','2025-06-30','2025-09-30','2025-12-31','2026-03-31','2026-06-30','2026-09-30','2026-10-27']
LEGACY=['.github/ISSUE_TEMPLATE.md','ISSUE_TEMPLATE.md','docs/ISSUE_TEMPLATE.md']
def query(parts):
    if not parts:return {}
    digest=hashlib.sha256(json.dumps(parts,sort_keys=True).encode()).hexdigest()
    path=CACHE/(digest+'.json')
    if path.exists():return json.loads(path.read_text())
    fields=[]
    for idx,(k,name,sub) in enumerate(parts):
        owner,repo=name.split('/')
        fields.append(f'r{idx}:repository(owner:{json.dumps(owner)},name:{json.dumps(repo)})'+'{isPrivate '+sub+'}')
    try:
        obj=api(['graphql'],dict(query='{'+ ' '.join(fields)+'}'),splittable=len(parts)>1)['data']
        result={k:obj['r'+str(i)] for i,(k,_,_) in enumerate(parts)}
    except QueryTooLarge:
        m=len(parts)//2;result={**query(parts[:m]),**query(parts[m:])}
    temp=path.with_suffix('.tmp');temp.write_text(json.dumps(result,ensure_ascii=False));temp.replace(path)
    return result
def many(parts,batch):
    groups=[parts[i:i+batch] for i in range(0,len(parts),batch)];res={}
    with cf.ThreadPoolExecutor(max_workers=3) as pool:
        for d in pool.map(query,groups):res.update(d)
    return res
def run():
    CACHE.mkdir(exist_ok=True)
    repos=set()
    for folder in (EXPANSION, PROBABILITY):
        with (folder / 'projects.csv').open() as f:repos.update(row['repo'] for row in csv.DictReader(f))
    owners={r.split('/')[0]+'/.github' for r in repos}
    names=sorted(repos|owners)
    hist=' '.join(f'h{i}:history(first:1,until:"{date}T23:59:59Z")'+'{nodes{oid}}' for i,date in enumerate(DATES))
    raw=many([(r,r,'defaultBranchRef{target{... on Commit{'+hist+'}}}') for r in names],8)
    refs={}
    for r,v in raw.items():
        node=((v or {}).get('defaultBranchRef') or {}).get('target') or {}
        if v and not v['isPrivate'] and node:
            refs[r]=[next(iter(node[f'h{i}']['nodes']),{}).get('oid') for i in range(len(DATES))]
    requests=[]
    for r,arr in sorted(refs.items()):
        for oid in sorted(set(arr)-{None}):
            key=r+'@'+oid
            sub=f'dir:object(expression:"{oid}:.github/ISSUE_TEMPLATE")'+'{... on Tree{entries{name type oid}}}'
            for j,p in enumerate(LEGACY):
                sub+=f' f{j}:object(expression:"{oid}:{p}")'+'{... on Blob{oid}}'
            requests.append((key,r,sub))
    print('Repositories',len(repos),'historical repo/commit pairs',len(requests),flush=True)
    listings=many(requests,24);snap={};blobs={}
    for key,r,_ in requests:
        row=listings[key];files=[];config=False
        if not row or row['isPrivate']:continue
        for x in (row['dir'] or {}).get('entries',[]) or []:
            name=x['name'];lower=name.lower()
            if x['type']!='blob':continue
            if lower in ('config.yml','config.yaml'):config=True;continue
            if lower.endswith(('.md','.yml','.yaml')):files.append(('.github/ISSUE_TEMPLATE/'+name,x['oid']))
        if not files and not config:
            for j,p in enumerate(LEGACY):
                if row[f'f{j}'] and row[f'f{j}'].get('oid'):
                    files.append((p,row[f'f{j}']['oid']));break
        snap[key]=(files,config)
        for p,oid in files:blobs.setdefault(oid,(r,p))
    requests=[(oid,r,f'item:object(oid:"{oid}")'+'{... on Blob{oid text isTruncated}}') for oid,(r,p) in sorted(blobs.items())]
    print('Unique historical template blobs',len(requests),flush=True)
    texts=many(requests,20);variants=[];summary=Counter();evidence=[]
    for repo in sorted(repos):
        files={};upstream=repo.split('/')[0]+'/.github'
        for i,d in enumerate(DATES):
            sha=refs.get(repo,[None]*len(DATES))[i]
            if not sha:continue
            chosen=repo; usedsha=sha
            if repo+'@'+sha not in snap:continue
            v,cfg=snap[repo+'@'+sha]
            if not v and not cfg:
                s=refs.get(upstream,[None]*len(DATES))[i]
                if s and upstream+'@'+s in snap:v,cfg=snap[upstream+'@'+s];chosen=upstream;usedsha=s
            for p,oid in v:
                key=oid[:12]+'/'+p
                evidence.append([repo,d,chosen,usedsha,p,oid])
                if key in files:continue
                blob=(texts.get(oid) or {}).get('item') or {}
                entry={'file_oid':oid}
                try:
                    if blob.get('isTruncated') or blob.get('text') is None:raise ValueError('Unavailable')
                    kind,title,heads=parse_template(p,blob['text']);entry.update(kind=kind,name=title,headings=heads)
                except Exception as e:entry['parse_error']=type(e).__name__
                files[key]=entry
        variants.append({'repo':repo,'templates':files})
    (P/'historical_templates.json').write_text(json.dumps(variants,ensure_ascii=False))
    (P/'historical_template_sources.json').write_text(json.dumps({'dates_utc':DATES,'method':'Current default branch history at snapshot dates, including owner default fallback; variants between snapshots or removed branches may be missed.','source_columns':['repo','date','source_repo','commit','path','blob'],'evidence':evidence,'repo_snapshot_coverage':{r:refs.get(r,[None]*len(DATES)) for r in sorted(repos)}},ensure_ascii=False))
    print('Finished',len(variants),'projects',sum(bool(v['templates']) for v in variants),'with historical templates',flush=True)
if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    run()
