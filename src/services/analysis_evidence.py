"""Read-only evidence for saved analysis results; no model calls."""
from collections import defaultdict
from hashlib import sha256
import json
import re
from typing import Any

from lxml import etree
from sqlalchemy.orm import Session

from src.core.graph_rag.extraction.reference_extractor import NPA_CODES, ReferenceExtractor
from src.core.graph_rag.models import GraphDocument, GraphNode
from src.models.analyzer_models import ContractRisk
from src.models.database import AnalysisResult
from src.utils.xml_security import XMLSecurityError, parse_xml_safely

EVIDENCE_KEY = 'analysis_evidence_v1'
MAX_XML_BYTES = 8 * 1024 * 1024
MAX_QUOTE = 6000
MAX_UNITS_RETURNED = 500
MAX_CITATIONS = 20

# Restrict lexical matching to actual code documents, never introductions/amending laws.
CODE_TITLE = {
    'ГК РФ': r'гражданск\w+\s+кодекс',
    'ГПК РФ': r'гражданск\w+\s+процессуальн\w+\s+кодекс',
    'АПК РФ': r'арбитражн\w+\s+процессуальн\w+\s+кодекс',
    'ТК РФ': r'трудов\w+\s+кодекс',
    'НК РФ': r'налогов\w+\s+кодекс',
    'ЗК РФ': r'земельн\w+\s+кодекс',
    'УК РФ': r'уголовн\w+\s+кодекс',
    'КоАП РФ': r'кодекс\s+российск\w+\s+федерац\w+\s+об\s+административн\w+\s+правонарушен\w+|\bкоап\b',
    'БК РФ': r'бюджетн\w+\s+кодекс',
    'ЖК РФ': r'жилищн\w+\s+кодекс',
    'СК РФ': r'семейн\w+\s+кодекс',
}
CODE_ALIASES = {k.casefold(): v for k, v in NPA_CODES.items()}
SAFE_SOURCE = re.compile(r'https://(?:www\.)?consultant\.ru/document/cons_doc_LAW_\d+/?\Z', re.I)


def as_dict(value: Any) -> dict:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            data = json.loads(value)
        except (ValueError, TypeError):
            return {}
        return data if isinstance(data, dict) else {}
    return {}


def xml_digest(xml: Any) -> str | None:
    if not isinstance(xml, str) or not xml:
        return None
    encoded = xml.encode('utf-8')
    if len(encoded) > MAX_XML_BYTES:
        return None
    return sha256(encoded).hexdigest()


def source_units(xml: str) -> dict[str, dict] | None:
    """Independent inventory of the normalized contract XML, not the LLM prompt."""
    if xml_digest(xml) is None:
        return None
    try:
        root = parse_xml_safely(xml)
    except (ValueError, etree.LxmlError, XMLSecurityError):
        return None
    if root.tag != 'contract' or root.find('./clauses') is None:
        return None

    units = {}
    for i, elem in enumerate(root.findall('./clauses/clause'), 1):
        content = elem.find('./content')
        if content is not None:
            # Paragraph separators reflect structure, not an invented model excerpt.
            parts = [''.join(p.itertext()) for p in content.findall('./paragraph')]
            if not parts:
                parts = [''.join(content.itertext())]
        else:
            parts = [''.join(elem.itertext())]
        quote = '\n'.join(parts)
        if not quote.strip():
            heading = elem.findtext('title') or ''
            if not heading.strip():
                continue
            parts = [heading.strip()]
            quote = parts[0]
        xpath = f'/clauses/clause[{i}]'
        units[xpath] = {
            'xpath': xpath, 'id': elem.get('id', f'clause_{i}'), 'number': i,
            'title': elem.findtext('title') or f'Пункт {i}', 'quote': quote,
            'analysis_text': '\n'.join(p for p in parts if p),
            'kind': 'clause',
        }

    next_number = len(root.findall('./clauses/clause')) + 1
    for table_idx, table in enumerate(root.findall('./tables/table'), 1):
        rows = table.findall('./row')
        for row_idx, row in enumerate(rows, 1):
            # Preserve the exact cell texts; a newline displays a cell boundary.
            cells = [''.join(cell.itertext()) for cell in row.findall('./cell')]
            if not any(cell.strip() for cell in cells):
                continue
            # Match the deterministic table representation sent to the model.
            row_text = ' | '.join(' '.join(cell.itertext()).strip() for cell in row.findall('./cell'))
            if row_idx > 1:
                header = [' '.join(cell.itertext()).strip() for cell in rows[0].findall('./cell')]
                if any(header):
                    row_text = 'Заголовки: ' + ' | '.join(header) + '\nДанные: ' + row_text
            xpath = f'/tables/table[{table_idx}]/row[{row_idx}]'
            units[xpath] = {
                'xpath': xpath, 'id': f'table_{table_idx}_row_{row_idx}',
                'number': next_number, 'title': f'Таблица {table_idx}, строка {row_idx}',
                'quote': '\n'.join(cells), 'kind': 'table_row', 'analysis_text': row_text,
            }
            next_number += 1
    return units


def canonical_path(path: Any) -> str | None:
    """Only exact normalized paths, never evaluate a model-supplied XPath."""
    if not isinstance(path, str):
        return None
    if path.startswith('/contract/'):
        path = path[len('/contract'):]
    if re.fullmatch(r'/clauses/clause\[[1-9]\d*\]|/tables/table\[[1-9]\d*\]/row\[[1-9]\d*\]', path):
        return path
    return None


def _same_unit(unit: dict, item: dict, *, source: bool) -> bool:
    id_key, num_key = ('id', 'number') if source else ('clause_id', 'clause_number')
    return (str(item.get(id_key)) == unit['id'] and
            type(item.get(num_key)) is int and item[num_key] == unit['number'])


def _raw_citation(value: Any) -> list[str]:
    """Retain unverified model citation text without treating it as a source."""
    items = value if isinstance(value, list) else [value]
    raw = []
    for item in items[:MAX_CITATIONS]:
        if isinstance(item, str) and item.strip():
            raw.append(item.strip()[:2000])
        elif isinstance(item, dict):
            # RAG source dictionaries are not evidence merely by having a URL.
            for field in ('legal_basis', 'citation', 'reference', 'title', 'source_url'):
                if isinstance(item.get(field), str) and item[field].strip():
                    if field == 'source_url' and not SAFE_SOURCE.fullmatch(item[field]):
                        continue
                    raw.append(item[field].strip()[:2000])
    return list(dict.fromkeys(raw))[:MAX_CITATIONS]


def capture_snapshot(xml: str, clauses: list, analyses: list, full_text: Any, risks: list[ContractRisk]) -> dict:
    """Bind only unambiguous per-clause results to the original XML inventory."""
    units = source_units(xml)
    digest = xml_digest(xml)
    if units is None:
        return {'xml_sha256': digest, 'coverage': {'status': 'unknown'}, 'citations': {}, 'risk_paths': {}}

    extracted = defaultdict(list)
    responses = defaultdict(list)
    for item in clauses if isinstance(clauses, list) else []:
        if isinstance(item, dict) and (path := canonical_path(item.get('xpath') or item.get('path'))):
            extracted[path].append(item)
    unmatched = 0
    for item in analyses if isinstance(analyses, list) else []:
        if not isinstance(item, dict) or (path := canonical_path(item.get('clause_xpath'))) not in units:
            unmatched += 1
            continue
        responses[path].append(item)

    statuses = []
    raw_risks = defaultdict(list)
    extracted_count = checked_count = missing_count = failed_count = ambiguous_count = 0
    for path, unit in units.items():
        src = extracted[path]
        matches = responses[path]
        if len(src) == 1 and _same_unit(unit, src[0], source=True):
            extracted_count += 1
            if str(src[0].get('text') or '').strip() != unit['analysis_text'].strip():
                status = 'incomplete_text'
            elif len(matches) > 1:
                status = 'ambiguous'
            elif not matches:
                status = 'not_checked'
            else:
                item = matches[0]
                if not _same_unit(unit, item, source=False):
                    status = 'ambiguous'
                elif item.get('analysis_status') != 'ok' or not isinstance(item.get('risks'), list):
                    status = 'failed'
                elif any(not isinstance(r, dict) for r in item['risks']):
                    status = 'failed'
                else:
                    status = 'checked'
                    for raw in item['risks']:
                        key = (path, raw.get('title'), raw.get('description'))
                        if isinstance(key[1], str) and isinstance(key[2], str):
                            raw_risks[key].append(raw)
        elif src or matches:
            status = 'ambiguous'
        else:
            status = 'not_extracted'
        if status == 'checked':
            checked_count += 1
        elif status == 'failed':
            failed_count += 1
        elif status == 'ambiguous':
            ambiguous_count += 1
        else:
            missing_count += 1
        statuses.append({'xpath': path, 'title': unit['title'][:300], 'status': status})

    # Full-text findings can have no exact clause; retain their explicit citation
    # only when they uniquely match the persisted finding's title and description.
    if isinstance(full_text, dict) and isinstance(full_text.get('risks'), list):
        for raw in full_text['risks']:
            if isinstance(raw, dict) and isinstance(raw.get('title'), str) and isinstance(raw.get('description'), str):
                raw_risks[(None, raw['title'], raw['description'])].append(raw)
    citations = {}
    risk_paths = {}
    for risk in risks:
        path = canonical_path(risk.xpath_location)
        matches = raw_risks[(path, risk.title, risk.description)]
        if len(matches) == 1:
            if path in units:
                risk_paths[str(risk.id)] = path
            refs = _raw_citation(matches[0].get('legal_basis'))
            if refs:
                citations[str(risk.id)] = refs

    coverage = {
        'status': 'complete' if units and checked_count == len(units) and not unmatched else 'partial',
        'source_units': len(units), 'extracted': extracted_count, 'checked': checked_count,
        'missing': missing_count, 'failed': failed_count, 'ambiguous': ambiguous_count,
        'unmatched_responses': unmatched,
        'units': statuses[:MAX_UNITS_RETURNED], 'units_truncated': len(statuses) > MAX_UNITS_RETURNED,
    }
    # Empty inventory is not proof of completeness.
    if not units:
        coverage = {'status': 'unknown'}
    return {'xml_sha256': digest, 'coverage': coverage, 'citations': citations, 'risk_paths': risk_paths}


def save_snapshot(db: Session, contract_id: str, analysis_id: str, xml: str,
                  clauses: list, analyses: list, full_text: Any = None) -> None:
    analysis = db.query(AnalysisResult).filter_by(id=analysis_id, contract_id=contract_id).first()
    if analysis is None:
        return
    risks = db.query(ContractRisk).filter_by(contract_id=contract_id, analysis_id=analysis_id).all()
    entities = dict(as_dict(analysis.entities))
    entities[EVIDENCE_KEY] = capture_snapshot(xml, clauses, analyses, full_text, risks)
    # Preserve the format used by the analyzer (a JSON string inside the JSON column).
    analysis.entities = json.dumps(entities, ensure_ascii=False) if isinstance(analysis.entities, str) else entities
    db.commit()


def _resolve_ref(db: Session, code: str, article: str) -> dict:
    """Confirm existence of an exact article in the active local normative graph."""
    pattern = CODE_TITLE.get(code)
    if not pattern:
        return {'status': 'unverified', 'reason': 'Неподдерживаемый тип правовой ссылки'}
    rows = (db.query(GraphNode, GraphDocument)
            .join(GraphDocument, GraphDocument.id == GraphNode.document_id)
            .filter(GraphDocument.layer == 'npa', GraphDocument.contract_id.is_(None),
                    GraphDocument.status == 'active', GraphDocument.parse_status == 'fully_parsed',
                    GraphDocument.document_type.in_(('kodeks', 'codex')),
                    GraphNode.layer == 'npa', GraphNode.node_type == 'article',
                    GraphNode.is_archived.is_(False),
                    GraphNode.number.in_((article, f'ст. {article}', f'ст.{article}')))
            .limit(100).all())
    matches = [(node, doc) for node, doc in rows if re.search(pattern, doc.title or '', re.I)
               and (node.text or '').strip()]
    if len(matches) != 1 or len(rows) == 100:
        return {'status': 'unverified', 'reason': 'Нет однозначного совпадения статьи в локальной базе'}
    node, doc = matches[0]
    # Articles may have just a heading in their own node. Give the lawyer the
    # exact first substantive direct child, or the heading if no child exists.
    child = (db.query(GraphNode).filter_by(document_id=doc.id, parent_id=node.id,
                                          layer='npa', is_archived=False)
             .filter(GraphNode.node_type.in_(('part', 'paragraph', 'clause', 'subclause')),
                     GraphNode.text != '')
             .order_by(GraphNode.position, GraphNode.id).first())
    quote = (child.text if child is not None and child.text else node.text) or ''
    if not quote.strip() or (child is None and quote.strip() == (node.title or '').strip()):
        return {'status': 'unverified', 'reason': 'Текст нормы отсутствует'}
    return {
        'status': 'verified_local', 'source_title': doc.title,
        'source_url': doc.source_file if SAFE_SOURCE.fullmatch(doc.source_file or '') else None,
        'article': article, 'edition_date': doc.edition_date.date().isoformat() if doc.edition_date else None,
        'quote': quote[:MAX_QUOTE], 'quote_truncated': len(quote) > MAX_QUOTE,
        'reason': 'Статья найдена в активной локальной базе; применимость и актуальность редакции не подтверждены',
    }


def legal_references(db: Session, risk: ContractRisk, captured: Any, cache: dict) -> list[dict]:
    extractor = ReferenceExtractor()
    raw = _raw_citation(captured) + _raw_citation(risk.rag_sources)
    # A model may put the citation directly in the description rather than legal_basis.
    text = '\n'.join(x for x in (risk.title, risk.description, risk.consequences) if isinstance(x, str))
    for ref in extractor.extract(text[:12000]):
        if ref.ref_type == 'norm_ref':
            qualifier = re.search(r'(?:ч(?:асть|асти|\.)|п(?:ункт|ункта|\.))\s*\d+(?:\.\d+)?\s*$',
                                  text[max(0, ref.start - 40):ref.start], re.I)
            raw.append((qualifier.group(0) if qualifier else '') + ref.raw_text)
    raw = list(dict.fromkeys(raw))[:MAX_CITATIONS]
    result = []
    for claim in raw:
        refs = [ref for ref in extractor.extract(claim) if ref.ref_type == 'norm_ref']
        # Only confirm the exact article reference, not an entire explanatory
        # sentence, a range, or a finer-grained subsection claim.
        for ref in refs[:MAX_CITATIONS]:
            code = CODE_ALIASES.get((ref.norm_code or '').casefold(), ref.norm_code or '')
            if not ref.article or ref.part or ref.point:
                match = {'status': 'unverified', 'reason': 'Точная норма или её часть не подтверждена'}
            else:
                key = (code, ref.article)
                if key not in cache:
                    cache[key] = _resolve_ref(db, code, ref.article)
                match = cache[key]
            result.append({'citation': ref.raw_text, **match})
        if not refs or (len(refs) != 1 or refs[0].raw_text.strip() != claim.strip()):
            result.append({'citation': claim, 'status': 'unverified',
                           'reason': 'Полная формулировка правового основания не подтверждена'})
    unique = {}
    for item in result:
        unique.setdefault((item['citation'], item['status']), item)
    return list(unique.values())[:MAX_CITATIONS]


def build_report(db: Session, analysis: AnalysisResult, xml: str, risks: list[ContractRisk]) -> dict:
    snapshot = as_dict(as_dict(analysis.entities).get(EVIDENCE_KEY))
    digest = xml_digest(xml)
    bound = bool(digest and snapshot.get('xml_sha256') == digest)
    changed = bool(snapshot and snapshot.get('xml_sha256') != digest)
    units = source_units(xml) if not changed else None
    coverage = as_dict(snapshot.get('coverage')) if bound else {'status': 'unknown'}
    if coverage.get('status') not in ('complete', 'partial', 'unknown'):
        coverage = {'status': 'unknown'}
    captured = as_dict(snapshot.get('citations'))
    risk_paths = as_dict(snapshot.get('risk_paths'))
    cache = {}
    result = []
    for risk in risks:
        path = canonical_path(risk.xpath_location)
        unit = units.get(path) if units and path else None
        if unit:
            quote = unit['quote']
            location = {'status': 'matched' if bound and risk_paths.get(str(risk.id)) == path else 'unbound', 'xpath': path,
                        'kind': unit['kind'], 'title': unit['title'], 'quote': quote[:MAX_QUOTE],
                        'quote_truncated': len(quote) > MAX_QUOTE}
        else:
            location = {'status': 'source_changed' if changed else 'unresolved', 'xpath': path}
        result.append({'risk_id': risk.id, 'title': risk.title, 'source': location,
                       'legal_references': legal_references(db, risk, captured.get(str(risk.id)), cache)})
    return {'analysis_id': analysis.id, 'coverage': coverage, 'source_bound': bound,
            'source_changed': changed, 'risks': result}
