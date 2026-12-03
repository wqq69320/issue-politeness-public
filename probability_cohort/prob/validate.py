# API 재조회 없이 선정 목록과 공개 표본 대조
import collections
import csv
import gzip
import hashlib
import json
import math
import sys
from pathlib import Path

P=Path(__file__).resolve().parent
sys.path.insert(0,str(P.parent))
from osi_supplement import osi_license
from weights import occupied_minutes, inclusion
from screen import DEFAULT_SEED
from allocation import allocate
from estimates import project_design

def js(path):return json.loads(path.read_text())
def key(seed,i):return hashlib.sha256(f"{seed}:{i}".encode()).digest()

def verify_project_draw(roster,sel,eligible_ids,design,folder):
    # 적격 ID에서 초기 추첨과 최종 전수 목록을 각각 복원
    E=len(eligible_ids)
    assert E and len(set(eligible_ids))==E
    roster_ids=[int(r["repo_id"]) for r in roster]
    assert len(roster_ids)==E and set(roster_ids)==set(eligible_ids)
    chosen_ids=[int(r["repo_id"]) for r in sel]
    assert len(set(chosen_ids))==len(sel)
    project_design(sel)
    original_target=int(design.get("initial_phase3_target",80))
    if {r.get("phase3_design") for r in sel}!={"census_certified"}:
        original,_=allocate([dict(r) for r in roster],original_target,design["phase3_seed"])
        assert [r["repo_id"] for r in original]==chosen_ids
        return dict(phase3_design="original_project_sample",initial_draw_projects=len(original))

    assert set(chosen_ids)==set(eligible_ids) and len(sel)==E
    final={r["repo_id"]:r for r in sel}
    for r in roster+sel:
        assert r["phase3_design"]=="census_certified" and r["q3"]==1
        assert r["phase3_draw_h"]==r["phase3_frame_h"]==r["phase3_universe"]==E
        assert r["phase3_stratum"]=="census"
        assert r["q2"]==final[r["repo_id"]]["q2"] and math.isclose(r["pi_window"],final[r["repo_id"]]["pi_window"])
    assert all(r["selected"] for r in roster)
    initial=js(folder/"initial_selected_80.json")
    initial_roster=js(folder/"initial_draw_roster.json")
    assert (folder/"initial_sampling_frozen_at.txt").read_text().strip()
    expected,expected_roster=allocate([dict(r) for r in roster],original_target,design["phase3_seed"])
    assert [r["repo_id"] for r in initial]==[r["repo_id"] for r in expected]
    assert len(initial)==min(E,original_target)
    by_id={r["repo_id"]:r for r in expected_roster}
    assert len(initial_roster)==E and {r["repo_id"] for r in initial_roster}==set(by_id)
    for item in initial_roster+initial:
        computed=by_id[item["repo_id"]]
        for field in ("q3","phase3_stratum","phase3_draw_h","phase3_frame_h","q2","pi_window"):
            assert item[field]==computed[field],(item["repo_id"],field)
        if "selected" in item and isinstance(item["selected"],bool):
            assert item["selected"]==computed["selected"]
    project_design(initial)
    preserved=0
    for before in initial:
        after=final[before["repo_id"]]
        assert before["N_eligible"]==after["N_eligible"]
        assert before["selected"]==after["selected"],(before["repo_id"],"initial issue draw changed")
        assert before["pi_issue_given_repo"]==after["pi_issue_given_repo"]
        assert math.isclose(before["repo_weight"]*before["q3"],after["repo_weight"])
        assert math.isclose(before["issue_weight"]*before["q3"],after["issue_weight"])
        preserved+=len(before["selected"])
    return dict(phase3_design="census_certified",certified_project_census=True,initial_draw_projects=len(initial),
                initial_draw_issue_ids_preserved=preserved,additional_projects_after_initial_draw=E-len(initial))


def run(prior_file=None):
    design=js(P/"design.json");sel=js(P/"selected_projects.json");draw=js(P/"phase2.json"); decisions=js(P/"scope_decisions.json")
    meta=js(P/"public_metadata.json"); visible={v['databaseId']:v for v in meta.values() if v and not v['isPrivate']}
    eligible_ids=[]; ledger=[]; reviews=[]
    for rid,v in visible.items():
        n=v['issues']['totalCount']
        q=.75 if n<=500 else .50 if n<=3000 else .30 if n<=15000 else .12
        expected=n>=18 and int.from_bytes(key(design['phase2_seed'],rid),'big')<int(q*2**256)
        info=draw.get(v['nameWithOwner']);assert expected==(info is not None),(rid,"phase2")
        if not info:continue
        assert info["q"]==q and info["lifetime_count"]==n,(rid,"phase2 stored weight")
        check=js(P/"checks"/f"{rid}.json")
        scope=decisions.get(str(rid),{})
        assert scope,(rid,"purpose not reviewed")
        good=check['status']=='eligible' and not scope['exclude']
        if good:eligible_ids.append(rid)
        if check['status']=='review' and not scope['exclude']:reviews.append(rid)
        ledger.append(dict(repo_id=rid,repo=v['nameWithOwner'],q2=q,status=check['status'],reason=check.get('reason'),license_spdx=check.get('license_spdx'),scope_exclude=scope['exclude'],eligible_for_final_draw=good))
    roster=js(P/"selection_roster.json")
    design_audit=verify_project_draw(roster,sel,eligible_ids,design,P)
    by_id={r['repo_id']:r for r in sel}
    keys=set();node_ids=set();stats=collections.Counter();repo_observed=collections.Counter()
    csv.field_size_limit(sys.maxsize)
    with gzip.open(P/'issue_sample.csv.gz','rt',encoding='utf-8') as f:
        for r in csv.DictReader(f):
            rid=int(r['repo_id']);num=int(r['number'])
            assert (rid,num) not in keys
            keys.add((rid,num))
            if r['fetch_status']=='ok':
                assert r['issue_id'] not in node_ids
                node_ids.add(r['issue_id'])
                assert float(r['observed_hours'])>=720 and r['author_is_bot']=='False' and r['author_known']=='True'
                assert r['author_association'] not in {'OWNER','MEMBER','COLLABORATOR'}
                for h,max_t in [('resp_24h',24),('resp_7d',168),('resp_30d',720)]:
                    v=r[h]
                    if r['first_any_complete']=='True':
                        assert int(v)==int(bool(r['first_any_hours']) and float(r['first_any_hours'])<=max_t)
                    else:assert v==''
            for field in ("q2","q3","pi_window","pi_issue_given_repo","issue_weight","repo_weight"):
                assert math.isclose(float(r[field]),by_id[rid][field]),(rid,num,field)
            assert r['repo']==by_id[rid]['repo'] and osi_license(r['license_spdx'])
            stats['sampled']+=1;stats['content_fetched']+=r['fetch_status']=='ok';stats['resp7_known']+=r['resp_7d']!='';stats['resp7_yes']+=r['resp_7d']=='1'
            repo_observed[rid]+=1
    for r in sel:
        rid=r['repo_id'];p=P/'screen-cache-v1'/str(rid)/'inventory.json';frame=js(p)
        assert frame['complete'] and len(set(a[0] for a in frame['rows']))==len(frame['rows'])
        assert all('2025-01-01'<=a[1]<'2026-10-28' for a in frame['rows'])
        elig=[a for a in frame['rows'] if not a[2]];assert len(elig)==r['N_eligible']
        assert sum(c>=3 for c in r['quarter_counts'].values())>=6
        draws=sorted(elig,key=lambda v:hashlib.sha256(f"{DEFAULT_SEED}:{rid}:{v[0]}".encode()).digest())[:100]
        assert repo_observed[rid]==len(draws)
        assert all((rid,num) in keys for num,date,reason in draws)
        assert math.isclose(inclusion(occupied_minutes([{'created_at':a[1]} for a in frame['rows']])),r['pi_window'])
        assert math.isclose(r['q2'],draw[r['repo']]['q'])
        assert math.isclose(r['q3'],r['phase3_draw_h']/r['phase3_frame_h'])
        assert math.isclose(r['issue_weight'],1/(r['pi_window']*r['q2']*r['q3']*(len(draws)/len(elig))))
    report=dict(verified=True,projects=len(sel),phase2_candidates=len(draw),eligible_before_final_draw=len(eligible_ids),
        unresolved_nonexcluded=len(reviews),window_bins=js(P/'window_status.json')['bins_completed'],**design_audit,**stats,
        per_project_draw_min=min(repo_observed.values()),per_project_draw_max=max(repo_observed.values()),
        selected_forks=sum(bool(r['metadata']['isFork']) for r in sel),selected_archived=sum(bool(r['metadata']['isArchived']) for r in sel),
        sha256=hashlib.sha256((P/'issue_sample.csv.gz').read_bytes()).hexdigest())
    prior=Path(prior_file) if prior_file else P.parent.parent/'expansion'/'result'/'projects.csv'
    if prior.exists():
        with prior.open() as f:prior_ids={int(r['repo_id']) for r in csv.DictReader(f)}
        report['overlap_previous_57']=sum(r['repo_id'] in prior_ids for r in sel)
    prior_csv=prior.with_name("issues_10000.csv.gz")
    if prior_csv.exists():
        with gzip.open(prior_csv,"rt",encoding="utf-8") as f:
            old={(int(r["repo_id"]),int(r["number"])) for r in csv.DictReader(f)}
        report["overlap_previous_10000_issues"]=len(old & keys)
    report['overlap_original_four']=[r['repo'] for r in sel if r['repo'].lower() in {'denoland/deno','golang/go','ollama/ollama','open-webui/open-webui'}]
    (P/'validation.json').write_text(json.dumps(report,indent=2))
    (P/'screen_ledger.json').write_text(json.dumps(ledger,ensure_ascii=False,indent=1))
    print(json.dumps(report,ensure_ascii=False))
if __name__=='__main__':run()
