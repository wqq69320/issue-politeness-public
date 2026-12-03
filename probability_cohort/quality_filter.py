import re

from bulk_eligibility import clean_body, language_of_clean_text
from large_quality import screen_large

GITEA_ATTRIBUTION = re.compile(r"^\s*_Original issue by [^\n]{1,160}? on 20\d\d-\d\d-\d\dT", re.I)
GITEA_LINK = re.compile(r"\[Original issue on Gitea\]\(https?://", re.I)
PURE_PLACEHOLDER = re.compile(r"\s*(?:to be filled(?: in)?|to be completed)\s*[.。]?\s*", re.I)
BILINGUAL_FORM = re.compile(r"^#{1,6}\s+(?:Issue Type / 问题类型|Feature Area / 功能区域)\s*$", re.M | re.I)
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*$",re.M)
HUMAN_FIELDS = {'issue description / 问题描述','detailed description / 详细描述','reproduction steps / 复现步骤'}
OPTIONAL_TEXT_FIELDS = {'log file / 日志文件', 'screenshots or videos / 截图或视频'}
FORM_HEADS = HUMAN_FIELDS | OPTIONAL_TEXT_FIELDS | {'issue type / 问题类型','android version / android 版本','launcher version / 启动器版本','device information / 设备信息','feature area / 功能区域'}
ATTACHMENT = re.compile(r'!?\[[^\]\n]*\]\(https?://[^)]+\)|https?://\S+|<img\b[^>]*>',re.I)
EMPTY_FIELD = re.compile(r"(?:title|same as title|see title|as title|n/?a|no response|none|to be filled(?: in)?)\s*\.?$", re.I)
MARKDOWN_FIELD = re.compile(r"^\s*(?P<fence>`{3,}|~{3,})\s*(?:markdown|md|text|plaintext)?[ \t]*\n(?P<text>.*?)\n[ \t]*(?P=fence)\s*$", re.S | re.I)

def form_prose(body):
    # 양식 제목·선택 항목을 뺀 작성자 본문, 모르는 양식은 None
    if not BILINGUAL_FORM.search(body):
        return None
    heads=[h for h in HEADING.finditer(body) if h.group(1).strip().casefold() in FORM_HEADS]
    fields=[]
    secondary=[]
    seen=False
    for i,head in enumerate(heads):
        name=head.group(1).casefold().strip()
        if name not in HUMAN_FIELDS | OPTIONAL_TEXT_FIELDS:
            continue
        seen |= name in HUMAN_FIELDS
        end=heads[i+1].start() if i+1<len(heads) else len(body)
        value=body[head.end():end].strip()
        # render: markdown 필드의 바깥 코드 펜스 해제
        block=MARKDOWN_FIELD.fullmatch(value)
        if block:
            value=block['text']
        if name in OPTIONAL_TEXT_FIELDS:
            # 첨부 칸의 짧은 평문은 본문으로 취급
            value=ATTACHMENT.sub(' ',value).strip()
            if len(value)>180 or len(value.splitlines())>2 or not re.search(r'[A-Za-z]{3}|[\u3400-\u9fff]{2}',value):
                continue
        value=clean_body(value).strip()
        if value and not EMPTY_FIELD.fullmatch(value.strip('_* ')):
            (fields if name in HUMAN_FIELDS else secondary).append(value)
    return ' '.join(fields + secondary) if seen else None

def screen_reason(row):
    body=row.get('body') or ''
    if row.get("repo","").lower()=="bryntum/bryntum" and re.match(
        r"\s*(?:\[forum post\]\(https?://forum\.bryntum\.com/|reported by (?:a |the )?client\s*:)",body,re.I):
        return "relayed_forum_or_client_report"
    if GITEA_ATTRIBUTION.search(body) and GITEA_LINK.search(body):
        return 'imported_prior_tracker_issue'
    if PURE_PLACEHOLDER.fullmatch(body):
        return 'placeholder_only_body'
    prose=form_prose(body)
    if prose is not None:
        if not prose:
            return 'form_metadata_only'
        if language_of_clean_text(prose) != 'en':
            return 'form_prose_non_english'
    return screen_large(row)
