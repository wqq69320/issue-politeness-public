# 적격 프로젝트 전수 수집, 앞서 모은 80곳 자료 재사용
import argparse
import concurrent.futures as cf
from datetime import datetime,timezone
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

W=Path(__file__).resolve().parent
P=W/'prob'
F=P/'census_staged'
sys.path.insert(0,str(P))
from sample_outcomes import all_eligible,hydrate,schema,export
from metadata_stage import save


def call(args):
    return subprocess.run([sys.executable, *map(str, args)], check=True)

def read(path):
    return json.loads(path.read_text())

def collect():
    assert (P/'census_amendment.json').is_file()
    F.mkdir(exist_ok=True)
    if (F/'frozen_at.txt').exists():
        projects=read(F/'selected_projects.json')
    else:
        for src,dst in [('selected_projects.json','initial_selected_80.json'),('selection_roster.json','initial_draw_roster.json'),('sampling_frozen_at.txt','initial_sampling_frozen_at.txt'),('outcome_timing.json','initial_outcome_timing.json')]:
            if not (P/dst).exists():shutil.copyfile(P/src,P/dst)
        initial=read(P/'initial_selected_80.json')
        frame={r['repo_id']:r for r in read(P/'initial_draw_roster.json')}
        projects=sorted(all_eligible(),key=lambda r:r['repo_id'])
        assert len(initial)==80 and {r['repo_id'] for r in projects}==set(frame)
        assert sum(r['N_eligible']>1000 for r in projects)==15
        roster=[]
        fields=['repo','repo_id','q2','q3','pi_window','phase3_design','phase3_stratum','phase3_frame_h','phase3_draw_h','phase3_universe']
        for r in projects:
            original=frame[r['repo_id']]
            r.update(pi_window=original['pi_window'],q3=1.,phase3_design='census_certified',
                     phase3_stratum='census',phase3_frame_h=len(projects),phase3_draw_h=len(projects),phase3_universe=len(projects))
            r['repo_weight']=1/(r['pi_window']*r['q2'])
            r['issue_weight']=r['repo_weight']/r['pi_issue_given_repo']
            row={k:r[k] for k in fields};row['selected']=True;roster.append(row)
        save(F/'selected_projects.json',projects);save(F/'selection_roster.json',roster)
        (F/'frozen_at.txt').write_text(datetime.now(timezone.utc).isoformat())
    target=sum(len(r['selected']) for r in projects)
    assert len(projects)==156 and target==13733
    with schema() as db:previous=db.execute('select count(*) from observations').fetchone()[0]
    start=time.monotonic()
    print('Certified project census',len(projects),'issues',target,'already fetched',previous,flush=True)
    with cf.ThreadPoolExecutor(max_workers=4) as pool:
        as_run=[pool.submit(hydrate,r) for r in projects]
        for f in cf.as_completed(as_run):f.result()
    elapsed=time.monotonic()-start
    if previous<target and not (F/'outcome_timing.json').exists():
        t=read(P/'initial_outcome_timing.json')
        add=dict(rows=target-previous,seconds=elapsed,previously_cached=previous)
        sec=t['elapsed_seconds']+elapsed
        save(F/'outcome_timing.json',dict(previously_cached=0,rows_fetched=target,elapsed_seconds=sec,rows_per_minute=60*target/sec,
             initial=t,extended=add,note='Total of two active collection intervals, excludes screening, archiving and time between intervals.'))
    with schema() as db:assert db.execute('select count(*) from observations').fetchone()[0]==target
    print('Census issue hydration complete',flush=True)

def finish():
    assert (F/'outcome_timing.json').exists()
    for src,dst in [('frozen_at.txt','sampling_frozen_at.txt'),('selected_projects.json','selected_projects.json'),
                    ('selection_roster.json','selection_roster.json'),('outcome_timing.json','outcome_timing.json')]:
        shutil.copyfile(F/src,P/dst)
    projects=read(P/'selected_projects.json')
    export(projects)
    with cf.ThreadPoolExecutor(max_workers=2) as pool:
        fs=[pool.submit(call,[P/'enrich_opening.py']),pool.submit(call,[W/'bulk_templates.py','--repos',P/'selected_projects.json','--out',P/'templates'])]
        for f in fs:f.result()
    call([P/'validate.py'])
    call([P/'estimates.py','--projects',P/'selected_projects.json','--issues',P/'issue_sample.csv.gz','--out',P/'estimates.json'])
    call([P/'weights.py','--repos',P/'selected_projects.json','--out',P/'source_audit.json','--search-dir',P])
    call([P/'coverage_sensitivity.py'])
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('stage',choices=['collect','finish']);opt=ap.parse_args()
    (collect if opt.stage=='collect' else finish)()
