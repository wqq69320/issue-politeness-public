from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXPANSION = ROOT / 'expansion' / 'result'
PROBABILITY = ROOT / 'probability_cohort' / 'prob'
EXPANSION_ISSUES = EXPANSION / 'issues_10000.csv.gz'
PROBABILITY_ISSUES = PROBABILITY / 'issue_sample.csv.gz'
