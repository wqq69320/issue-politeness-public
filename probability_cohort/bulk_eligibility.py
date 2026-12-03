# 수집 적격 기준과 macOS CoreFoundation 언어 판별
# 영어 판정은 정리한 작성자 본문 기준

import ctypes as c
import html
import re
from functools import lru_cache

MAINTAINER = {"OWNER", "MEMBER", "COLLABORATOR"}
ASSOCIATIONS = MAINTAINER | {"CONTRIBUTOR", "FIRST_TIME_CONTRIBUTOR", "FIRST_TIMER", "NONE", "MANNEQUIN"}
AUTO = re.compile(r"Issue created automatically to collect these failures|requested issue #\d+ to be considered for backport", re.I)
HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")
FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
META = re.compile(r"^(?:.*\bversions?|versions? of .+|operating system|os|platform|environment(?: information| details)?|logs?(?: output|s)?|relevant log output|stack trace|traceback|screenshots?|before submitting|pre[- ]?requisites?|checklist|system (?:info(?:rmation)?|specs)|browser(?: version)?|installation method|dependencies|output of .+|go env|gpu|cpu)\s*[?:.]?$", re.I)
LOG = re.compile(r"^\s*(?:\[?(?:INFO|DEBUG|WARN(?:ING)?|ERROR|TRACE|FATAL|CRITICAL)[ :\]]|\d{4}-\d\d-\d\d[T ]\d\d:|at [\w.$<>]+\(|File \"[^\"]+\", line \d+|Traceback \(most recent call last\)|\d\d:\d\d:\d\d|[>$]\s|(?:[-*]\s*)?\[[xX ]\]|\|)")
WORDS = re.compile(r"[^\W\d_]+", re.UNICODE)
PLACEHOLDER = re.compile(r"^\s*[_*]*(?:no response|n/?a|none|not applicable)[_*.:]*\s*$", re.I)


def clean_body(body):
    text = html.unescape(re.sub(r"<!--.*?(?:-->|$)", " ", body or "", flags=re.S))
    text = re.sub(r"<(?:pre|code)\b[^>]*>.*?</(?:pre|code)>", " ", text, flags=re.I | re.S)
    lines = []
    fence = ""
    skip_section = False
    for line in text.splitlines():
        marker = FENCE.match(line)
        if fence:
            if marker and marker[1].startswith(fence) and not line[marker.end():].strip():
                fence = ""
            continue
        if marker:
            fence = marker[1]
            continue
        heading = HEADING.match(line)
        if heading:
            skip_section = bool(META.fullmatch(heading[1].strip()))
            continue
        if skip_section or LOG.match(line) or PLACEHOLDER.match(line) or line.startswith(("    ", "\t")):
            continue
        lines.append(line)
    text = "\n".join(lines)
    text = re.sub(r"`[^`\n]*`|!\[[^\]]*\]\([^)]*\)|https?://\S+|<[^>\n]+>", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    return " ".join(text.split())


class CFRange(c.Structure):
    _fields_ = [("location", c.c_long), ("length", c.c_long)]


@lru_cache(maxsize=1)
def _corefoundation():
    cf = c.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    cf.CFStringCreateWithBytes.argtypes = [c.c_void_p, c.c_char_p, c.c_long, c.c_uint32, c.c_bool]
    cf.CFStringCreateWithBytes.restype = c.c_void_p
    cf.CFStringTokenizerCopyBestStringLanguage.argtypes = [c.c_void_p, CFRange]
    cf.CFStringTokenizerCopyBestStringLanguage.restype = c.c_void_p
    cf.CFStringGetCString.argtypes = [c.c_void_p, c.c_char_p, c.c_long, c.c_uint32]
    cf.CFStringGetCString.restype = c.c_bool
    cf.CFRelease.argtypes = [c.c_void_p]
    cf.CFRelease.restype = None
    return cf


def language_of_clean_text(text):
    # ISO 언어 코드, 판정 불가 시 빈 문자열
    if len(WORDS.findall(text)) < 3:
        return ""
    cf = _corefoundation()
    data = text.encode("utf-8", "replace")
    string = cf.CFStringCreateWithBytes(None, data, len(data), 0x08000100, False)
    if not string:
        return ""
    try:
        span = CFRange(0, len(text.encode("utf-16-le", "replace")) // 2)
        code = cf.CFStringTokenizerCopyBestStringLanguage(string, span)
        if not code:
            return ""
        try:
            buf = c.create_string_buffer(64)
            cf.CFStringGetCString(code, buf, len(buf), 0x08000100)
            return buf.value.decode("ascii").split("-")[0]
        finally:
            cf.CFRelease(code)
    finally:
        cf.CFRelease(string)


def is_english(body):
    return language_of_clean_text(clean_body(body)) == "en"


def exclusion_reason(issue, *, english=None):
    if "pull_request" in issue or issue.get("__typename") == "PullRequest":
        return "pull_request"
    user = issue.get("user") or issue.get("author") or {}
    association = str(issue.get("author_association") or issue.get("authorAssociation") or "").upper()
    known = issue.get("author_known", bool(user.get("login")))
    if not known or association not in ASSOCIATIONS or association == "MANNEQUIN":
        return "unknown_author"
    if association in MAINTAINER:
        return "maintainer"
    bot = issue.get("author_is_bot")
    if str(bot).lower() == "true" or user.get("type", user.get("__typename")) == "Bot" or user.get("login", "").endswith("[bot]"):
        return "bot"
    if str(issue.get("state_reason") or issue.get("stateReason")).upper() == "DUPLICATE":
        return "duplicate"
    body = issue.get("body") or ""
    if AUTO.search(body):
        return "automated"
    if english is None:
        english = is_english(body)
    if not english:
        return "non_english_or_insufficient_text"
    return ""


def eligible(issue):
    return not exclusion_reason(issue)


def osi_license(spdx_id):
    return spdx_id in OSI_APPROVED


# SPDX 3.28.0의 isOsiApproved 기준
OSI_APPROVED = set("""
0BSD AAL AFL-1.1 AFL-1.2 AFL-2.0 AFL-2.1 AFL-3.0 AGPL-3.0 AGPL-3.0-only AGPL-3.0-or-later
ALGLIB-Documentation Apache-1.1 Apache-2.0 APL-1.0 APSL-1.0 APSL-1.1 APSL-1.2 APSL-2.0
Artistic-1.0 Artistic-1.0-cl8 Artistic-1.0-Perl Artistic-2.0 BlueOak-1.0.0 BSD-1-Clause
BSD-2-Clause BSD-2-Clause-Patent BSD-3-Clause BSD-3-Clause-LBNL BSD-3-Clause-Open-MPI BSL-1.0
CAL-1.0 CAL-1.0-Combined-Work-Exception CATOSL-1.1 CDDL-1.0 CECILL-2.1 CERN-OHL-P-2.0
CERN-OHL-S-2.0 CERN-OHL-W-2.0 CNRI-Python CPAL-1.0 CPL-1.0 CUA-OPL-1.0 ECL-1.0 ECL-2.0 EFL-1.0
EFL-2.0 Entessa EPL-1.0 EPL-2.0 EUDatagrid EUPL-1.1 EUPL-1.2 Fair Frameworx-1.0 GPL-2.0
GPL-2.0+ GPL-2.0-only GPL-2.0-or-later GPL-3.0 GPL-3.0+ GPL-3.0-only GPL-3.0-or-later
GPL-3.0-with-GCC-exception HPND ICU Intel IPA IPL-1.0 ISC Jam LGPL-2.0 LGPL-2.0+ LGPL-2.0-only
LGPL-2.0-or-later LGPL-2.1 LGPL-2.1+ LGPL-2.1-only LGPL-2.1-or-later LGPL-3.0 LGPL-3.0+
LGPL-3.0-only LGPL-3.0-or-later LiLiQ-P-1.1 LiLiQ-R-1.1 LiLiQ-Rplus-1.1 LPL-1.0 LPL-1.02
LPPL-1.3c MirOS MIT MIT-0 MIT-Modern-Variant Motosoto MPL-1.0 MPL-1.1 MPL-2.0
MPL-2.0-no-copyleft-exception MS-PL MS-RL MulanPSL-2.0 Multics NASA-1.3 Naumen NCSA NGPL Nokia
NPOSL-3.0 NTP OCLC-2.0 OFL-1.1 OFL-1.1-no-RFN OFL-1.1-RFN OGTSL OLDAP-2.8 OLFL-1.3 OSC-1.0
OSET-PL-2.1 OSL-1.0 OSL-2.0 OSL-2.1 OSL-3.0 PHP-3.0 PHP-3.01 PostgreSQL Python-2.0 QPL-1.0
RPL-1.1 RPL-1.5 RPSL-1.0 RSCPL SimPL-2.0 SISSL Sleepycat SPL-1.0 UCL-1.0 Unicode-3.0
Unicode-DFS-2016 Unlicense UPL-1.0 VSL-1.0 W3C W3C-20150513 Watcom-1.0 WordNet wxWindows Xnet
Zlib ZPL-2.0 ZPL-2.1
""".split())
