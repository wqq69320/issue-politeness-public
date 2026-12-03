# 탐색 완료 후 라이선스·저장소 용도 판정 반영
import json
from pathlib import Path
from screen import screen
from metadata_stage import save
P=Path(__file__).resolve().parent
def refresh():
    scopes=json.loads((P/"scope_decisions.json").read_text())
    licenses=json.loads((P/"manual_licenses.json").read_text())
    candidates=json.loads((P/"phase2.json").read_text()); metas=json.loads((P/"phase2_meta.json").read_text())
    for name,info in candidates.items():
        rid=info["repo_id"];key=str(rid);path=P/"checks"/(key+".json")
        rule=scopes.get(key)
        if rule and rule["exclude"]:
            if not path.exists():
                save(path,dict(repo=name,repo_id=rid,status="ineligible",reason="scope_exclusion",scope=rule))
            continue
        if path.exists() and key in licenses:
            row=json.loads(path.read_text())
            if row['status']=="review" and row['reason']=="license_requires_review":
                fixed=screen(name,metadata=metas[name]);save(path,fixed)
if __name__=="__main__":refresh()
