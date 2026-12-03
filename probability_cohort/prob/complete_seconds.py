# 건수 불일치 시 초 단위 전수 조회와 REST 교차 확인
import json,subprocess
from datetime import timedelta
from window_search import BASE,day,stamp,get,write,consolidate

def main():
    design=json.loads((BASE/'window_manifest.json').read_text())
    for w in design['windows']:
        path=BASE/'windows'/(w['window_id']+'.json')
        if path.exists():continue
        t=day(w['start']);end=day(w['end_exclusive'])
        rest=get(t,end,1)
        items={('/'.join(x['repository_url'].split('/')[-2:]).lower(),x['number']):x for x in rest['items']}
        for pg in range(2,(rest['total_count']+99)//100+1):
            r=get(t,end,pg)
            items.update({('/'.join(x['repository_url'].split('/')[-2:]).lower(),x['number']):x for x in r['items']})
        if rest['total_count']>1000:raise ValueError('Needs REST split')
        out={}; details=[]
        for s in range(0,60,15):
            parts=[]
            for j in range(s,s+15):
                sec=stamp(t+timedelta(seconds=j))
                query=json.dumps(f'is:public is:issue created:{sec}..{sec}')
                parts.append(f's{j}:search(type:ISSUE,query:{query},first:100){{issueCount pageInfo{{hasNextPage}} nodes{{__typename ...on Issue{{number createdAt repository{{nameWithOwner isPrivate}}}}}}}}')
            res=subprocess.run(['gh','api','--hostname','github.com','graphql','-f','query={'+' '.join(parts)+'}'],capture_output=True,text=True,check=True)
            data=json.loads(res.stdout)['data']
            for j in range(s,s+15):
                obj=data[f's{j}']; nodes=obj['nodes']; sec=stamp(t+timedelta(seconds=j))
                assert not obj['pageInfo']['hasNextPage']
                for node in nodes:
                    assert node['createdAt']==sec and node['__typename']=='Issue' and not node['repository']['isPrivate']
                    key=(node['repository']['nameWithOwner'].lower(),node['number']); assert key not in out
                    out[key]=node
                details.append(dict(start=sec,end_exclusive=stamp(t+timedelta(seconds=j+1)),total_count=obj['issueCount'],enumerated=len(nodes),incomplete_results=False,source='graphql_exhausted_one_second',graphql_has_next_page=False))
        if set(items)!=set(out):raise RuntimeError(f'Visible IDs disagree: {w["window_id"]}; REST-only {list(set(items)-set(out))[:3]} GraphQL-only {list(set(out)-set(items))[:3]}')
        rows=[dict(repo=n['repository']['nameWithOwner'],number=n['number'],issue_id=items[k]['id'],created_at=n['createdAt']) for k,n in out.items()]
        record=dict(window=w,rows=rows,subqueries=details,visible_id_check=dict(rest_reported=rest['total_count'],rest_incomplete=rest['incomplete_results'],rest_visible=len(items),graphql_visible=len(out),same_ids=True))
        if not path.exists():write(path,record)
        print(w['window_id'],len(rows),flush=True)
    consolidate(design)
if __name__=='__main__':main()
