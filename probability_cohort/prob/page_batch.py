# 여러 저장소의 IssueConnection 페이지를 한 번에 조회
import json
import queue
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from functools import lru_cache
from bulk_fetch import api, QueryTooLarge

class Pages:
    def __init__(self):
        self.incoming=queue.Queue()
        self.workers=ThreadPoolExecutor(max_workers=2)
        threading.Thread(target=self.dispatch,daemon=True).start()

    def dispatch(self):
        while True:
            jobs=[self.incoming.get()]
            end=time.monotonic()+0.18
            while len(jobs)<8 and end>time.monotonic():
                try:jobs.append(self.incoming.get(timeout=end-time.monotonic()))
                except queue.Empty:break
            self.workers.submit(self.resolve,jobs)

    def resolve(self,jobs):
        try:
            fields=[]
            for idx,(name,cursor,start,_) in enumerate(jobs):
                owner,repo=map(json.dumps,name.split('/',1))
                fields.append(f'r{idx}:repository(owner:{owner},name:{repo}){{databaseId issues(first:100,after:{json.dumps(cursor)},filterBy:{{since:{json.dumps(start)}}},orderBy:{{field:CREATED_AT,direction:DESC}}){{nodes{{number createdAt title body stateReason authorAssociation author{{login __typename}}}} pageInfo{{hasNextPage endCursor}}}}}}')
            result=api(["graphql"],{"query":"{"+" ".join(fields)+"}"},splittable=len(jobs)>1)["data"]
            values=[result[f"r{i}"] for i in range(len(jobs))]
        except QueryTooLarge as exc:
            if len(jobs)>1:
                m=len(jobs)//2
                self.resolve(jobs[:m]);self.resolve(jobs[m:]);return
            for *_,f in jobs:f.set_exception(exc)
        except Exception as exc:
            for *_,f in jobs:f.set_exception(exc)
        else:
            for (*_,f),value in zip(jobs,values):f.set_result(value)

    def get(self,repo,cursor,start):
        f=Future()
        self.incoming.put((repo,cursor,start,f))
        return f.result()

# 작업 풀을 시작하기 전에 결정
_service=None
_init=threading.Lock()
def page(repo,cursor,start):
    global _service
    with _init:
        if _service is None:_service=Pages()
    return _service.get(repo,cursor,start)
