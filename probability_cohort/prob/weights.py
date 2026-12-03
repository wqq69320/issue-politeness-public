"""이슈가 개설된 분을 기준으로 저장소가 추출될 확률을 계산한다."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import lru_cache
from hashlib import sha256
import json
import math
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
WORK = HERE.parent
sys.path.insert(0,str(WORK))
from bulk_fetch import api
from live_frame import _write, ROOT as STANDARD

START = "2025-01-01T00:00:00Z"
END = "2026-10-28T00:00:00Z"
LIMITS = ("2025-01-01", "2025-04-01", "2025-07-01", "2025-10-01",
          "2026-01-01", "2026-04-01", "2026-07-01", "2026-10-01", "2026-10-28")
DRAWS = (8,8,8,8,8,8,8,2)
NAMES = ("2025Q1","2025Q2","2025Q3","2025Q4","2026Q1","2026Q2","2026Q3","2026Oct")
EDGES = [int(datetime.fromisoformat(d).replace(tzinfo=timezone.utc).timestamp())//60 for d in LIMITS]
MINUTES = [b-a for a,b in zip(EDGES[:-1],EDGES[1:])]
QUERY = """query($owner:String!,$name:String!,$cursor:String,$since:DateTime!){
   repository(owner:$owner,name:$name){databaseId isPrivate nameWithOwner
     issues(first:100,after:$cursor,filterBy:{since:$since},orderBy:{field:CREATED_AT,direction:DESC}){
       nodes{number createdAt} pageInfo{hasNextPage endCursor}}}}"""


def minute(s):
    return int(datetime.fromisoformat(s.replace("Z","+00:00")).timestamp())//60


def occupied_minutes(rows):
    sets = [set() for _ in NAMES]
    for row in rows:
        t = minute(row.get("created_at") or row["createdAt"])
        ix = next((i for i in range(len(NAMES)) if EDGES[i] <= t < EDGES[i+1]), None)
        if ix is None:
            raise ValueError("Frame row outside the design period")
        sets[ix].add(t)
    return sets


@lru_cache(maxsize=4096)
def log_miss(B, k, m):
    # 비복원 추출의 log(C(B-k,m)/C(B,m)), -inf 허용
    if not 0<=k<=B or not 0<=m<=B:
        raise ValueError("Invalid population, occupancy or draw count")
    if B-k < m:
        return -math.inf
    return math.fsum(math.log1p(-k/(B-t)) for t in range(m))


def miss_log(occupied, draws=DRAWS, populations=MINUTES):
    return sum(log_miss(B,len(s),m) for B,s,m in zip(populations,occupied,draws,strict=True))


def inclusion(occupied, draws=DRAWS, populations=MINUTES):
    return -math.expm1(miss_log(occupied,draws,populations))


def joint_inclusion(left,right,draws=DRAWS,populations=MINUTES):
    # 두 저장소 이슈가 열린 분의 합집합으로 공동 포함확률 계산
    return math.fsum((inclusion(left,draws,populations),inclusion(right,draws,populations),
                      -inclusion([x|y for x,y in zip(left,right,strict=True)],draws,populations)))


def ratio_with_se(y,x,occupied,draws=DRAWS,populations=MINUTES):
    # 저장소별 모집단 합계를 안다고 가정한 1단계 Hájek 비율의 Taylor 표준오차
    # 저장소 기준 x=1, 이슈 기준 x=적격 이슈 수
    # 저장소 내부 이슈 표집의 불확실성은 제외
    pi=[inclusion(o,draws,populations) for o in occupied]
    if not pi or min(pi)<=0:
        raise ValueError("Need nonempty occupied samples")
    tx=math.fsum(v/p for v,p in zip(x,pi,strict=True))
    theta=math.fsum(v/p for v,p in zip(y,pi,strict=True))/tx
    residual=[(v-theta*z)/p for v,z,p in zip(y,x,pi,strict=True)]
    # 선형화한 잔차 총합의 HT 분산 추정량
    acc=[]
    for i,a in enumerate(occupied):
        acc.append((1-pi[i])*residual[i]**2)
        for j,b in enumerate(occupied[:i]):
            p2=joint_inclusion(a,b,draws,populations)
            if p2<=0:
                raise ValueError("Unidentifiable variance: joint inclusion is zero")
            acc.append(2*(1-pi[i]*pi[j]/p2)*residual[i]*residual[j])
    variance=math.fsum(acc)/tx**2
    return dict(estimate=theta,linearized_variance=variance,
                first_stage_se=math.sqrt(variance) if variance>=0 else None,
                weight_effective_n=sum(1/p for p in pi)**2/sum(1/p**2 for p in pi))


def _from_file(path,repo):
    info=json.loads(path.read_text())
    if (info["start"],info["end_exclusive"])!=(START,END) or info["repo"].casefold()!=repo.casefold():
        raise ValueError(f"Incompatible cache: {path}")
    rows=info["issues"]
    if len(set(r['number'] for r in rows))!=len(rows) or any(not START<=r['created_at']<END for r in rows):
        raise ValueError(f"Duplicate numbers or out-of-window dates: {path}")
    return rows


def timestamps(repo, screen_frame=None):
    # 전체 목록 캐시 우선 사용, 없으면 IssueConnection 조회
    if screen_frame:
        data=json.loads(Path(screen_frame).read_text())
        if not data.get("complete") or data["repo"].casefold()!=repo.casefold():
            raise ValueError(f"Incomplete or misidentified eligibility inventory: {screen_frame}")
        rows=[dict(number=n,created_at=t) for n,t,_ in data["rows"]]
        if len({r["number"] for r in rows})!=len(rows) or any(not START<=r["created_at"]<END for r in rows):
            raise ValueError("Invalid issue identities or date range in eligibility inventory")
        return rows,"complete_screen_inventory"
    key=sha256(repo.lower().encode()).hexdigest()
    standard=STANDARD/(repo.replace("/","__")+"-"+key[:12])/"frame.json"
    large=WORK/"large-frames"/"eligible-v1"/key[:16]/"frame.json"
    base=HERE/"inventory"/key
    final=base/"frame.json"
    for p in (standard,large,final):
        if p.exists():
            return _from_file(p,repo), str(p.parent.name)
    cursor=prior=repo_id=None
    rows={}
    owner,name=repo.split("/")
    for page_num in range(1,1000001):
        path=base/f"page-{page_num:06}.json"
        if path.exists():
            page=json.loads(path.read_text())
            if page["input_cursor"]!=cursor:
                raise ValueError("Saved inventory cursor chain changed")
        else:
            args=dict(owner=owner,name=name,cursor=cursor,since=START)
            data=api(["graphql"],{"query":QUERY,"variables":args})["data"]["repository"]
            if not data or data["isPrivate"] or data["nameWithOwner"].casefold()!=repo.casefold():
                raise RuntimeError(f"Unavailable, private or renamed repository: {repo}")
            page=dict(input_cursor=cursor,id=data["databaseId"],**data["issues"])
            _write(path,page)
        if repo_id is not None and repo_id!=page['id']:
            raise ValueError("Repository identity changed")
        repo_id=page['id']
        stop=False
        for node in page["nodes"]:
            date=node["createdAt"]
            if prior is not None and date>prior:
                raise ValueError("Issue order changed")
            prior=date
            if date<START:
                stop=True
            elif date<END:
                if node['number'] in rows:
                    raise ValueError("Duplicate issue in inventory")
                rows[node['number']]=dict(number=node["number"],created_at=date)
        info=page["pageInfo"]
        if stop or not info["hasNextPage"]:
            break
        if not page["nodes"] or not info["endCursor"] or cursor==info["endCursor"]:
            raise ValueError("Cursor stopped advancing")
        cursor=info["endCursor"]
    else:
        raise RuntimeError("Inventory exceeded maximum page count")
    records=list(rows.values())
    _write(final,dict(repo=repo,start=START,end_exclusive=END,repo_id=repo_id,issues=records))
    return records,"official_lightweight"


def weight(repo,screen_frame=None,discovery=None):
    rows,source=timestamps(repo,screen_frame)
    sets=occupied_minutes(rows)
    p=inclusion(sets)
    result=dict(repo=repo,full_frame_count=len(rows),occupied_by_stratum=dict(zip(NAMES,map(len,sets))),
                inclusion_probability=p,project_weight=1/p if p else None,source=source)
    if discovery:
        drawn,by_repo=discovery
        result["search_audit"]=compare_discovery(rows,by_repo.get(repo.casefold(),[]),drawn)
    return result


def compare_discovery(rows, matching_hits, sampled_minutes):
    # 이름 변경을 반영한 검색 결과와 추출한 UTC 분 전체 대조
    # 검색 결과가 없는 분도 확인
    drawn=set(sampled_minutes)
    def keys(records):
        return {(int(r["number"]),r.get("created_at") or r["createdAt"]) for r in records}
    expect={key for key in keys(rows) if minute(key[1]) in drawn}
    actual=keys(matching_hits)
    return dict(expected=len(expect),discovered=len(actual),missing=sorted(expect-actual),unexpected=sorted(actual-expect))


def discovery_inputs(folder):
    manifest=json.loads((folder/"window_manifest.json").read_text())
    if [(s["stratum"],s["drawn_minutes"],s["total_minutes"]) for s in manifest["strata"]]!=list(zip(NAMES,DRAWS,MINUTES)):
        raise ValueError("Probability routine uses different strata or draws from the manifest")
    windows={r["window_id"]:minute(r["start"]) for r in manifest["windows"]}
    status=json.loads((folder/"window_status.json").read_text())
    completed={r["window_id"] for r in status["results"]}
    if len(windows)!=sum(DRAWS) or len(set(windows.values()))!=sum(DRAWS) or completed!=set(windows):
        raise ValueError("Need every planned search minute completed before final audit")
    by_repo={}
    for r in json.loads((folder/"window_rows.json").read_text()):
        if windows[r["window_id"]]!=minute(r["created_at"]):
            raise ValueError("Discovered an issue outside its attributed sample minute")
        by_repo.setdefault(r["repo"].casefold(),[]).append(r)
    return set(windows.values()),by_repo


def multistage_ratio(y,x,occupied,*,conditional_pi,conditional_pair,within_variance,independent_screen_pi=None,draws=DRAWS,populations=MINUTES):
    # 1단계 시간대·2단계 프로젝트·3단계 이슈 추출을 반영한 Taylor 분산
    # x, y는 프로젝트별 분모·분자의 불편추정량
    # 프로젝트 포함확률은 1단계에서 발견된 후보군 기준
    b=[1.]*len(occupied) if independent_screen_pi is None else list(independent_screen_pi)
    # 독립 베르누이 추출 확률을 1단계의 단독·공동 포함확률에 반영
    pi=[inclusion(o,draws,populations)*v for o,v in zip(occupied,b,strict=True)]
    q=list(conditional_pi)
    weights=[1/(p*c) for p,c in zip(pi,q,strict=True)]
    tx=math.fsum(z*w for z,w in zip(x,weights,strict=True))
    point=math.fsum(v*w for v,w in zip(y,weights,strict=True))/tx
    e=[v-point*z for v,z in zip(y,x,strict=True)]
    stages=[[],[],[]]
    for i,occ in enumerate(occupied):
        stages[2].append(within_variance(i,point)*weights[i])
        for j in range(i+1):
            same=i==j
            p2=pi[i] if same else joint_inclusion(occ,occupied[j],draws,populations)*b[i]*b[j]
            q2=q[i] if same else conditional_pair(i,j)
            if p2<=0 or q2<=0:
                raise ValueError("Nonpositive pair probability; an unbiased design variance estimator is unavailable")
            factor=(1 if same else 2)*e[i]*e[j]
            stages[0].append(factor*(1-pi[i]*pi[j]/p2)/(pi[i]*pi[j]*q2))
            stages[1].append(factor*(1-q[i]*q[j]/q2)*weights[i]*weights[j])
    components=[math.fsum(values)/(tx*tx) for values in stages]
    variance=math.fsum(components)
    return dict(estimate=point,linearized_variance=variance,
                se=math.sqrt(variance) if variance>=0 else None,
                variance_terms=components,effective_project_count=sum(weights)**2/sum(v*v for v in weights))


def srs_total_variance(population,observations):
    # 저장소 내부 비복원 추출 후 확장한 잔차 총합의 분산
    n=len(observations)
    if not 0<n<=population:
        raise ValueError("Invalid within-project sample")
    if n==population:
        return 0.
    if n<2:
        raise ValueError("Cannot estimate noncensus within-project variance from one issue")
    mean=math.fsum(observations)/n
    s2=math.fsum((v-mean)**2 for v in observations)/(n-1)
    return population**2*(1-n/population)*s2/n


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repos",required=True,type=Path)
    parser.add_argument("--out",required=True,type=Path)
    parser.add_argument("--workers",type=int,default=2)
    parser.add_argument("--search-dir",type=Path,help="Contains complete window manifest, status and discovery rows for coverage audit")
    opt=parser.parse_args()
    data=json.loads(opt.repos.read_text())
    requests={r if isinstance(r,str) else r["repo"]:None if isinstance(r,str) else r.get("frame_path") for r in data}
    discovery=discovery_inputs(opt.search_dir) if opt.search_dir else None
    weights=[]
    with ThreadPoolExecutor(max_workers=opt.workers) as pool:
        for result in pool.map(lambda item:weight(*item,discovery=discovery),requests.items()):
            weights.append(result)
            print(result["repo"],result["full_frame_count"],result["inclusion_probability"],flush=True)
    _write(opt.out,dict(window=[START,END],draws=dict(zip(NAMES,DRAWS)),minute_population=dict(zip(NAMES,MINUTES)),projects=weights))


if __name__=="__main__":
    main()
