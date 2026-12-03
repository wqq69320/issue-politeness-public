"""수집 시점까지의 첫 응답 시간을 보완한다."""
import argparse
import collections
import concurrent.futures as cf
import csv
from datetime import datetime
import gzip
import json
from pathlib import Path
import sqlite3
import sys
from sources import ROOT, EXPANSION_ISSUES, PROBABILITY_ISSUES

sys.path.insert(0, str(ROOT / 'expansion'))
from bulk_fetch import api, bot, QueryTooLarge

BASE=Path(__file__).resolve().parent
def stamp(s):
    return datetime.fromisoformat(s.replace("Z","+00:00"))
def result(row,status,h=None):
    return dict(repo_id=row['repo_id'],number=row['number'],ever_complete=int(status in ('known','none')),ever_responded=1 if status=='known' else (0 if status=='none' else None),ever_first_any_hours=h,ever_status=status)
def read():
    merged={}
    csv.field_size_limit(sys.maxsize)
    for path in (EXPANSION_ISSUES, PROBABILITY_ISSUES):
        with gzip.open(path, 'rt', encoding='utf8', newline='') as f:
            for r in csv.DictReader(f):
                key=(r['repo_id'],r['number'])
                merged[key]={k:r[k] for k in ('repo_id','number','repo','issue_id','collected_at','created_at','first_any_complete','first_any_hours','n_comments','n_comments_examined')}
    return list(merged.values())
def fetch_page(jobs,n):
    aliases=[]
    for i,(r,cursor) in enumerate(jobs):
        after=',after:'+json.dumps(cursor) if cursor else ''
        aliases.append(f'i{i}:node(id:{json.dumps(r["issue_id"])})'+'{... on Issue {id number createdAt repository{databaseId} author{login} comments(first:'+str(n)+after+'){pageInfo{hasNextPage endCursor} nodes{createdAt author{__typename login}}}}}')
    try:
        data=api(['graphql'],{'query':'{'+ ' '.join(aliases)+'}'},splittable=len(jobs)>1)['data']
    except QueryTooLarge:
        cut=len(jobs)//2
        return fetch_page(jobs[:cut],n)+fetch_page(jobs[cut:],n)
    return [data.get(f'i{i}') for i in range(len(jobs))]
def resolve(rows):
    final=[]; pending=[(r,None) for r in rows]
    while pending:
        nodes=fetch_page(pending,20 if pending[0][1] is None else 100)
        again=[]
        for (r,cursor),node in zip(pending,nodes):
            if not node or str(node['repository']['databaseId'])!=r['repo_id'] or str(node['number'])!=r['number'] or node['createdAt']!=r['created_at']:
                final.append(result(r,'identity_unavailable'));continue
            user=(node.get('author') or {}).get('login','').casefold()
            if user in ('','ghost'):
                final.append(result(r,'author_unknown'));continue
            conn=node['comments'];done=False
            for c in conn['nodes']:
                t=stamp(c['createdAt'])
                if t>stamp(r['collected_at']):
                    final.append(result(r,'none'));done=True;break
                actor=c['author'] or {}; login=(actor.get('login') or '').casefold()
                if login in ('','ghost'):
                    final.append(result(r,'comment_author_unknown'));done=True;break
                if login==user or bot(actor): continue
                h=(t-stamp(r['created_at'])).total_seconds()/3600
                if h<0: raise ValueError('Invalid comment order')
                if h<=720 and r['first_any_complete'] in ('1','True') and not r['first_any_hours']:
                    final.append(result(r,'snapshot_discrepancy'));done=True;break
                final.append(result(r,'known',h));done=True;break
            if done:continue
            if conn['pageInfo']['hasNextPage']:
                end=conn['pageInfo']['endCursor']
                if not end or cursor==end:raise ValueError('Nonadvancing comment cursor')
                again.append((r,end))
            else:final.append(result(r,'none'))
        pending=again
    return final
def run(out):
    all_rows=read(); db=sqlite3.connect(out.parent/'ever_cache.sqlite')
    db.execute('CREATE TABLE IF NOT EXISTS history (rid TEXT, n TEXT, record TEXT, PRIMARY KEY(rid,n))')
    known={(rid,n):json.loads(s) for rid,n,s in db.execute('select rid,n,record from history')}
    needing=[]
    for r in all_rows:
        k=(r['repo_id'],r['number'])
        if k in known:continue
        verified=r['first_any_complete'] in ('1','True')
        if verified and r['first_any_hours']:
            known[k]=result(r,'known',float(r['first_any_hours']))
        elif verified and r['n_comments']==r['n_comments_examined']:
            known[k]=result(r,'none')
        else:needing.append(r)
    print('Additional comment histories',len(needing),'of',len(all_rows),flush=True)
    with cf.ThreadPoolExecutor(max_workers=4) as pool:
        futures=[pool.submit(resolve,needing[i:i+25]) for i in range(0,len(needing),25)]
        for fut in cf.as_completed(futures):
            items=fut.result()
            with db:
                for item in items:
                    k=(item['repo_id'],item['number']);known[k]=item;db.execute('insert or replace into history values(?,?,?)',(*k,json.dumps(item)))
    assert len(known)==len(all_rows)
    with gzip.open(out,'wt',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(next(iter(known.values()))));w.writeheader()
        for r in all_rows:w.writerow(known[(r['repo_id'],r['number'])])
    stats=collections.Counter(r['ever_status'] for r in known.values())
    extra=sum(1 for r in known.values() if (r['ever_first_any_hours'] or 0)>720)
    print('Completed',stats,'additional late replies',extra,flush=True)
    (out.parent/'results'/'response_validation.json').write_text(json.dumps(dict(unique=len(all_rows),requeried=db.execute('select count(*) from history').fetchone()[0],late_replies=extra,dispositions=stats),indent=2))
if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=BASE/'responses.csv.gz')
    run(parser.parse_args().out)
