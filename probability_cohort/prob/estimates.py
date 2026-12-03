"""표집 가중치로 7일 내 첫 응답률을 추정한다."""
import argparse
from collections import defaultdict
import csv
import gzip
import json
import math
import sys
from pathlib import Path

import weights as w


def binary(x):
    if x is None or str(x).strip().lower() in ("","none","na","nan","null"):
        return None
    text=str(x).strip().lower()
    if text in ("1","true","yes","1.0"):
        return 1
    if text in ("0","false","no","0.0"):
        return 0
    raise ValueError(f"Unexpected binary value {x!r}")


def ess(weights):
    return math.fsum(weights)**2/math.fsum(v*v for v in weights)


def same_joint_srs(m,E):
    if m==E:
        return 1.
    if m<2:
        raise ValueError("Single noncensus project draw cannot identify the SRS variance")
    return m*(m-1)/(E*(E-1))


def project_design(projects):
    # 확정된 프로젝트 목록 기준으로 조건부 설계 복원
    m=len(projects)
    if not m:
        raise ValueError("No selected projects")
    flags={row.get("phase3_design") for row in projects}
    if len(flags)!=1:
        raise ValueError("Mixed phase-3 design labels")
    census=flags=={"census_certified"}
    has_strata=["phase3_stratum" in row for row in projects]
    if any(has_strata) and not all(has_strata):
        raise ValueError("Mixed phase-3 selection designs")
    label=[]
    qs=[]
    strata={}
    universes=set()
    for row in projects:
        q=float(row["q3"])
        if census and (q!=1 or row.get("phase3_universe")!=m or
                       row.get("phase3_frame_h")!=m or row.get("phase3_draw_h")!=m or
                       row.get("phase3_stratum")!="census"):
            raise ValueError("Census requires every certified project in a single complete stratum with q3=1")
        if not 0<q<=1:
            raise ValueError("Invalid conditional project inclusion probability")
        if all(has_strata):
            h=str(row["phase3_stratum"])
            nh=int(row["phase3_draw_h"])
            Nh=int(row["phase3_frame_h"])
            E=int(row["phase3_universe"])
        else:
            h="all"
            nh=m
            E=Nh=round(m/q)
        if not 0<nh<=Nh or not math.isclose(nh/Nh,q,rel_tol=1e-9):
            raise ValueError("Conditional q3 disagrees with project stratum size")
        if nh<min(3,Nh) and all(has_strata):
            raise ValueError("Noncensus stratum below design floor")
        if h in strata and strata[h]!=(nh,Nh):
            raise ValueError("Inconsistent project draw data within one stratum")
        label.append(h)
        qs.append(q)
        strata[h]=(nh,Nh)
        universes.add(E)
    if len(universes)!=1:
        raise ValueError("Inconsistent total certified phase-3 frame count")
    E=universes.pop()
    if sum(v[1] for v in strata.values())!=E or m!=(E if census else min(E,80)):
        raise ValueError("Conditional strata do not exhaust the certified frame or target")
    if any(label.count(h)!=nh for h,(nh,Nh) in strata.items()):
        raise ValueError("Realized sample does not match phase-3 assignments")
    def pair(i,j):
        if label[i]!=label[j]:
            return qs[i]*qs[j]
        return same_joint_srs(*strata[label[i]])
    detail={h:dict(drawn=nh,frame=Nh,q3=nh/Nh) for h,(nh,Nh) in strata.items()}
    return qs,pair,E,detail


def ratio(totals, occupied, q2, conditional_q, conditional_pair):
    y=[t["y"] for t in totals]
    x=[t["x"] for t in totals]
    if not any(x):
        return dict(estimate=None,se=None,reason="No known outcomes")
    def within(i,theta):
        cell=totals[i]
        if cell['population']==cell['n']:
            return 0.
        # 이진 셀 잔차의 1·2차 모멘트로 비복원 추출 분산 계산
        n=cell['n']
        sum_u=cell['sample_y']-theta*cell['sample_x']
        sum_u2=cell['sum_y2']-2*theta*cell['sum_yx']+theta*theta*cell['sum_x2']
        if n<2:
            raise ValueError("Variance unidentified from one observation in a noncensus project")
        sample_var=max(0.,sum_u2-sum_u**2/n)/(n-1)
        N=cell['population']
        return N*N*(1-n/N)*sample_var/n
    result=w.multistage_ratio(y,x,occupied,conditional_pi=conditional_q,
                  conditional_pair=conditional_pair,within_variance=within,
                  independent_screen_pi=q2)
    result.pop('effective_project_count')
    if result['se'] is not None:
        result['approx_95_wald_unbounded']=[result['estimate']-1.96*result['se'],result['estimate']+1.96*result['se']]
    return result


def moments(values,N,project_balanced,kind):
    n=len(values)
    known=sum(v is not None for v in values)
    hits=sum(v for v in values if v is not None)
    divisor=N if project_balanced else 1
    sy=hits+(n-known if kind=="upper" else 0)
    sx=known if kind=="known" else n
    # 이진 지표 y ≤ x, 프로젝트 평균에는 1/N 적용
    return dict(y=N/n*sy/divisor,x=N/n*sx/divisor,sample_y=sy/divisor,sample_x=sx/divisor,
                sum_y2=sy/divisor**2,sum_yx=sy/divisor**2,sum_x2=sx/divisor**2,population=N,n=n)


def calculate(projects,issues_csv,design_dir):
    by_repo=defaultdict(dict)
    csv.field_size_limit(sys.maxsize)
    open_csv=gzip.open if issues_csv.suffix==".gz" else open
    with open_csv(issues_csv,"rt",encoding="utf-8",newline="") as f:
        for r in csv.DictReader(f):
            name=r["repo"].casefold()
            number=int(r["number"])
            if number in by_repo[name]:
                raise ValueError(f"Duplicate draw: {name}#{number}")
            known=binary(r["first_any_complete"])
            hit=binary(r["resp_7d"])
            if bool(known) != (hit is not None):
                raise ValueError(f"First-human verification and 7-day outcome disagree: {name}#{number}")
            by_repo[name][number]=hit
    names=[r["repo"].casefold() for r in projects]
    if not names or len(names)!=len(set(names)) or set(names)!=set(by_repo):
        raise ValueError("Project list must uniquely match the issue sample")
    m=len(projects)
    occ=[]
    q2=[]
    Nlist=[]
    results=[]
    weights_project=[]
    conditional_q,conditional_pair,E,phase3=project_design(projects)
    samples=[]
    for row in projects:
        name=row["repo"].casefold()
        values=by_repo[name]
        N=int(row["N_eligible"])
        q3=float(row["q3"])
        if len(values)!=min(100,N):
            raise ValueError("Issue sample size conflicts with frozen design: "+name)
        if 'selected' in row and {int(x['number']) for x in row['selected']}!=set(values):
            raise ValueError("Sample contains different issue numbers than project draw: "+name)
        location=Path(row.get("frame_path") or "")
        if not location.is_file():
            location=design_dir/"screen-cache-v1"/str(row["repo_id"])/"inventory.json"
        full,_=w.timestamps(row["repo"],location)
        occ_i=w.occupied_minutes(full)
        pi=w.inclusion(occ_i)
        if not math.isclose(pi,float(row["pi_window"]),rel_tol=1e-9,abs_tol=1e-14):
            raise ValueError("Window probability disagrees with official inventory: "+name)
        qi=float(row['q2'])
        if not 0<qi<=1:
            raise ValueError("Invalid project thinning probability")
        known=sum(v is not None for v in values.values())
        results.append(dict(repo=row["repo"],eligible=N,drawn=len(values),known=known,
                            unknown=len(values)-known,responded_7d=sum(v or 0 for v in values.values())))
        Nlist.append(N)
        weights_project.append(1/(pi*qi*q3))
        samples.append(list(values.values()))
        q2.append(qi)
        occ.append(occ_i)
    response={}
    for key,balanced in (("equal_project",True),("equal_issue",False)):
        estimators={}
        for method in ("known","lower","upper"):
            totals=[moments(sample,N,balanced,method) for sample,N in zip(samples,Nlist)]
            estimators[method]=ratio(totals,occ,q2,conditional_q,conditional_pair)
        final_weight=[p*(1 if balanced else N) for p,N in zip(weights_project,Nlist)]
        issue_weights=[p/len(values) for p,values in zip(final_weight,samples) for _ in values]
        estimators.update(kish_project_effective_n=ess(final_weight),kish_issue_effective_n=ess(issue_weights),
                          largest_project_weight_share=max(final_weight)/math.fsum(final_weight))
        response[key]=estimators
    return dict(phase3_design=projects[0].get("phase3_design") or "original_project_sample",drawn_projects=m,certified_phase3_frame=E,phase3_strata=phase3,sample_issues=sum(map(len,samples)),
                unknown_outcomes=sum(row["unknown"] for row in results),responded_7d=sum(row["responded_7d"] for row in results),
                weighting_assumptions="Complete global issue search for public projects at snapshot; fixed lifetime covariate and independent design seeds; all eligible projects certified; estimates conditional on unresolved coverage and licenses.",
                uncertainty="Taylor-linearized design SE. Variance terms in order: minute draw plus Bernoulli screen, conditional within-stratum SRS of eligible projects, within-project SRS of issues. Wald approximations may be poor at low effective project count. Bounds concern missing outcomes and are separate from sampling uncertainty.",
                results=response,per_project_counts=results)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--projects",type=Path,required=True)
    p.add_argument("--issues",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--design-dir",type=Path,default=Path(__file__).resolve().parent)
    opt=p.parse_args()
    summary=calculate(json.loads(opt.projects.read_text()),opt.issues,opt.design_dir)
    opt.out.write_text(json.dumps(summary,indent=2,ensure_ascii=False)+"\n")
    print(f"Estimated response rates across {summary['drawn_projects']} projects and {summary['sample_issues']} sampled issues.")


if __name__=="__main__":
    main()
