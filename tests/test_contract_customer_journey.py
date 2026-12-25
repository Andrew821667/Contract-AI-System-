"""One synthetic contract family, through upload, current terms and review."""
from io import BytesIO
from zipfile import ZipFile

from docx import Document

from src.models.analyzer_models import ContractRisk
from src.models.database import AnalysisResult, Contract
from src.services.analysis_evidence import save_snapshot, source_units
from src.services.clause_extractor import ClauseExtractor
from src.services.document_parser import DocumentParser

PREFIX = '/api/v1/contracts'
TYPE = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
BASE = '4.2. Покупатель оплачивает товар в течение 14 календарных дней после приёмки товара.'
AMEND = '1. Изложить п. 4.2 договора в следующей редакции: «Покупатель оплачивает товар в течение 30 календарных дней после приёмки товара».'
DRAFT = '1. Предлагается изложить п. 4.2 договора в редакции: «Покупатель оплачивает товар в течение 45 календарных дней после приёмки товара».'
HEADING = '5. Поставщик обязан выплатить штраф 100% до 31.12.2026.'


def _doc_bytes(title, lines, heading=None):
    doc = Document()
    doc.add_heading(title, 0)
    for line in lines:
        doc.add_paragraph(line)
    if heading:
        doc.add_heading(heading, level=1)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_contract_family_review_to_obligation_and_export(client, auth_headers, test_db,
                                                  tmp_path, monkeypatch):
    monkeypatch.setattr('src.api.contracts.upload_routes.UPLOAD_DIR', str(tmp_path / 'uploads'))
    monkeypatch.setattr('src.services.document_parser._get_redis', lambda: None)
    headers = auth_headers

    def upload(name, blob, parent=None):
        data = {'auto_find_parent': 'false'}
        if parent:
            data.update(document_type='derivative', parent_contract_id=parent,
                        relation_type='supplementary_agreement')
        response = client.post(PREFIX + '/upload', headers=headers, data=data,
                               files={'file': (name, blob, TYPE)})
        assert response.status_code == 200, response.text
        return response.json()['contract_id']

    main = upload('test-main.docx', _doc_bytes('Договор Т-01', [BASE], HEADING))
    amend = upload('test-amend.docx', _doc_bytes('Дополнительное соглашение № 1', [AMEND]), main)
    draft = upload('test-draft.docx', _doc_bytes('Проект дополнительного соглашения № 2', [DRAFT]), main)
    result = client.post(f'{PREFIX}/{main}/effective-terms', headers=headers, json={
        'as_of': '2026-12-25', 'confirmations': {
            main: {'status': 'confirmed', 'effective_from': '2026-12-01'},
            amend: {'status': 'confirmed', 'effective_from': '2026-12-10'},
            draft: {'status': 'draft'},
        },
    })
    assert result.status_code == 200, result.text
    clause = next(c for c in result.json()['clauses'] if c['number'] == '4.2')
    assert clause['current_source']['document_id'] == amend
    assert '30 календарных дней' in clause['current_source']['quote']
    assert {v['source']['document_id']: v['state'] for v in clause['versions']} == {
        main: 'superseded', amend: 'active', draft: 'draft',
    }

    # Follow the current source, not the superseded contract or draft.
    route = f'{PREFIX}/{amend}/obligations'
    response = client.post(route + '/extract', headers=headers)
    assert response.status_code == 200, response.text
    cond = next(c for c in response.json()['candidates'] if '30 календарных дней' in c['source_quote'])
    body = {key: cond[key] for key in ('candidate_id', 'party', 'action', 'timing_kind', 'timing_text', 'trigger', 'due_date')}
    body.update(confirmed_applicable=True, event_date=None)
    row = client.post(route, headers=headers, json=body)
    assert row.status_code == 201, row.text
    assert row.json()['due_state'] == 'waiting_event'
    assert client.patch(route + '/' + row.json()['id'], headers=headers,
                        json={'due_date': '2027-01-19'}).status_code == 422
    dated = client.patch(route + '/' + row.json()['id'], headers=headers,
                         json={'event_date': '2026-12-20', 'due_date': '2027-01-19'})
    assert dated.status_code == 200, dated.text
    assert dated.json()['due_date'] == '2027-01-19'
    due = client.get(PREFIX + '/obligations/due', headers=headers).json()['items']
    assert len(due) == 1 and due[0]['contract_id'] == amend
    assert '30 календарных дней' in due[0]['source_quote']

    # Explicit heading-only duty must not disappear from the register.
    response = client.post(f'{PREFIX}/{main}/obligations/extract', headers=headers)
    assert response.status_code == 200, response.text
    assert any(c['source_quote'] in HEADING and c['source_anchor'].endswith('/title')
               and c['due_date'] == '2026-12-31' for c in response.json()['candidates'])

    # Synthetic stored model result, real parser and evidence capture; no live LLM.
    contract = test_db.get(Contract, main)
    xml = DocumentParser().parse(contract.file_path)
    units = source_units(xml)
    target = next(u for u in units.values() if u['quote'] == HEADING)
    analysis = AnalysisResult(contract_id=main)
    contract.status = 'completed'
    contract.meta_info = {'xml': xml}
    test_db.add(analysis); test_db.flush()
    risk = ContractRisk(contract_id=main, analysis_id=analysis.id, risk_type='financial',
                        severity='high', title='Штраф 100%', description='Слишком высокий штраф',
                        xpath_location=target['xpath'])
    test_db.add(risk); test_db.commit()
    response = [{'clause_number': u['number'], 'clause_id': u['id'], 'clause_xpath': path,
                 'analysis_status': 'ok', 'risks': ([{'title': risk.title, 'description': risk.description}]
                                                    if path == target['xpath'] else [])}
                for path, u in units.items()]
    save_snapshot(test_db, main, analysis.id, xml, ClauseExtractor.extract_clauses(xml), response)
    evidence = client.get(f'{PREFIX}/{main}/analysis-evidence', headers=headers).json()
    assert evidence['coverage']['status'] == 'complete'
    assert evidence['risks'][0]['source']['status'] == 'matched'
    assert evidence['risks'][0]['source']['quote'] == HEADING

    matrix_url = f'/api/v2/negotiations/matrix/{main}'
    view = client.get(matrix_url, headers=headers).json()
    candidate = view['candidates'][0]
    assert candidate['source_status'] == 'located'
    assert candidate['original_text'] == evidence['risks'][0]['source']['quote']
    data = view['draft']
    data['goal'] = 'ВНУТРЕННЯЯ ЦЕЛЬ НЕ ДЛЯ КОНТРАГЕНТА'
    data['rows'] = [{
        'risk_id': risk.id, 'stance': 'conditional', 'reference': candidate['reference'],
        'original_text': candidate['original_text'], 'proposed_text': 'Штраф 5%.',
        'concession_limit': 'ВНУТРЕННИЙ ПРЕДЕЛ', 'exchange': 'ВНУТРЕННИЙ ОБМЕН',
        'confirmed': True,
    }]
    saved = client.put(matrix_url, headers=headers, json=data)
    assert saved.status_code == 200, saved.text
    assert client.get(matrix_url, headers=headers).json()['draft'] == saved.json()
    exported = client.post(matrix_url + '/export', headers=headers, json=saved.json())
    assert exported.status_code == 200, exported.text
    with ZipFile(BytesIO(exported.content)) as archive:
        content = archive.read('word/document.xml').decode()
    assert 'Штраф 5%' in content and 'ВНУТРЕНН' not in content
