# 최초 본문 보완용, 표본 선정과 응답 판정에는 미사용
import csv
import datetime as dt
import gzip
import json
import subprocess
import sys
from pathlib import Path
from collections import defaultdict
P=Path(__file__).resolve().parent
sys.path.insert(0,str(P.parent))
import opening_snapshots

def run():
    selected=json.loads((P/"selected_projects.json").read_text())
    manifest=[{"repo":r['repo'],"numbers":sorted(x["number"] for x in r["selected"])} for r in selected]
    path=P/"opening_manifest.json";path.write_text(json.dumps(manifest))
    subprocess.run([sys.executable,opening_snapshots.__file__,"--manifest",str(path),"--out",str(P/"opening")],check=True)
    matched=different=0
    src=P/'issue_sample.csv.gz';tmp=src.with_suffix('.updated')
    csv.field_size_limit(sys.maxsize)
    with gzip.open(src,'rt',encoding='utf-8') as fi,gzip.open(tmp,'wt',encoding='utf-8',newline='') as fo:
        reader=csv.DictReader(fi)
        fields=list(dict.fromkeys(reader.fieldnames+['opening_text_recovered','opening_title','opening_body']))
        writer=csv.DictWriter(fo,fieldnames=fields);writer.writeheader();prev=None
        for row in reader:
            name=row['repo']
            if prev!=name:
                prev=name;hits=defaultdict(set)
                with gzip.open(P/'opening'/(name.replace('/','+')+'.json.gz'),'rt',encoding='utf-8') as f:
                    for hit in json.load(f)['records']:
                        hits[hit['number']].add((hit['created_at'],hit['title'],hit['body']))
            row.update(opening_text_recovered=0,opening_title='',opening_body='')
            candidates=hits[int(row['number'])]
            if len(candidates)==1:
                stamp,title,body=next(iter(candidates))
                delta=dt.datetime.fromisoformat(row['created_at'].replace('Z','+00:00'))-dt.datetime.fromisoformat(stamp+'+00:00')
                if abs(delta.total_seconds())<=300 and title and body:
                    matched+=1;different+=bool((row['title'],row['body'])!=(title,body))
                    row.update(opening_text_recovered=1,opening_title=title,opening_body=body)
            writer.writerow(row)
    tmp.replace(src)
    (P/'opening_counts.json').write_text(json.dumps(dict(matched=matched,title_or_body_differs=different),indent=1))
if __name__=='__main__':run()
