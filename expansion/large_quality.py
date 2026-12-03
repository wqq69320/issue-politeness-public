# 응답과 무관한 본문 제외 기준
import re
from bulk_eligibility import clean_body, language_of_clean_text

HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")
SIYUAN_METADATA = {
    "运行信息", "版本环境", "日志文件", "截图或屏幕录制展示", "runtime information",
    "version environment", "log file", "screenshot or screen recording presentation",
}
HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
ENGLISH_WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
FLUTTER_GENERATED = re.compile(
    r"(?:% flutter run\b|Launching lib/|Waiting for connection from debug service|"
    r"This app is linked to the debug service|Debug service listening on|Flutter run key commands\.|"
    r"[rR] Hot (?:reload|restart)\.|h List all available interactive commands\.|"
    r"d Detach \(|c Clear the screen|q Quit \(|A Dart VM Service on Chrome is available|"
    r"Starting application from main method|The Flutter DevTools debugger and profiler|"
    r"https?://\S+$|TypeError: |package:\S+|dart:sdk_internal |[\[\]\w]+$)"
)
GENERIC_ERROR = "the filename, directory name, or volume label syntax is incorrect"


def _siyuan(body):
    keep, skip = [], False
    for line in body.splitlines():
        h = HEADING.match(line)
        if h:
            skip = h[1].strip().casefold() in SIYUAN_METADATA
        if not skip:
            keep.append(line)
    content = "\n".join(keep)
    cleaned = clean_body(content)
    if cleaned.strip().rstrip(".").casefold() == GENERIC_ERROR:
        return "siyuan_verbatim_windows_error_only"
    han = len(HAN.findall(cleaned))
    missing = len(keep) != len(body.splitlines()) and language_of_clean_text(cleaned) != "en"
    mixed = han >= 30 and han >= .25*sum(ch.isalpha() for ch in cleaned)
    if missing or mixed:
        # 짧아도 의미가 분명한 영어 문단 유지
        words_in_english_parts = 0
        for para in re.split(r"\n\s*\n",content):
            if HAN.search(para):
                continue
            prose = clean_body(para)
            count = len(ENGLISH_WORD.findall(prose))
            if count >= 5 and language_of_clean_text(prose) == "en":
                words_in_english_parts += count
                if count >= 28 or words_in_english_parts >= 38:
                    return ""
        if missing:
            return "siyuan_no_english_after_diagnostic_sections"
        return "siyuan_chinese_narrative_with_short_english_fragments"
    return ""


def screen_large(row):
    repo, body = row.get("repo","").lower(), row.get("body") or ""
    if repo == "siyuan-note/siyuan":
        return _siyuan(body)
    if repo == "dart-lang/sdk" and "Flutter run key commands." in body and "dart:sdk_internal " in body:
        lines = [s.strip() for s in body.splitlines() if s.strip()]
        if lines and lines[0].startswith("% flutter run ") and all(FLUTTER_GENERATED.match(s) for s in lines):
            return "dart_flutter_terminal_output_only"
    return ""
