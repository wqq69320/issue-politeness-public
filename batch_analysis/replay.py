"""저장된 이슈와 점수로 확장 표본 분석을 다시 실행한다."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

from sources import ROOT, EXPANSION_ISSUES, PROBABILITY_ISSUES

BATCH = Path(__file__).resolve().parent


def run(rescore=False):
    weighted = BATCH / 'results' / 'weighted'
    features = BATCH / 'features.csv.gz'
    responses = BATCH / 'responses.csv.gz'

    env = dict(
        os.environ,
        MPLCONFIGDIR=str(BATCH / 'plot_cache'),
        OPENBLAS_NUM_THREADS='1',
        VECLIB_MAXIMUM_THREADS='1',
        OMP_NUM_THREADS='1',
    )

    def run_script(script, *args):
        subprocess.run([sys.executable, script, *args], cwd=BATCH, env=env, check=True)

    if rescore:
        for stage in ('train', 'prepare', 'score', 'check', 'summarize', 'rules', 'templates'):
            run_script('text.py', stage)

    run_script('analysis.py', '--features', features, '--probability', PROBABILITY_ISSUES,
               '--expansion', EXPANSION_ISSUES, '--ever', responses)
    if rescore:
        run_script('text.py', 'compare')

    run_script('weighted.py', '--issues', PROBABILITY_ISSUES, '--features', features,
               '--design-dir', weighted, '--ever', responses)
    run_script('reference_comparison.py', '--repo', ROOT, '--combined')
    run_script('cluster_check.py')
    run_script('check_classic.py', '--original', ROOT,
               '--out', BATCH / 'results' / 'classic' / 'original_reference_check.json')
    run_script('figures.py')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rescore', action='store_true', help='원자료에서 정중함 점수를 다시 계산한다.')
    run(parser.parse_args().rescore)
