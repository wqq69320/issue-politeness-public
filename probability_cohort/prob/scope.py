# 응답과 무관한 프로젝트 범위 판정
import json,re
from pathlib import Path
from scope_evidence import dump
BASE=Path(__file__).resolve().parent
MANUAL={
'mo9a7i/time_now':'Dedicated clock check log: project description describes displaying time and issue samples repeat Check if time is accurate at 15-minute timestamps.',
'Design-and-Code/support':'Community organization membership invitation queue.',
'aie-python-26/enroll':'Course enrollment desk; README instructs learners to open an issue to enroll.',

'orbstack/orbstack':'The public repository tracks the OrbStack product. The first-party FAQ says the product is closed source with some OSS components (https://docs.orbstack.dev/faq#is-orbstack-open-source).',
'owainlewis/awesome-artificial-intelligence':'Curated resource directory; example issues propose additions to the index.',
'WeBuddhist-Data/pune-master-class-course':'Course production tracker for video editing and workbook layout.',
'liquidjestr-bot/skills-merge-of-legends-build':'GitHub Skills tutorial game instance producing repeated quest/subquest exercises.',
'diegovelasquezweb/a11y-test-react':'Repository explicitly dedicated to testing an accessibility scanner, with repeated fixture tickets.',

'WCRP-CORDEX/simulation-status':'Machine-readable register of regional climate simulation plans; issue entries record individual simulations and status updates.',
'DSWGlobal/dsw-test':'Test fixture with repeated New feedback issue titles; research-period issue 8600 contains the placeholder Some new feedback description.',
'Py-Contributors/support':'Community organization membership invitation queue.',
'jjj201200/lobe-chat':'Mirror with repeated identically titled synchronization-failure notifications.',
'DeveloperAcademy-POSTECH/2025-SSG-M2':'Swift study group knowledge-sharing notebooks, with named student-topic tickets.',
'zzmtsvv/papers-feed':'Research paper reading feed; independent issue samples store paper or interaction records.',

'flowarp/containers':'Recurring Renovate dashboards in a container synchronization repository.',
'step-security-experiments/canary-tls':'Canary workflow test repository generating repeated push notifications.',
'KATO-Hiro/AtCoderClans':'Directory of links/articles; tickets catalogue external resources and changelogs.',
'AlmaLinux/updates':'Release-ticket feed containing repeated package/version advisory records.',
'sars-cov-2-variants/lineage-proposals':'Repository explicitly dedicated to scientific lineage proposals.',
'soeasyjx/mylibrary':'Recurring dated weekly-report records.',
'VipassanaTech/tipitaka-xml':'Religious text corpus. The issue tracker records line corrections for specific XML files.',
'yanaiela/papers-feed':'Paper-reading feed; issues store individual article/interaction records.',
'SpaceTheme/Steam-Custom-Artworks':'Asset gallery; issues request and replace individual Steam art by ID.',
'Left024/DrinkingData':'Personal water-consumption journal with a dated issue per log record.',
}
UPTIME_TITLE=re.compile(r'(?:\bis down\b|degraded performance|🛑|⚠️.*degraded)',re.I)
def run():
    ev=json.loads((BASE/'scope_evidence.json').read_text())
    out={}
    for rid,r in ev.items():
        repo=r['repo'];examples=r['period_examples']+r['recent_examples']
        urls=['https://github.com/'+repo+'/issues/'+str(x['number']) for x in examples]
        descriptor=((r['description'] or '')+' '+(r['readme'] or '')+' '+repo).lower()
        label=MANUAL.get(repo)
        if repo=='orbstack/orbstack':urls.insert(0,'https://docs.orbstack.dev/faq#is-orbstack-open-source')
        if (len(examples)>=2 and all(UPTIME_TITLE.search(x['title']) for x in examples) and
                (any(marker in descriptor for marker in ('upptime','uptime monitor','status page','uptime','status','monitor')) or len(examples)>=4)):
            label='Dedicated service availability tracker; repeated downtime or degradation tickets, rather than a software support queue.'
        out[rid]=dict(repo=repo,exclude=bool(label),reason=label or 'Retained: reviewed available repository description and issue-title examples; insufficient evidence of a dedicated non-project queue.',url='https://github.com/'+repo,evidence_urls=list(dict.fromkeys(urls))[:3])
    dump(BASE/'scope_decisions.json',out)
    print(len(out),'decisions',sum(x['exclude'] for x in out.values()),'excluded')
if __name__=='__main__':run()
