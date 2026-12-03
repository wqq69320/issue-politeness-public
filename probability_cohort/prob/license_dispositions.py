# 활동 기준을 충족한 후보의 미확정 라이선스
import collections, json, sys
from pathlib import Path
from urllib.parse import quote
P=Path(__file__).resolve().parent
sys.path.insert(0,str(P.parent))
from live_frame import _write

# (분류, 근거 경로, 확인 내용, 민감도 분류)
NEGATIVE='documented_negative'
MIXED='mixed_or_unresolved'
ABSENT='no_positive_evidence'
REVIEWS={
'pkgxdev/pantry':(ABSENT,'README.md','Root package-recipe README does not state a software license for the pantry; recipes may reference separately licensed upstream packages.',''),
'ungive/discord-music-presence':(NEGATIVE,'LICENSE.md','License permits unmodified binary redistribution with restrictions, without an OSI source-code grant.',''),
'MehVahdJukaar/amendments':(NEGATIVE,'LICENSE.md','Current custom Supplementaries Team License limits public redistribution and protects commercial rights; not OSI approved.',''),
'ejclark/skynet-capital':(ABSENT,'README.md','No project software grant found in inspected root README and manifest.',''),
'mondoohq/cnspec':(NEGATIVE,'LICENSE','BUSL 1.1 restricts competing use for current releases; a given release switches to MPL-2.0 only four years after publication.',''),
'screenpipe/screenpipe':(NEGATIVE,'LICENSE.md','README and current license require a separate commercial license for production or commercial use.',''),
'elastic/docs-content':(NEGATIVE,'LICENSE','This documentation is distributed under CC BY-NC-ND 4.0, not an OSI-approved software license.',''),
'gravitl/netmaker':(MIXED,'LICENSE.md','Apache 2.0 covers code outside pro/; pro product code is governed separately.','open_core_path_separable'),
'beekeeper-studio/beekeeper-studio':(MIXED,'LICENSE.md','GPLv3-or-later Community Edition and src-commercial separately licensed in LICENSE-COMMERCIAL.md.','open_core_path_separable'),
'CaffeineMC/sodium':(NEGATIVE,'LICENSE.md','Root project is licensed under PolyForm Shield 1.0.0.',''),
'plankanban/planka':(NEGATIVE,'LICENSE.md','Community/Fair Use plus enterprise terms rather than an OSI grant; the README explicitly describes fair-code.',''),
'RaiderIO/keystone.guru':(NEGATIVE,'readme.md','The README explicitly states no permission/license has been attached while options are being explored.',''),
'vaadin/web-components':(MIXED,'README.md','The README lists Apache 2.0 components and commercial components in distinct tables.','open_core_component_separable'),
'softwareconstruction240/autograder':(ABSENT,'README.md','No project software license found in root metadata or README.',''),
'ThatRozebudDude/FPS-Plus-Public':(NEGATIVE,'LICENSE','Root software notice restricts use to noncommercial projects.',''),
'ebi-ait/submissions-workstream':(ABSENT,'README.md','Submissions coordination repository; no affirmative grant for project software found in the root files.',''),
'langfuse/langfuse':(MIXED,'LICENSE','Core software carries an MIT grant; the designated enterprise directories have separate terms.','open_core_path_separable'),
'WCRP-CORDEX/simulation-status':(ABSENT,'README.md','Simulation-status tracker, with no software-license statement in the inspected root files.',''),
'nextcloud/nextcloudpi':(MIXED,'install.sh','Several core assets (installer, shared library, build scripts and ncp-web) carry GPLv2-or-later per-file notices; no project-wide grant found.','per_file_open_core_evidence'),
'linuxdeepin/developer-center':(ABSENT,'README.md','Developer wiki and community center; no license establishing the repository as an OSS software product found.',''),
'open-webui/open-webui':(NEGATIVE,'LICENSE','Current Open WebUI License includes additional branding conditions; earlier historical code had separate terms.',''),
'stefanpejcic/OpenPanel':(NEGATIVE,'LICENSE','Current project applies a proprietary EULA and CC BY-NC to its components.',''),
'w3c/webappsec-dbsc':(MIXED,'LICENSE.md','W3C explicitly licenses reports and regulates contributions to specifications. No inspected grant establishes the repo as a software implementation.',''),
'aenu1/aps3e':(MIXED,'README.md','README directs readers to per-file headers and directories; no default grant is declared.',''),
'bitwarden/clients':(MIXED,'LICENSE.txt','Default GPL v3 with proprietary source separately under bitwarden_license/.','open_core_path_separable'),
'LNVPS/api':(ABSENT,'Cargo.toml','No package license in root Cargo.toml or README; legal/ contains sponsoring LIR service agreements rather than a software grant.',''),
'neavo/LinguaGacha':(ABSENT,'README_EN.md','README shows an automatically generated GitHub license badge, but no explicit project license; root has no license file.',''),
}

def main():
    docs=json.loads((P/'license_material.json').read_text())
    resolved=json.loads((P/'manual_licenses.json').read_text())
    out={}
    pending=[]
    for f in sorted((P/'checks').glob('*.json')):
        chk=json.loads(f.read_text())
        if chk.get('reason')!='license_requires_review' or str(chk['repo_id']) in resolved:
            continue
        r=chk['repo'];rid=str(chk['repo_id'])
        if r not in REVIEWS:
            pending.append(r);continue
        cat,path,note,sensitivity=REVIEWS[r]
        oid=(docs.get(rid) or {}).get('ref') or chk['metadata']['defaultBranchRef']['target']['oid']
        link=f'https://github.com/{r}/blob/{oid}/{quote(path)}' if path else f'https://github.com/{r}/tree/{oid}'
        entry={'repo':r,'category':cat,'evidence':link,'note':note,
               'sensitivity_candidate':bool(sensitivity),'sensitivity_kind':sensitivity or None}
        if sensitivity.startswith('open_core'):
            entry['sensitivity_note']='License boundaries are documented. Mapping an individual issue to an OSS or paid component requires a separate outcome-blind review; aggregate issue tracking was not assumed to be separable.'
        out[rid]=entry
    _write(P/'license_dispositions.json',out)
    print(dict(collections.Counter(x['category'] for x in out.values())), 'pending',pending)
if __name__=='__main__':main()
