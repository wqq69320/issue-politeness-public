# 기존 표본 유지용 SPDX 3.28 목록 보완
from bulk_eligibility import osi_license as pinned_osi_license

# CDDL 1.1 승인 근거 · OSI 2025년 검토와 SPDX 3.29
# https://opensource.org/license/CDDL-1.1
# https://spdx.org/licenses/CDDL-1.1.html
def osi_license(identifier):
    return pinned_osi_license(identifier) or identifier == "CDDL-1.1"
