# 앞 단계 가중치의 5개 층에서 결과를 보지 않고 단순무작위 추출
import hashlib
import math

def priority(seed,rid):
    return hashlib.sha256(f"{seed}:{rid}".encode()).digest()

def allocate(rows, target, seed):
    if not rows:
        raise ValueError("No eligible projects")
    ordered=sorted(rows,key=lambda r:(1/(r["q2"]*r["pi_window"]),r["repo_id"]))
    H=min(5,len(rows))
    groups=[ordered[h*len(rows)//H:(h+1)*len(rows)//H] for h in range(H)]
    counts=[min(3,len(g)) for g in groups]
    masses=[math.fsum(1/(r["q2"]*r["pi_window"]) for r in g) for g in groups]
    goal=min(target,len(rows))
    if sum(counts)>goal:raise ValueError("Project target too small for design floors")
    while sum(counts)<goal:
        # 프로젝트 한 곳 추가 시 가정한 분산이 가장 많이 줄어드는 층
        h=max((i for i,g in enumerate(groups) if counts[i]<len(g)),
              key=lambda i:masses[i]**2/(counts[i]*(counts[i]+1)))
        counts[h]+=1
    selected=[]; roster=[]
    for h,group in enumerate(groups):
        ranked=sorted(group,key=lambda r:priority(seed,r["repo_id"]))
        for k,r in enumerate(ranked):
            r.update(phase3_stratum=h+1,phase3_frame_h=len(group),phase3_draw_h=counts[h],
                     phase3_universe=len(rows),q3=counts[h]/len(group))
            roster.append(dict(repo=r["repo"],repo_id=r["repo_id"],q2=r["q2"],pi_window=r["pi_window"],
                               q3=r["q3"],phase3_stratum=h+1,phase3_frame_h=len(group),
                               phase3_draw_h=counts[h],selected=k<counts[h]))
            if k<counts[h]:selected.append(r)
    return selected,roster
