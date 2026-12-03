# 수동 확인한 라이선스와 GitHub 근거 저장
import json,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from osi_supplement import osi_license
from live_frame import _write

REVIEWED={
'OpenIdentityPlatform/OpenDJ':('CDDL-1.1','LICENSE.md','The project publishes the Common Development and Distribution License, version 1.1. OSI approved identifier verified on its canonical CDDL-1.1 page and SPDX 3.29.'),
'pygame-community/pygame-ce':('LGPL-2.1-or-later','README.rst','Library license identifier explicitly LGPL-2.1-or-later, with examples designated public domain and separate dependency notices.'),
'ElementsProject/lightning':('MIT','LICENSE','Project includes the standard MIT grant for its code and identifies third-party ccan modules with their own licenses.'),
'christopher-buss/rbx-forge':('MIT','LICENSE','Project identifies both copyright holders and the complete MIT grant, also confirmed in README.'),
'JDonaghy/quadraui':('MIT','README.md','README identifies recipient choice of MIT or Apache-2.0; separately licensed icon assets noted.'),
'python-jsonschema/check-jsonschema':('Apache-2.0','LICENSE','Root copyright notice applies Apache License version 2.0.'),
'tatuylonen/wikitextprocessor':('MIT','LICENSE','Default MIT license for software; the project documents GPL source components and separately licensed test materials.'),
'ankitects/anki':('AGPL-3.0-or-later','LICENSE','Anki explicitly designates AGPL version 3 or later with separately listed files and contributors under other terms.'),
'gianpaj/sexyvoice':('Apache-2.0','LICENSE','Root license notice specifies Apache License version 2.0.'),
'Ocean-Industries-Concept-Lab/openbridge-webcomponents':('AGPL-3.0-only','LICENSE.txt','Software under AGPL v3 only; a dated additional permission also offers versions under Apache 2.0 after 180 days.'),
'TycheSoftwares/product-delivery-date-for-woocommerce-lite':('GPL-2.0-or-later','README.md','Both project README and WordPress release metadata identify GPLv2 or later.'),
'CultureBotAI/HabitatMech':('BSD-3-Clause','LICENSE','Project explicitly licenses software, scripts, tests and templates under BSD-3-Clause while separately licensing the dataset and documentation.'),
'klikli-dev/modonomicon':('MIT','README.md','The README explicitly places project-authored code and assets under MIT and documents separately attributed third-party files.'),
'experintellia/data_dealer':('Artistic-2.0','LICENSE-CODE.txt','Original and ported software under Artistic License 2.0; creative assets and data are separately identified.'),
'llvm/circt':('Apache-2.0','LICENSE','The project explicitly adopts the Apache 2.0 license with LLVM Exceptions.'),
'paulmthompson/WhiskerToolbox':('GPL-2.0-or-later','LICENSE','The root license identifies the project and specifies GPL-2.0-or-later using SPDX.'),
'sopel-irc/sopel':('EFL-2.0','COPYING','The root software license grants use of the package under Eiffel Forum License version 2.'),
'Cannoneers-of-Create/CreateBigCannons':('MIT','LICENSE.md','Code subject to the MIT license; separate noncommercial terms cover textures and models.'),
'dotnet/macios':('MIT','LICENSE','MIT grant for the Xamarin SDK; root file documents separate third-party components.'),
'grblHAL/core':('GPL-3.0-or-later','COPYING','grblHAL core notice grants GPL v3 or any later version.'),
'OSGeo/gdal':('MIT','LICENSE.TXT','The GDAL/OGR General section supplies the complete standard MIT grant. The same file enumerates terms of third-party components.'),
'117HD/RLHD':('BSD-2-Clause','LICENSE','Project software under BSD 2-Clause. Bundled third-party textures are separately licensed.'),
'qualcomm-linux/kernel':('GPL-2.0-only','COPYING','GPL version 2 only with the Linux-syscall-note exception; individual files can have separate notices.'),
'graalvm/graalvm-community-jdk21u':('GPL-2.0','LICENSE','GraalVM Community Edition explicitly licenses its software as a whole under GPL v2 with Classpath exception.'),
'mdn/rari':('MPL-2.0','LICENSE','Project expressly under MPL-2.0; root license also identifies permissive exceptions.'),
'altaurog/pgcopy':('MIT','LICENSE.txt','Project license includes standard MIT permission, copyright condition, and disclaimer.'),
'nicolargo/glances':('LGPL-3.0','README.rst','Project explicitly specifies LGPL version 3; COPYING includes LGPLv3.'),
'mtrojnar/osslsigncode':('GPL-3.0-or-later','LICENSE.txt','GPL version 3 or later; includes an additional permission for linking with OpenSSL.'),
'montge/Spin':('BSD-3-Clause','LICENSE','BSD three-clause software grant in LICENSE and README identifies BSD 3-Clause.'),
'ahmedkaludi/push-notification':('GPL-2.0-or-later','README.md','WordPress plugin metadata explicitly distinguishes the project GPLv2-or-later grant from a MIT-licensed dependency.'),
'code4policy/anti-displacement':('MIT','README.md','README identifies the project as licensed under MIT.'),
'MobileGL-Dev/MobileGlues-release':('LGPL-2.1','README.md','Group specifically identifies LGPL 2.1 for MobileGlues and its plugin; the README lists separate dependency licenses.'),
'swyddfa/esbonio':('MIT','README.md','The project marks its language server, editor extension and extension package MIT and links their licenses.'),
'SebastianMorel/AIOLists':('MIT','README.md','The project README names MIT in its license section.'),
'Digital-Square-Tanzania/opensrp-client-chw':('Apache-2.0','LICENSE','Root project grant and README both specify Apache License, version 2.0.'),
'brainlid/langchain':('Apache-2.0','LICENSE','The project identifies Apache License version 2.0 in the root license notice.'),
'insightsengineering/teal.modules.clinical':('Apache-2.0','LICENSE','Project copyright owner specifies Apache License version 2.0.'),
'FilOzone/filecoin-pay':('MIT','LICENSE.md','Whole repository licensed under the recipient’s choice of MIT or Apache-2.0; MIT selected as one available alternative.'),
'KhronosGroup/Vulkan-ValidationLayers':('Apache-2.0','LICENSE.txt','Default for the software; repository describes the individual exceptions as more permissive.'),
'pi-hole/pi-hole':('EUPL-1.2','LICENSE','Current Pi-hole Core uses EUPL v1.2; notice preserves pre-version-3 historical terms.'),
'viralemergence/wddsWizard':('MIT','LICENSE.md','Root LICENSE.md contains the standard MIT software grant; companion LICENSE supplies copyright details.'),
'mozilla/FoxPuppet':('MPL-2.0','LICENSE.txt','Root notice designates MPL version 2.0 as the default for source files.'),
'brandon-rhodes/pyephem':('MIT','LICENSE','The two rights holders make both the library and Python package available under the included MIT grant.'),
'QuickBackupMultiMod-Dev/QuickBackupM-Reforged':('LGPL-3.0-or-later','LICENSE.txt','Program explicitly licensed under LGPL version 3 or, at recipient’s option, any later version.'),
'DaxStudio/DaxStudio':('MS-RL','license.rtf','The root DAX Studio software license identifies Microsoft Reciprocal License and includes its terms.'),
'digitalfabrik/integreat-app':('MIT','LICENSE.txt','Software covered by the MIT grant. Logo files are subject to separate terms and excluded from this software-license classification.'),
'MetaMask/metamask-design-system':('MIT','LICENSE','MIT software grant. Bundled third-party typefaces have separate terms and are excluded from this software-license classification.'),
'ak-0283/Coding_Club':('MIT','README.md','The project README explicitly identifies MIT as its license.'),
}
def apply():
    source=json.loads((HERE/'license_material.json').read_text())
    out=HERE/'manual_licenses.json'
    resolved=json.loads(out.read_text()) if out.exists() else {}
    for rid,row in source.items():
        if row['repo'] not in REVIEWED: continue
        spdx,name,note=REVIEWED[row['repo']]
        assert osi_license(spdx)
        item=row['files'][name]
        resolved[rid]=dict(spdx_id=spdx,repo=row['repo'],note=note,source='Manually inspected project grant',git_oid=item['oid'],
            evidence=f'https://github.com/{row["repo"]}/blob/{row["ref"]}/{name}')
    _write(out,resolved)
    print(len(resolved))
if __name__=='__main__':apply()
