# 라이선스 미확정 프로젝트의 포함 여부에 따른 민감도
from collections import Counter
import json
from pathlib import Path
from weights import occupied_minutes,inclusion
P=Path(__file__).resolve().parent
def read(name):return json.loads((P/name).read_text())
def run():
    eligible=read('selection_roster.json'); phase=read('phase2.json'); scopes=read('scope_decisions.json')
    by_id={v['repo_id']:v for v in phase.values()}
    licensed_total=sum(1/(r['q2']*r['pi_window']) for r in eligible)
    stats=Counter(); possible_mass=0.;all_mass=0.
    details=read('license_dispositions.json') if (P/'license_dispositions.json').exists() else {}
    for path in (P/'checks').glob('*.json'):
        r=json.loads(path.read_text());rid=r['repo_id']
        if r['status']!='review' or r['reason']!='license_requires_review' or scopes.get(str(rid),{}).get('exclude'):continue
        frame=json.loads((P/Path(r['frame_path'])).read_text()); assert frame['complete']
        occ=occupied_minutes([{'created_at':x[1]} for x in frame['rows']])
        mass=1/(inclusion(occ)*by_id[rid]['q'])
        disp=details.get(str(rid),{})
        kind=disp.get('category',disp.get('classification',disp.get('disposition',disp.get('status','unresolved'))))
        stats[kind]+=1;all_mass+=mass
        if kind!='documented_negative':possible_mass+=mass
    estimate=read('estimates.json')['results']['equal_project']['known']['estimate']
    report=dict(note="Sensitivity diagnostic at fixed phase-1/2 sample. Simulate including every license-review project with a 7d response fraction at either extreme. Not a confidence interval; excludes deleted/private projects and other coverage errors.",
                license_review_counts=stats,confirmed_project_weight_sum=licensed_total)
    for name,mass in [('including_every_review',all_mass),('except_documented_negatives',possible_mass)]:
        f=mass/(licensed_total+mass);report[name]=dict(added_weight_share=f,low=estimate*(1-f),high=estimate*(1-f)+f)
    (P/'coverage_sensitivity.json').write_text(json.dumps(report,indent=2))
if __name__=='__main__':run()
