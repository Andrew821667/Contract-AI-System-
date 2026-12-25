"""Evidence must never invent coverage, source quotes or verified citations."""
from datetime import datetime
import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.contracts import router
from src.api.dependencies import get_current_user
from src.core.graph_rag.models import GraphDocument, GraphNode
from src.models.analyzer_models import ContractRisk
from src.models.auth_models import User
from src.models.database import AnalysisResult, Contract, get_db
from src.services.analysis_evidence import EVIDENCE_KEY, capture_snapshot, save_snapshot, source_units

XML = '''<contract><metadata/><clauses>
<clause id="one"><title>Поставка</title><content><paragraph>Поставка в течение 14 дней.</paragraph></content></clause>
<clause id="two"><title>Оплата</title><content><paragraph>Оплата в течение 30 дней.</paragraph></content></clause>
<clause id="three"><title>Короткий пункт</title><content><paragraph>Не ранее.</paragraph></content></clause>
</clauses><tables><table><row><cell>Оплата</cell><cell>Срок</cell></row><row><cell>Аванс</cell><cell>45 дней</cell></row></table></tables></contract>'''


def _clause(unit):
    return {'id': unit['id'], 'number': unit['number'], 'xpath': unit['xpath'],
            'text': unit['analysis_text']}


def _response(unit, status='ok', risks=None):
    return {'clause_number': unit['number'], 'clause_id': unit['id'],
            'clause_xpath': unit['xpath'], 'analysis_status': status, 'risks': risks or []}


def _risk(contract_id, analysis_id, title='Риск оплаты', description='Оплата задержана.', xpath='/clauses/clause[2]', **kwargs):
    return ContractRisk(contract_id=contract_id, analysis_id=analysis_id, title=title,
                        description=description, risk_type='legal', severity='high',
                        xpath_location=xpath, **kwargs)


@pytest.fixture
def scenario(test_db):
    users = [User(id=name, email=f'{name}@example.test', name=name, role=role)
             for name, role in (('owner', 'lawyer'), ('other', 'lawyer'), ('admin', 'admin'))]
    test_db.add_all(users)
    contract = Contract(id='test-contract', file_name='test.xml', file_path='not-read.xml',
                        document_type='contract', assigned_to='owner', status='completed', meta_info={'xml': XML})
    other = Contract(id='other-contract', file_name='other.xml', file_path='not-read.xml',
                     document_type='contract', assigned_to='other', status='completed', meta_info={'xml': XML})
    test_db.add_all([contract, other]); test_db.flush()
    analysis = AnalysisResult(id='test-analysis', contract_id=contract.id,
                              entities=json.dumps({'analysis_context': {'analysis_date': '2026-12-25'}}))
    other_analysis = AnalysisResult(id='other-analysis', contract_id=other.id)
    test_db.add_all([analysis, other_analysis]); test_db.flush()
    risk = _risk(contract.id, analysis.id, rag_sources=['ст. 330 ГК РФ', 'ст. 931 ГК РФ'])
    table_risk = _risk(contract.id, analysis.id, title='Аванс', description='Таблица требует проверки.',
                      xpath='/contract/tables/table[1]/row[2]')
    test_db.add_all([risk, table_risk, _risk(other.id, other_analysis.id, title='Чужой риск')]); test_db.commit()
    return SimpleNamespace(contract=contract, analysis=analysis, risk=risk, table_risk=table_risk, users=users)


@pytest.fixture
def api(test_db, scenario):
    app = FastAPI()
    app.include_router(router, prefix='/api/v1/contracts')
    ctx = SimpleNamespace(user=scenario.users[0])
    app.dependency_overrides[get_current_user] = lambda: ctx.user
    app.dependency_overrides[get_db] = lambda: test_db
    with TestClient(app) as client:
        yield client, ctx


def _url(scenario, analysis_id=None):
    return f'/api/v1/contracts/{scenario.contract.id}/analysis-evidence' + (f'?analysis_id={analysis_id}' if analysis_id else '')


def _save_complete(db, scenario):
    units = source_units(XML)
    raw_risk = {'title': scenario.risk.title, 'description': scenario.risk.description,
                'legal_basis': 'ст. 333 ГК РФ'}
    table_raw = {'title': scenario.table_risk.title, 'description': scenario.table_risk.description}
    analyses = [_response(unit, risks=([raw_risk] if path.endswith('clause[2]') else
                                      [table_raw] if path.endswith('row[2]') else []))
                for path, unit in units.items()]
    save_snapshot(db, scenario.contract.id, scenario.analysis.id, XML,
                  [_clause(u) for u in units.values()], analyses)


def test_coverage_counts_parsed_units_and_never_uses_result_length():
    units = source_units(XML)
    assert len(units) == 5
    assert units['/tables/table[1]/row[2]']['quote'] == 'Аванс\n45 дней'
    values = list(units.values())
    # One checked, one fallback, duplicate third, omitted table row, unmatched fifth.
    responses = [_response(values[0]), _response(values[1], 'fallback'),
                 _response(values[2]), _response(values[2]),
                 {'clause_number': 5, 'analysis_status': 'ok', 'risks': []}]
    snap = capture_snapshot(XML, [_clause(u) for u in values[:4]], responses, None, [])
    cov = snap['coverage']
    assert cov['status'] == 'partial'
    assert (cov['source_units'], cov['extracted'], cov['checked']) == (5, 4, 1)
    assert (cov['failed'], cov['ambiguous'], cov['missing'], cov['unmatched_responses']) == (1, 1, 2, 1)


def test_truncated_source_cannot_claim_complete_coverage():
    units = list(source_units(XML).values())
    clauses = [_clause(u) for u in units]
    clauses[1]['text'] = 'Оплата'
    snap = capture_snapshot(XML, clauses, [_response(u) for u in units], None, [])
    assert snap['coverage']['status'] == 'partial'
    assert snap['coverage']['checked'] == 4
    assert snap['coverage']['units'][1]['status'] == 'incomplete_text'


def test_response_number_or_id_mismatch_is_not_checked():
    units = list(source_units(XML).values())
    bad = _response(units[0]); bad['clause_number'] = 2
    snap = capture_snapshot(XML, [_clause(u) for u in units], [bad], None, [])
    assert snap['coverage']['ambiguous'] == 1
    assert snap['coverage']['checked'] == 0


@pytest.mark.parametrize('xml', ['<contract><content>OCR text</content></contract>', '<contract',
                                '<contract><clauses/></contract>', '<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><contract><clauses>&e;</clauses></contract>'])
def test_no_reliable_inventory_means_unknown(xml):
    assert capture_snapshot(xml, [], [], None, [])['coverage']['status'] == 'unknown'


def test_legacy_and_changed_source_never_fake_coverage(api, scenario, test_db):
    client, _ = api
    resp = client.get(_url(scenario))
    assert resp.status_code == 200 and resp.headers['cache-control'] == 'private, no-store'
    data = resp.json()
    assert data['coverage'] == {'status': 'unknown'}
    assert data['risks'][0]['source']['status'] == 'unbound'
    assert data['risks'][0]['source']['quote'] == 'Оплата в течение 30 дней.'
    _save_complete(test_db, scenario)
    scenario.contract.meta_info = {'xml': XML.replace('30 дней', '60 дней')}; test_db.commit()
    data = client.get(_url(scenario)).json()
    assert data['coverage'] == {'status': 'unknown'} and data['source_changed']
    assert all(r['source']['status'] == 'source_changed' and 'quote' not in r['source'] for r in data['risks'])


def test_owner_scope_and_cross_analysis_rejected(api, scenario):
    client, ctx = api
    assert client.get(_url(scenario, 'other-analysis')).status_code == 404
    for user in scenario.users[1:]:
        ctx.user = user
        response = client.get(_url(scenario))
        assert response.status_code == 404
        assert 'Оплата' not in response.text


def test_snapshot_matches_exact_path_and_preserves_analysis_context(api, scenario, test_db):
    client, _ = api
    _save_complete(test_db, scenario)
    entities = json.loads(scenario.analysis.entities)
    assert entities['analysis_context']['analysis_date'] == '2026-12-25'
    assert str(scenario.risk.id) in entities[EVIDENCE_KEY]['citations']
    data = client.get(_url(scenario, scenario.analysis.id)).json()
    assert data['coverage']['status'] == 'complete' and data['coverage']['checked'] == 5
    assert [r['source']['quote'] for r in data['risks']] == ['Оплата в течение 30 дней.', 'Аванс\n45 дней']
    assert all(r['source']['status'] == 'matched' for r in data['risks'])
    # Moving a finding to a different existing point after analysis is not proof.
    scenario.risk.xpath_location = '/clauses/clause[1]'; test_db.commit()
    assert client.get(_url(scenario)).json()['risks'][0]['source']['status'] == 'unbound'
    # Never evaluate a model-supplied expression or substitute another clause.
    scenario.risk.xpath_location = "//clause[2] | //metadata"; test_db.commit()
    src = client.get(_url(scenario)).json()['risks'][0]['source']
    assert src['status'] == 'unresolved' and 'quote' not in src


def _norm(db, article='330', *, title='Гражданский кодекс РФ', status='active', layer='npa',
          archived=False, source='https://www.consultant.ru/document/cons_doc_LAW_5142/',
          body='Неустойкой признается определенная законом или договором денежная сумма.'):
    doc = GraphDocument(layer=layer, title=title, document_type='kodeks', source_file=source,
                        status=status, edition_date=datetime(2026, 9, 1), parse_status='fully_parsed')
    db.add(doc); db.flush()
    node = GraphNode(document_id=doc.id, layer=layer, node_type='article', number=article,
                     title='Понятие неустойки', text='Понятие неустойки', is_archived=archived)
    db.add(node); db.flush()
    if body:
        db.add(GraphNode(document_id=doc.id, layer=layer, node_type='part', parent_id=node.id,
                         text=body, number='1', position=1))
    db.commit()
    return doc


def test_verified_legal_reference_requires_unique_active_exact_article(api, scenario, test_db):
    client, _ = api
    _save_complete(test_db, scenario)
    _norm(test_db)
    _norm(test_db, title='Трудовой кодекс РФ')  # same article number, different code
    _norm(test_db, article='333', archived=True)
    _norm(test_db, article='931', status='archived')
    refs = client.get(_url(scenario)).json()['risks'][0]['legal_references']
    by_citation = {r['citation']: r for r in refs}
    good = by_citation['ст. 330 ГК РФ']
    assert good['status'] == 'verified_local' and good['article'] == '330'
    assert good['quote'].startswith('Неустойкой признается') and good['edition_date'] == '2026-09-01'
    assert 'consultant.ru' in good['source_url']
    assert by_citation['ст. 333 ГК РФ']['status'] == 'unverified'
    assert by_citation['ст. 931 ГК РФ']['status'] == 'unverified'
    _norm(test_db)  # two active editions: ambiguous, never verify one by guess
    refs = client.get(_url(scenario)).json()['risks'][0]['legal_references']
    assert next(r for r in refs if r['citation'] == 'ст. 330 ГК РФ')['status'] == 'unverified'


def test_no_stub_or_private_graph_document_can_verify(api, scenario, test_db):
    client, _ = api
    _norm(test_db, body='')
    _norm(test_db, article='931', layer='contract')
    refs = client.get(_url(scenario)).json()['risks'][0]['legal_references']
    assert all(r['status'] == 'unverified' for r in refs)


def test_legal_prose_and_subsection_remain_unverified(api, scenario, test_db):
    client, _ = api
    _norm(test_db, source='file:///Users/private/law.xml')
    scenario.risk.rag_sources = ['п. 2 ст. 330 ГК РФ', 'ст. 330 ГК РФ запрещает любую отсрочку']; test_db.commit()
    refs = client.get(_url(scenario)).json()['risks'][0]['legal_references']
    assert any(r['citation'] == 'п. 2 ст. 330 ГК РФ' and r['status'] == 'unverified' for r in refs)
    assert any(r['citation'].endswith('запрещает любую отсрочку') and r['status'] == 'unverified' for r in refs)
    assert all('file://' not in str(r) for r in refs)
