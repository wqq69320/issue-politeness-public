# 분기별 무작위 시간 구간의 GitHub 공개 이슈 탐색
import argparse
import json
import os
import random
import re
import subprocess
import time
from datetime import datetime,timedelta,timezone
from pathlib import Path
from urllib.parse import urlsplit

BASE=Path(__file__).resolve().parent
SEED="issue-politeness-prob-20261202-window-v1"
UTC=timezone.utc
EDGES=['2025-01-01','2025-04-01','2025-07-01','2025-10-01','2026-01-01','2026-04-01','2026-07-01','2026-10-01','2026-10-28']
STRATA=['2025Q1','2025Q2','2025Q3','2025Q4','2026Q1','2026Q2','2026Q3','2026Oct']
def stamp(x): return x.strftime('%Y-%m-%dT%H:%M:%SZ')
def day(s): return datetime.fromisoformat(s).replace(tzinfo=UTC)
def write(p,v):
    tmp=p.with_suffix('.tmp')
    tmp.write_text(json.dumps(v,ensure_ascii=False,indent=1)+'\n')
    os.replace(tmp,p)
def draw():
    manifest={'seed':SEED,'design':'Within each stratum fixed-size simple random sample without replacement of UTC minutes. No repository or response selection. Immutable design.','strata':[],'windows':[]}
    for i,s in enumerate(STRATA):
        a,b=day(EDGES[i]),day(EDGES[i+1])
        B=int((b-a).total_seconds()/60)
        n=2 if i==7 else 8
        rng=random.Random(SEED+'/'+s)
        offsets=sorted(rng.sample(range(B),n))
        manifest['strata'].append(dict(stratum=s,start=stamp(a),end_exclusive=stamp(b),total_minutes=B,drawn_minutes=n))
        for j,t in enumerate(offsets):
            begin=a+timedelta(minutes=t)
            manifest['windows'].append(dict(window_id=f'{s}-{j+1:02d}',stratum=s,offset_minute=t,start=stamp(begin),end_exclusive=stamp(begin+timedelta(minutes=1))))
    return manifest
def get(start,end,page):
    incl=end-timedelta(seconds=1)
    q=f'is:public is:issue created:{stamp(start)}..{stamp(incl)}'
    for attempt in range(6):
        t=time.monotonic()
        proc=subprocess.run(['gh','api','--hostname','github.com','-X','GET','search/issues','-f','q='+q,'-f','sort=created','-f','order=asc','-f','per_page=100','-f','page='+str(page)],capture_output=True,text=True)
        time.sleep(max(0,2.15-(time.monotonic()-t)))
        if proc.returncode==0:
            return json.loads(proc.stdout)
        if 'rate limit' in proc.stderr.lower() or 'HTTP 429' in proc.stderr or 'HTTP 403' in proc.stderr:
            time.sleep(61)
        elif '502' in proc.stderr or '503' in proc.stderr or '504' in proc.stderr:
            time.sleep(2**attempt)
        else: raise RuntimeError(proc.stderr[:200])
    raise RuntimeError('Exhausted retries on '+q)
def verify_visible(a,b,items):
    query = "query($q:String!){search(query:$q,type:ISSUE,first:100){issueCount nodes{__typename ...on Issue{number createdAt repository{nameWithOwner isPrivate}}} pageInfo{hasNextPage}}}"
    args=['gh','api','--hostname','github.com','graphql','-f','query='+query,'-f',f'q=is:public is:issue created:{stamp(a)}..{stamp(b-timedelta(seconds=1))}']
    proc=subprocess.run(args,capture_output=True,text=True,check=True)
    res=json.loads(proc.stdout)['data']['search']
    if not res or res['pageInfo']['hasNextPage']:
        raise RuntimeError('Unresolved public GraphQL pagination at '+stamp(a))
    rows={(n['repository']['nameWithOwner'].lower(),n['number']) for n in res['nodes'] if n and n['__typename']=='Issue' and not n['repository']['isPrivate']}
    rest={('/'.join(x['repository_url'].split('/')[-2:]).lower(),x['number']) for x in items}
    if rows!=rest:
        raise RuntimeError('Different visible object sets between REST and GraphQL at '+stamp(a))
    return {'graphql_issue_count':res['issueCount'],'graphql_visible_count':len(rows),'graphql_has_next_page':False,'rest_graphql_visible_ids_equal':True}

def read_window(a,b):
    def split():
        if b-a<=timedelta(seconds=1):
            raise RuntimeError('Unable to enumerate complete single-second search: '+stamp(a))
        mid=a+timedelta(seconds=int((b-a).total_seconds())//2)
        left,ln=read_window(a,mid);right,rn=read_window(mid,b)
        return left+right,ln+rn
    data=get(a,b,1)
    total=data['total_count']
    if data.get('incomplete_results') or total>1000: return split()
    items=data['items']
    for page in range(2,(total+99)//100+1):
        nxt=get(a,b,page)
        if nxt.get('incomplete_results') or nxt['total_count']!=total: return split()
        items.extend(nxt['items'])
    audit={}
    if len(items)!=total or len({x['id'] for x in items})!=total:
        if b-a>timedelta(seconds=1):return split()
        if len({x['id'] for x in items})!=len(items):
            raise RuntimeError('Duplicate issue data at '+stamp(a))
        audit=verify_visible(a,b,items)
    rows=[]
    for x in items:
        dt=day(x['created_at'])
        assert a<=dt<b and 'pull_request' not in x
        url=urlsplit(x['repository_url'])
        assert url.scheme=='https' and url.netloc=='api.github.com'
        m=re.fullmatch(r'/repos/([^/]+/[^/]+)',url.path)
        assert m
        rows.append(dict(repo=m[1],number=x['number'],issue_id=x['id'],created_at=x['created_at']))
    return rows,[dict(start=stamp(a),end_exclusive=stamp(b),total_count=total,incomplete_results=False,enumerated=len(rows),**audit)]
def consolidate(design):
    allrows=[]; completed=[]
    for w in design['windows']:
        record=BASE/'windows'/(w['window_id']+'.json')
        if not record.exists():continue
        d=json.loads(record.read_text())
        completed.append(dict(window_id=w['window_id'],count=len(d['rows']),subqueries=d['subqueries']))
        allrows.extend(dict(**x,window_id=w['window_id'],stratum=w['stratum']) for x in d['rows'])
    repos=sorted({r['repo'] for r in allrows},key=str.casefold)
    assert len({x['issue_id'] for x in allrows})==len(allrows)
    assert len({(x['repo'].lower(),x['number']) for x in allrows})==len(allrows)
    write(BASE/'window_rows.json',allrows)
    write(BASE/'window_candidates.json',repos)
    write(BASE/'window_status.json',dict(bins_completed=len(completed),bins_planned=len(design['windows']),issue_count=len(allrows),repo_count=len(repos),results=completed))
    return len(repos)
def main():
    parser=argparse.ArgumentParser();parser.add_argument('--run',action='store_true');parser.add_argument('--repair-pending',action='store_true');args=parser.parse_args()
    design=draw(); manifest=BASE/'window_manifest.json'
    if manifest.exists():
        if json.loads(manifest.read_text())!=design:raise ValueError('Frozen design differs')
    else:write(manifest,design)
    (BASE/'windows').mkdir(exist_ok=True)
    if not args.run and not args.repair_pending:return
    for w in design['windows']:
        dest=BASE/'windows'/(w['window_id']+'.json')
        if dest.exists():continue
        if args.repair_pending and not dest.with_suffix('.error').exists():continue
        try:
            rows,details=read_window(day(w['start']),day(w['end_exclusive']))
        except RuntimeError as error:
            if not str(error).startswith('Unable to enumerate complete single-second search'): raise
            write(BASE/'windows'/(w['window_id']+'.error'),dict(window=w,error=str(error)))
            print('Pending audit',w['window_id'],error,flush=True)
            continue
        write(dest,dict(window=w,rows=rows,subqueries=details))
        if args.repair_pending:
            print('Repaired',w['window_id'],len(rows),flush=True)
            continue
        n=consolidate(design)
        print(w['window_id'],len(rows),n,flush=True)
    if not args.repair_pending:consolidate(design)
if __name__=='__main__':main()
