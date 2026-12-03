import json
import re

import numpy as np
import pandas as pd

DATA = "data/all_issues.csv"
OUT = "data/issues_prepared.csv"
MAINTAINER = {"OWNER", "MEMBER", "COLLABORATOR"}
REPO_SHORT = {"denoland/deno": "deno", "golang/go": "go",
              "ollama/ollama": "ollama", "open-webui/open-webui": "open-webui"}


def _norm(h):
    # 양식 제목 비교용 정규화
    return re.sub(r"\s+", " ", h.strip().rstrip(":").strip().lower())


# 현행 양식은 data/templates_*.json, 과거 양식은 아래 목록
OLD_TEMPLATES = {
    "go": {
        "old-bug.md": ["What version of Go are you using (`go version`)?",
                       "Does this issue reproduce with the latest release?",
                       "What operating system and processor architecture are you using (`go env`)?",
                       "What did you do?", "What did you expect to see?", "What did you see instead?"],
    },
    "open-webui": {
        # 2025년 3월~2026년 중반 이슈 폼
        "mid-bug.yaml": ["Check Existing Issues", "Installation Method", "Open WebUI Version",
                         "Ollama Version (if applicable)", "Operating System", "Browser (if applicable)",
                         "Confirmation", "Expected Behavior", "Actual Behavior", "Steps to Reproduce",
                         "Logs & Screenshots", "Additional Information"],
        "mid-feature.yaml": ["Check Existing Issues", "Verify Feature Scope", "Problem Description",
                             "Desired Solution you'd like", "Alternatives Considered", "Additional Context"],
        # 2025년 1~2월 마크다운 양식
        "old-bug.md": ["Bug Report", "Important Notes", "Installation Method", "Environment",
                       "Expected Behavior", "Actual Behavior", "Description", "Reproduction Details",
                       "Logs and Screenshots", "Additional Information"],
        "old-feature.md": ["Feature Request", "Important Notes", "Description", "Expected Behavior",
                           "Additional Information"],
    },
}

# 양식 파일명별 이슈 유형
TEMPLATE_KIND = {
    "ollama": {"10_bug_report.yml": "bug"},
    "go": {"00-bug.yml": "bug", "01-pkgsite.yml": "bug", "03-gopls.yml": "bug", "04-vuln.yml": "bug",
           "old-bug.md": "bug", "10-proposal.yml": "feature", "11-language-change.yml": "feature",
           "02-pkgsite-removal.yml": "other", "12-telemetry.yml": "other"},
    "open-webui": {"bug_report.yaml": "bug", "mid-bug.yaml": "bug", "old-bug.md": "bug",
                   "feature_request.yaml": "feature", "mid-feature.yaml": "feature", "old-feature.md": "feature"},
    "deno": {},
}

# 과거 양식에도 같은 메타데이터 제외 규칙 적용
META_COMMON = {"environment", "versions", "version"}
META_SECTIONS = {
    "ollama": {"relevant log output", "os", "gpu", "cpu", "ollama version"},
    "go": {"go version", "output of `go env` in your module/workspace", "go env", "gopls version",
           "govulncheck version", "what is the url of the page with the issue?", "what is your user agent?",
           "screenshot", "what is the path of the package that you would like to have removed?",
           "are you the owner of this package?", "editor and settings", "logs",
           "does this issue reproduce at the latest version of golang.org/x/vuln?",
           "go programming experience", "other languages experience", "related idea",
           "has this idea, or one like it, been proposed before?", "does this affect error handling?",
           "is this about generics?", "is this change backward compatible?",
           "what version of go are you using (`go version`)?", "does this issue reproduce with the latest release?",
           "what operating system and processor architecture are you using (`go env`)?"},
    "open-webui": {"before submitting", "installation method", "open webui version", "operating system",
                   "browser", "ollama version", "logs, screenshots, and config", "check existing issues",
                   "confirmation", "verify feature scope", "ollama version (if applicable)",
                   "browser (if applicable)", "logs & screenshots", "important notes", "logs and screenshots"},
    "deno": set(),
}
# 환경 정보 칸과 로그 칸
ENV_SECTIONS = {
    "ollama": ["os", "gpu", "cpu", "ollama version"],
    "go": ["go version", "output of `go env` in your module/workspace", "go env", "gopls version",
           "what version of go are you using (`go version`)?",
           "what operating system and processor architecture are you using (`go env`)?"],
    "open-webui": ["installation method", "open webui version", "operating system", "browser",
                   "ollama version", "ollama version (if applicable)", "browser (if applicable)", "environment"],
    "deno": [],
}
LOG_SECTIONS = {
    "ollama": ["relevant log output"],
    "go": ["logs"],
    "open-webui": ["logs, screenshots, and config", "logs & screenshots", "logs and screenshots"],
    "deno": [],
}

# 저장소별 라벨과 이슈 유형
LABEL_KIND = {
    "ollama": [("bug", "bug"), ("feature request", "feature")],
    "go": [("BugReport", "bug"), ("Proposal", "feature"), ("LibraryProposal", "feature"),
           ("ToolProposal", "feature"), ("FeatureRequest", "feature")],
    "open-webui": [("bug", "bug"), ("enhancement", "feature")],
    "deno": [("bug", "bug"), ("suggestion", "feature")],
}
ISSUE_TYPE_KIND = {"bug": "bug", "feature": "feature", "feat": "feature", "suggestion": "feature", "task": "other"}


def load_templates():
    out = {}
    for full, short in REPO_SHORT.items():
        with open(f"data/templates_{full.replace('/', '_')}.json", encoding="utf-8") as f:
            cur = json.load(f)
        cur.update(OLD_TEMPLATES.get(short, {}))
        out[short] = {name: [_norm(h) for h in heads] for name, heads in cur.items()}
    return out


TEMPLATES = load_templates()

HEADING_RE = re.compile(r"^#{1,3}\s+(.+?)\s*$", re.M)
# 코드 블록 밖 로그와 스택트레이스
LOG_LINE_RE = re.compile(
    r"^[ \t]*(?:"
    r"\d{4}[-/]\d{2}[-/]\d{2}[ T]\d{2}:\d{2}|\d{2}:\d{2}:\d{2}[.,]\d+|\[?\d{2}:\d{2}:\d{2}\]?\s"
    r"|\[?(?:INFO|DEBUG|WARN(?:ING)?|ERROR|TRACE|FATAL|CRITICAL)\]?[ :\]]"
    r"|[\w./-]+\s*[:=]\s*[\w./:\-+\[\]]+[ \t]*$"
    r"|at [\w.$<>]+\(|File \"[^\"]+\", line \d+|Traceback \(most recent call last\)|goroutine \d+ \["
    r"|[-=_*#]{5,}[ \t]*\w*[ \t]*[-=_*#]*[ \t]*$"
    r"|[$>%#]\s+\S|>>>\s|PS [A-Z]:\\|[A-Za-z]:\\\S+>"                                      # 셸 프롬프트
    r"|time=\d|level=\w+ msg=|llama_|ggml_|load_tensors:|print_info:"                       # ollama/llama.cpp 로그
    r").*$", re.M)


def split_sections(body):
    # 마크다운 제목으로 분할, 첫 제목 앞의 본문은 빈 키
    parts = HEADING_RE.split(body)
    out = [("", parts[0])]
    for i in range(1, len(parts), 2):
        out.append((_norm(parts[i]), parts[i + 1]))
    return out


def match_template(headings, repo):
    # 양식 제목 두 개 이상 일치 시 매칭 (제목이 하나면 한 개)
    hs = set(headings)
    best, best_n = "", 0
    for name, theads in TEMPLATES[repo].items():
        n = len(hs & set(theads))
        need = 1 if len(theads) == 1 else 2
        if n >= need and n > best_n:
            best, best_n = name, n
    return best, best_n


def strip_markup(t):
    t = re.sub(r"<!--.*?-->", " ", t, flags=re.S)                   # 양식 안내문
    t = re.sub(r"```.*?```", " ", t, flags=re.S)
    t = re.sub(r"```.*", " ", t, flags=re.S)                         # 닫히지 않은 코드 블록
    t = re.sub(r"`[^`\n]*`", " ", t)
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", t)
    t = re.sub(r"<img[^>]*>", " ", t, flags=re.I)
    t = re.sub(r"<[^>\n]{1,80}>", " ", t)
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)                   # 링크의 표시 텍스트 유지
    t = re.sub(r"https?://\S+", " ", t)                              # 표시 텍스트 없는 URL
    t = re.sub(r"_No response_", " ", t)
    t = re.sub(r"^\s*>.*$", " ", t, flags=re.M)                      # 인용문
    t = LOG_LINE_RE.sub(" ", t)                                      # 코드 블록 밖 로그와 스택트레이스
    t = re.sub(r"^\s*-\s*\[[ xX]\].*$", " ", t, flags=re.M)
    t = re.sub(r"^\s*[-*]\s*$", " ", t, flags=re.M)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n\s*\n+", "\n", t)
    return t.strip()


def human_text(body, repo):
    # 메타 필드를 뺀 본문과 필터 전 제목 목록
    secs = split_sections(body)
    heads = [h for h, _ in secs if h]
    meta = META_SECTIONS[repo] | META_COMMON
    keep = [v for h, v in secs if h not in meta]
    return strip_markup("\n".join(keep)), heads


def section_filled(body, names):
    secs = dict(split_sections(body))
    n = 0
    for k in names:
        v = secs.get(k, "")
        v = re.sub(r"```\w*|```|_No response_", "", v).strip()
        if len(v) > 0:
            n += 1
    return n


def has_log(body, repo):
    secs = dict(split_sections(body))
    for k in LOG_SECTIONS[repo]:
        s = re.sub(r"```\w*|```|_No response_", "", secs.get(k, ""))
        if len(s.strip()) > 20:
            return 1
    return 0


def ascii_ratio(s):
    letters = [c for c in s if c.isalpha()]
    if not letters:
        return np.nan
    return sum(c.isascii() for c in letters) / len(letters)


def kind_of(repo, tmpl, issue_type, labels):
    k = TEMPLATE_KIND[repo].get(tmpl)
    if k:
        return k, "template"
    k = ISSUE_TYPE_KIND.get(str(issue_type).lower())
    if k:
        return k, "issue_type"
    labs = str(labels).split("|")
    for lab, kk in LABEL_KIND[repo]:
        if lab in labs:
            return kk, "label"
    return "other", "none"


def build(path=DATA):
    d = pd.read_csv(path, low_memory=False)
    d["body"] = d["body"].fillna("")
    d["title"] = d["title"].fillna("")
    d["repo_short"] = d["repo"].map(REPO_SHORT)

    texts, heads_all, tmpl, tmpl_n = [], [], [], []
    for body, repo in zip(d["body"], d["repo_short"]):
        t, heads = human_text(body, repo)
        name, n = match_template(heads, repo)
        texts.append(t)
        heads_all.append(heads)
        tmpl.append(name)
        tmpl_n.append(n)
    d["text"] = texts
    d["matched_template"] = tmpl
    d["uses_template"] = (d["matched_template"] != "").astype(int)
    d["n_headings"] = [len(h) for h in heads_all]
    # 양식에 없는 제목을 붙인 본문, Deno는 전체 해당
    tset = {r: set().union(*TEMPLATES[r].values()) if TEMPLATES[r] else set() for r in REPO_SHORT.values()}
    d["self_structured"] = [int(any(h not in tset[r] for h in hs)) for hs, r in zip(heads_all, d["repo_short"])]

    kinds = [kind_of(r, t, it, lb) for r, t, it, lb in
             zip(d["repo_short"], d["matched_template"], d["issue_type"].fillna(""), d["labels"].fillna(""))]
    d["kind"] = [k for k, _ in kinds]
    d["kind_source"] = [s for _, s in kinds]

    d["ex_maintainer"] = d["author_association"].isin(MAINTAINER).astype(int)
    d["ex_bot"] = d["author_is_bot"].astype(str).str.lower().eq("true").astype(int)
    d["ascii_ratio"] = (d["title"] + " " + d["text"]).map(ascii_ratio)
    d["ex_non_english"] = (d["ascii_ratio"] < 0.9).astype(int)
    d["n_words"] = d["text"].str.split().str.len().fillna(0).astype(int)
    d["ex_too_short"] = (d["n_words"] < 3).astype(int)
    d["dup"] = (d["state_reason"] == "duplicate").astype(int)
    # 일반 계정으로 표시되는 gopherbot의 자동 생성 이슈 제외
    d["ex_auto"] = d["body"].str.contains(
        r"Issue created automatically to collect these failures|requested issue #\d+ to be considered for backport",
        regex=True).astype(int)
    d["excluded"] = ((d["ex_maintainer"] + d["ex_bot"] + d["ex_non_english"] + d["ex_too_short"] + d["ex_auto"]) > 0).astype(int)

    d["has_code"] = d["body"].str.contains("```", regex=False).astype(int)
    d["n_code_blocks"] = d["body"].str.count("```") // 2
    d["has_log"] = [has_log(b, r) for b, r in zip(d["body"], d["repo_short"])]
    d["env_filled"] = [section_filled(b, ENV_SECTIONS[r]) for b, r in zip(d["body"], d["repo_short"])]
    d["n_images"] = d["body"].str.count(r"!\[[^\]]*\]\(|<img\b")
    d["n_links"] = d["body"].str.count(r"https?://")
    d["title_words"] = d["title"].str.split().str.len().fillna(0).astype(int)
    d["log_words"] = np.log1p(d["n_words"])
    d["is_contributor"] = (d["author_association"] == "CONTRIBUTOR").astype(int)

    # 보조 지표로 쓴 VADER 부정 점수
    try:
        from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
        sia = SentimentIntensityAnalyzer()
        d["vader_compound"] = [sia.polarity_scores(t[:5000])["compound"] if t else 0.0 for t in d["text"]]
        d["vader_neg"] = [sia.polarity_scores(t[:5000])["neg"] if t else 0.0 for t in d["text"]]
    except ImportError:
        d["vader_compound"] = np.nan
        d["vader_neg"] = np.nan

    d["created_dt"] = pd.to_datetime(d["created_at"], utc=True)
    d["month"] = d["created_at"].str[:7]
    d["weekend"] = (d["created_dt"].dt.day_of_week >= 5).astype(int)
    d["hour_utc"] = d["created_dt"].dt.hour
    h = d["first_any_hours"]
    d["responded"] = h.notna().astype(int)
    d["resp_24h"] = (h <= 24).astype(int)
    d["resp_7d"] = (h <= 24 * 7).astype(int)
    d["resp_30d"] = (h <= 24 * 30).astype(int)
    d["log_hours"] = np.log10(h + 1 / 60)                      # 로그 변환 전 1분 추가
    hm = d["first_maint_hours"]
    d["maint_7d"] = (hm <= 24 * 7).astype(int)
    d["log_hours_maint"] = np.log10(hm + 1 / 60)
    return d


def load_prepared(path=OUT):
    return pd.read_csv(path, low_memory=False)


def summary(d):
    pd.set_option("display.width", 200)
    print(f"전체 {len(d)}건, 관찰 시간 최소 {d['observed_hours'].min():.0f}시간 (30일 = 720시간)")
    print("\n[제외 플래그] 레포별 건수")
    print(d.groupby("repo_short")[["ex_maintainer", "ex_bot", "ex_auto", "ex_non_english", "ex_too_short", "excluded", "dup"]].sum())
    base = d[d["excluded"] == 0]
    print(f"\n[분석 대상] 제외 후 {len(base)}건, 중복 제외 시 {len(base[base['dup'] == 0])}건")
    print(base.groupby("repo_short").size())
    print("\n[템플릿 매칭]")
    print(base.groupby(["repo_short", "matched_template"]).size())
    print("\n[이슈 종류] (판정 근거)")
    print(pd.crosstab(base["repo_short"], base["kind"]))
    print(pd.crosstab(base["repo_short"], base["kind_source"]))
    print("\n[템플릿·구조화 비율 / 응답률]")
    print(base.groupby("repo_short")[["uses_template", "self_structured", "resp_24h", "resp_7d", "resp_30d"]].mean().round(3))
    print("\n[템플릿 미매칭 제목 상위] (옛 템플릿 누락 여부 점검)")
    tset = {r: set().union(*TEMPLATES[r].values()) if TEMPLATES[r] else set() for r in REPO_SHORT.values()}
    for r in ["ollama", "go", "open-webui"]:
        bodies = base.loc[base["repo_short"] == r, "body"]
        from collections import Counter
        c = Counter(h for b in bodies for h, _ in split_sections(b) if h and h not in tset[r])
        print(r, c.most_common(12))


if __name__ == "__main__":
    d = build()
    d.drop(columns=["created_dt"]).to_csv(OUT, index=False)
    print(f"저장: {OUT}")
    summary(d)
