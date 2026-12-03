import sys,json,time
from pathlib import Path
P=Path(__file__).resolve().parent
sys.path.insert(0,str(P.parent))
from bulk_fetch import api

def save(path,value):
    temp=path.with_suffix(".tmp")
    temp.write_text(json.dumps(value,ensure_ascii=False,indent=1))
    temp.replace(path)

def main():
    out=P/"public_metadata.json"
    data=json.loads(out.read_text()) if out.exists() else {}
    while True:
        names=json.loads((P/"window_candidates.json").read_text())
        missing=[r for r in names if r not in data]
        for i in range(0,len(missing),32):
            batch=missing[i:i+32]; clauses=[]
            for j,r in enumerate(batch):
                owner,name=map(json.dumps,r.split("/",1))
                clauses.append(f'r{j}:repository(owner:{owner},name:{name}){{nameWithOwner databaseId isPrivate isFork isArchived hasIssuesEnabled description createdAt licenseInfo{{spdxId}} issues{{totalCount}} primaryLanguage{{name}} repositoryTopics(first:10){{nodes{{topic{{name}}}}}}}}')
            resp=api(["graphql"],{"query":"{"+" ".join(clauses)+"}"})
            for j,r in enumerate(batch):
                if f'r{j}' not in resp['data']:raise RuntimeError(r)
                data[r]=resp['data'][f'r{j}']
            save(out,data)
        complete=json.loads((P/"window_status.json").read_text())["bins_completed"]==58
        if complete and set(names)==set(json.loads((P/"window_candidates.json").read_text())):
            break
        time.sleep(3)
    print(len(data),"metadata records",flush=True)
if __name__=="__main__":main()
