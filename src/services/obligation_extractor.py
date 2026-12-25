"""Conservative, non-LLM suggestions from the local normalized document.

These are passages to review, not a finding that a contract was signed or a
complete list of its binding obligations. Dates are never inferred from the
document date or an unverified event.
"""
import hashlib
import re
from dataclasses import asdict, dataclass
from datetime import date

from src.utils.xml_security import parse_xml_safely

MAX_CANDIDATES = 200
MAX_PASSAGE_LENGTH = 6000

# Match duties, not merely rights or an isolated date in the preamble.
OBLIGATION = re.compile(
    r"\b(?:обязу\w*|обязан\w*|долж\w*|подлеж\w*|осуществля\w*|"
    r"производ\w*|оплачива\w*|уплачива\w*|предоставля\w*|"
    r"поставля\w*|переда\w*|направля\w*|уведомля\w*|возвраща\w*|"
    r"перечисля\w*|выполня\w*|исполня\w*)\b", re.I)
PARTIES = (
    "Покупатель|Поставщик|Заказчик|Подрядчик|Исполнитель|"
    "Арендатор|Арендодатель|Лицензиат|Лицензиар|Должник|"
    "Кредитор|Продавец|Принципал|Агент|Стороны"
)
PARTY = re.compile(r"\b(" + PARTIES + r")\b", re.I)
# Multiple standalone duties in the same paragraph remain separately reviewable.
PASSAGE_BREAK = re.compile(r"(?<=[.!?;])\s+(?=(?:" + PARTIES + r")\b)", re.I)
MONTHS = dict(zip(
    "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split(),
    range(1, 13),
))
DATE_RE = r"(?:\d{1,2}\.\d{1,2}\.\d{4}|\d{4}-\d{2}-\d{2}|\d{1,2}\s+(?:" + "|".join(MONTHS) + r")\s+\d{4})"
FIXED = re.compile(r"(?:не\s+позднее|не\s+позже|до|к)\s+(" + DATE_RE + r")\b", re.I)
RELATIVE = re.compile(
    r"\b(?:в\s+течение|не\s+позднее|не\s+позже|не\s+более|"
    r"в\s+срок\s+до|за|через)\s+\d{1,4}\s+(?:\([^)]{1,80}\)\s+)?"
    r"(?:(?:рабочих|календарных|банковских)\s+)?(?:дн\w*|сут\w*|час\w*|месяц\w*)"
    r"\s+(?:с\s+(?:момента|даты|дня)|со\s+дня|после|до)\s+(.+)", re.I)
CONDITIONAL = re.compile(
    r"\b(?:при\s+условии|в\s+случае|после|с\s+(?:момента|даты|дня)|"
    r"со\s+дня|по\s+факту)\s+(.+)", re.I)


def _parse_date(raw: str) -> date | None:
    try:
        if "." in raw:
            d, m, y = map(int, raw.split("."))
            return date(y, m, d)
        if " " in raw:
            d, m, y = raw.lower().split()
            return date(int(y), MONTHS[m], int(d))
        return date.fromisoformat(raw)
    except (ValueError, KeyError):
        return None


@dataclass(frozen=True)
class Candidate:
    candidate_id: str
    source_anchor: str
    source_title: str
    source_quote: str
    source_fingerprint: str
    party: str
    action: str
    timing_kind: str
    timing_text: str
    trigger: str | None
    due_date: str | None


def _candidate(anchor: str, title: str, quote: str, part: int = 0) -> Candidate | None:
    if not OBLIGATION.search(quote):
        return None
    parties = {m.group(1).capitalize() for m in PARTY.finditer(quote)}
    party = next(iter(parties)) if len(parties) == 1 else ""
    kind, timing, trigger, due = "unknown", "", None, None
    relative, conditional = RELATIVE.search(quote), CONDITIONAL.search(quote)
    fixed = list(FIXED.finditer(quote))
    # If both appear (e.g. conditional payment and an absolute backstop), a
    # lawyer must resolve the conflict instead of the parser choosing a date.
    if relative or conditional:
        match = relative or conditional
        kind = "conditional"
        timing = match.group(0)
        trigger = match.group(1).strip(" .;")
    elif len(fixed) == 1 and len(re.findall(DATE_RE, quote, re.I)) == 1:
        if dt := _parse_date(fixed[0].group(1)):
            kind, timing, due = "fixed", fixed[0].group(0), dt.isoformat()
    fingerprint = hashlib.sha256(quote.encode()).hexdigest()
    cid = hashlib.sha256(f"{anchor}\0{part}\0{fingerprint}".encode()).hexdigest()
    return Candidate(cid, anchor, title, quote, fingerprint, party, quote,
                     kind, timing, trigger, due)


def extract_candidates(xml: str) -> dict:
    """Extract candidates with source anchors and a visible completeness caveat."""
    root = parse_xml_safely(xml)
    tree = root.getroottree()
    passages = []
    for clause in root.findall(".//clauses/clause"):
        title = clause.findtext("title", default="").strip()
        # Нумерованные условия и изменения могут целиком стать заголовком DOCX.
        heading = clause.find("title")
        if heading is not None and OBLIGATION.search(title) and (
            PARTY.search(title) or FIXED.search(title) or RELATIVE.search(title) or CONDITIONAL.search(title)
        ):
            passages.append((tree.getpath(heading), title, title))
        for paragraph in clause.findall("./content/paragraph"):
            text = "".join(paragraph.itertext()).strip()
            if text:
                passages.append((tree.getpath(paragraph), title, text))
    for table in root.findall(".//tables/table"):
        for row in table.findall("./row"):
            cells = ["".join(cell.itertext()).strip() for cell in row.findall("./cell")]
            if any(cells):
                passages.append((tree.getpath(row), "Таблица, строка", " | ".join(cells)))

    out, omitted = [], 0
    for anchor, title, quote in passages:
        for part, fragment in enumerate(PASSAGE_BREAK.split(quote)):
            if len(fragment) > MAX_PASSAGE_LENGTH:
                omitted += 1
                continue
            if candidate := _candidate(anchor, title, fragment, part):
                if len(out) >= MAX_CANDIDATES:
                    omitted += 1
                else:
                    out.append(asdict(candidate))
    return {
        "candidates": out,
        "passages_count": len(passages),
        "omitted_passages": omitted,
        "warning": (
            "Черновые предложения по распознанному тексту (не полный реестр). "
            "Проверьте исходный документ, факт подписания и действующую редакцию. "
            "Сроки по событиям устанавливаются только после их подтверждения."
        ),
    }
