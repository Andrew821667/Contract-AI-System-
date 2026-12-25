"""Conservative, read-only map of explicitly numbered contractual conditions.

No model call. Human-confirmed applicability is a scenario, not signature
verification. Unrecognized or structurally ambiguous terms remain unresolved.
"""
from dataclasses import dataclass
from datetime import date
import re
from typing import Dict, List, Optional

from lxml import etree

from src.utils.xml_security import XMLSecurityError, parse_xml_safely


_NUMBER = r"\d{1,3}(?:\.\d{1,3}){0,3}"
_PREFIX = re.compile(rf"^\s*({_NUMBER})\.?[\s\u00a0]+(.+)$", re.S)
_TARGET = rf"(?:пункт\s+|п\.\s*)({_NUMBER})\.?\s*(?:основного\s+)?(?:договора\s+)?"
_REPLACE = re.compile(
    rf"\b{_TARGET}(?:изложить|излагается|изложен)\s+в\s+(?:(?:следующей|новой)\s+)?редакции\s*[:—–-]?\s*(.*)$",
    re.I | re.S,
)
_REPLACE_FIRST = re.compile(
    rf"\bизложить\s+{_TARGET}в\s+(?:(?:следующей|новой)\s+)?редакции\s*[:—–-]?\s*(.*)$",
    re.I | re.S,
)
_REMOVE = re.compile(
    rf"\b{_TARGET}(?:исключить|исключается|признать\s+утратившим\s+силу|призна[её]тся\s+утратившим\s+силу)\s*[.!]?\s*$",
    re.I,
)
_REMOVE_FIRST = re.compile(rf"\bисключить\s+{_TARGET}[.!]?\s*$", re.I)
_DRAFT = re.compile(r"\bпроект\b|\bне\s+подписан\w*\b|\bбез\s+подпис[ией]+\b", re.I)
_CONDITIONAL_CHANGE = re.compile(r"\b(?:только\s+для|исключительно\s+для|в\s+части\s+поставки|при\s+условии|в\s+случае|для\s+партии)\b", re.I)
_SIGNED = re.compile(r"\bподписан[оаы]?\s+(?:обеими\s+сторонами|сторонами)\b|\bдата\s+подписания\s*[:–—-]\s*\d{2}\.\d{2}\.\d{4}", re.I)


@dataclass(frozen=True)
class TermDocument:
    id: str
    file_name: str
    relation: str
    xml: Optional[str]
    ambiguous: bool = False


@dataclass(frozen=True)
class TermConfirmation:
    status: str = "unknown"
    effective_from: Optional[date] = None


def _fragments(xml: str) -> List[dict]:
    root = parse_xml_safely(xml)
    if root.tag != "contract":
        raise ValueError("unsupported normalized contract format")
    out = []
    for i, clause in enumerate(root.findall("./clauses/clause"), 1):
        title = clause.findtext("title", "").strip()
        base = f"/contract/clauses/clause[{i}]"
        if title:
            out.append({"text": title, "xpath": base + "/title", "kind": "title", "section": i})
        for j, p in enumerate(clause.findall("./content/paragraph"), 1):
            value = "".join(p.itertext()).strip()
            if value:
                out.append({"text": value, "xpath": base + f"/content/paragraph[{j}]", "kind": "paragraph", "section": i})
    for i, table in enumerate(root.findall("./tables/table"), 1):
        for j, row in enumerate(table.findall("row"), 1):
            cells = ["".join(c.itertext()).strip() for c in row.findall("cell")]
            if any(cells):
                out.append({"text": " | ".join(cells), "xpath": f"/contract/tables/table[{i}]/row[{j}]", "kind": "table", "section": -i})
    return out


def _base_fragments(fragments: List[dict]) -> List[dict]:
    """Keep headings and their unnumbered body together; never map a bare section label."""
    out = []
    i = 0
    while i < len(fragments):
        current = fragments[i]
        if current['kind'] == 'title' and _PREFIX.match(current['text']):
            end = i + 1
            while end < len(fragments) and fragments[end]['section'] == current['section']:
                end += 1
            body = fragments[i + 1:end]
            if body and not any(_PREFIX.match(f['text']) for f in body):
                out.append({**current, 'text': '\n'.join(f['text'] for f in fragments[i:end]),
                            'xpath': current['xpath'].removesuffix('/title'), 'kind': 'section'})
                i = end
                continue
            if body or len(current['text'].split()) <= 3:
                current = {**current, 'kind': 'heading_only'}
        out.append(current)
        i += 1
    return out


def _source(doc: TermDocument, fragment: dict) -> dict:
    return {"document_id": doc.id, "file_name": doc.file_name, "xpath": fragment["xpath"], "quote": fragment["text"]}


def _change(fragment: dict):
    text = fragment["text"]
    if match := (_REMOVE.search(text) or _REMOVE_FIRST.search(text)):
        return match[1], "remove", None
    if match := (_REPLACE.search(text) or _REPLACE_FIRST.search(text)):
        value = match[2].strip()
        quoted = re.fullmatch(r'«(.+)»[.!]?', value, re.S)
        if quoted:
            value = quoted[1]
        if value:
            return match[1], "replace", value
    return None


def build_effective_terms(
    documents: List[TermDocument], confirmations: Dict[str, TermConfirmation], as_of: date
) -> dict:
    """Produce source-linked candidates and conditional effective clauses."""
    docs, groups, unresolved = [], {}, []
    fragment_count, text_count = 0, 0
    warnings = []
    for pos, doc in enumerate(documents):
        confirmation = confirmations.get(doc.id, TermConfirmation())
        try:
            fragments = _fragments(doc.xml) if doc.xml else []
        except (ValueError, TypeError, etree.XMLSyntaxError, XMLSecurityError):
            # Never turn invalid/partial XML into a complete legal conclusion.
            fragments = []
        fragment_count += len(fragments)
        text_count += sum(len(f['text']) for f in fragments)
        if fragment_count > 2000 or text_count > 1_000_000:
            raise ValueError("Группа содержит слишком много текста для карты; разделите документы для проверки")
        text = "\n".join(f["text"] for f in fragments)
        if pos == 0:
            fragments = _base_fragments(fragments)
        hint = "draft_indicated" if _DRAFT.search(doc.file_name + "\n" + text) else (
            "signature_declared" if _SIGNED.search(text) else "unknown"
        )
        status = confirmation.status
        if status == "unknown" and hint == "draft_indicated":
            status = "draft_suspected"
        if status == "confirmed" and (not confirmation.effective_from or confirmation.effective_from > as_of):
            status = "future" if confirmation.effective_from else "unknown"
        if status == "confirmed" and hint == "draft_indicated":
            # Conflicting textual marker: require manual clarification, not automatic precedence.
            status = "unknown"
            warnings.append(f"{doc.file_name}: в тексте есть признаки проекта; подтверждение применимости требует уточнения.")
        docs.append({"id": doc.id, "file_name": doc.file_name, "relation": doc.relation,
                     "hint": hint, "status": status, "effective_from": confirmation.effective_from,
                     "has_text": bool(fragments), "ambiguous": doc.ambiguous})
        if not fragments:
            warnings.append(f"{doc.file_name}: исходный текст недоступен или не распознан.")
        if status in {"unknown", "draft_suspected"}:
            warnings.append(f"{doc.file_name}: применимость не подтверждена юристом.")
        if status == "confirmed" and doc.ambiguous:
            warnings.append(f"{doc.file_name}: несколько связей или вложенное изменение; область применимости требует ручной проверки.")

        for f in fragments:
            change = _change(f) if pos and doc.relation == 'supplementary_agreement' else None
            if change and _CONDITIONAL_CHANGE.search(f['text']):
                change = None
            number = None
            action, value = "base", f["text"]
            if change:
                number, action, value = change
            elif pos == 0 and f["kind"] not in {"table", "heading_only"}:
                if match := _PREFIX.match(f["text"]):
                    number, value = match[1], match[2]
            candidate = {"source": _source(doc, f), "document_status": status, "action": action,
                         "text": value, "effective_from": confirmation.effective_from,
                         "state": "unconfirmed" if status == "unknown" else status,
                         "ambiguous": doc.ambiguous}
            if number is not None:
                groups.setdefault(number, []).append(candidate)
            else:
                # Preserve unnumbered paragraphs and table rows instead of inventing a target clause.
                unresolved.append(candidate)

    clauses = []
    for number, candidates in sorted(groups.items(), key=lambda pair: tuple(map(int, pair[0].split('.')))):
        confirmed = [c for c in candidates if c["document_status"] == "confirmed" and not c["ambiguous"]]
        baseline = [c for c in confirmed if c["action"] == "base"]
        changes = [c for c in confirmed if c["action"] != "base"]
        state, current = "unconfirmed", None
        if len(baseline) != 1:
            if len(baseline) > 1 or changes:
                state = "conflict"
                warnings.append(f"Пункт {number}: нет единственного подтверждённого исходного условия.")
        elif any(c["effective_from"] < baseline[0]["effective_from"] for c in changes):
            state = "conflict"
            warnings.append(f"Пункт {number}: изменение датировано до применимости исходного договора.")
        else:
            latest = max((c["effective_from"] for c in changes), default=None)
            winners = [c for c in changes if c["effective_from"] == latest] if latest else baseline
            if len(winners) != 1:
                state = "conflict"
                warnings.append(f"Пункт {number}: несколько подтверждённых изменений с одной датой; приоритет не установлен.")
            else:
                winner = winners[0]
                state = "cancelled" if winner["action"] == "remove" else "active"
                current = winner["source"]
                for c in confirmed:
                    c["state"] = state if c is winner else "superseded"
        if state == "conflict":
            for c in confirmed:
                c["state"] = "conflict"
        clauses.append({"number": number, "state": state, "current_source": current, "versions": candidates})

    if unresolved:
        warnings.append("Нераспознанные, ненумерованные и условия отдельных спецификаций сохранены отдельно; автоматическая замена по ним не выполняется.")
    if not clauses:
        warnings.append("Явно пронумерованные условия не найдены.")
    return {"as_of": as_of, "documents": docs, "clauses": clauses, "unresolved": unresolved,
            "warnings": warnings, "requires_review": bool(warnings), "scope": "explicit_numbered_clauses"}
