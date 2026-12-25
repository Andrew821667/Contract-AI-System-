from datetime import date
from types import SimpleNamespace

import pytest
from docx import Document
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.contracts import effective_terms_routes
from src.api.dependencies import get_current_user
from src.models.auth_models import User
from src.models.contract_relations_models import ContractRelation
from src.models.database import Contract, get_db
from src.services.document_parser import DocumentParser
from src.services.effective_terms import TermConfirmation, TermDocument, build_effective_terms

BASE = '4.2. Покупатель оплачивает товар в течение 14 календарных дней после приёмки товара.'
AMEND = '1. Изложить п. 4.2 договора в следующей редакции: «Покупатель оплачивает товар в течение 30 календарных дней после приёмки товара».'
DRAFT = '1. Предлагается изложить п. 4.2 договора в редакции: «Покупатель оплачивает товар в течение 45 календарных дней после приёмки товара».'
DAY = date(2026, 12, 25)


def _doc(path, title, *paragraphs):
    doc = Document()
    doc.add_heading(title, 0)
    for paragraph in paragraphs:
        doc.add_paragraph(paragraph)
    doc.save(path)
    return path


@pytest.fixture
def texts(tmp_path):
    paths = [
        _doc(tmp_path / 'base.docx', 'Договор № Т-01', 'Подписан обеими сторонами 01.12.2026.', BASE),
        _doc(tmp_path / 'amend.docx', 'Дополнительное соглашение № 1', 'Подписано обеими сторонами 10.12.2026.', AMEND),
        _doc(tmp_path / 'draft.docx', 'Проект дополнительного соглашения № 2', 'Проект, не подписан ни одной стороной.', DRAFT),
    ]
    return paths


def _confirmations():
    return {'base': TermConfirmation('confirmed', date(2026, 12, 1)),
            'amend': TermConfirmation('confirmed', date(2026, 12, 10)),
            'draft': TermConfirmation('draft')}


def _docs(texts):
    parser = DocumentParser()
    parser._redis = None
    return [TermDocument(name, path.name, 'main' if i == 0 else 'supplementary_agreement', parser.parse(str(path)))
            for i, (name, path) in enumerate(zip(('base', 'amend', 'draft'), texts))]


def _clause(result):
    return next(c for c in result['clauses'] if c['number'] == '4.2')


def test_signature_statement_is_not_confirmation(texts):
    result = build_effective_terms(_docs(texts), {}, DAY)
    assert _clause(result)['state'] == 'unconfirmed'
    assert _clause(result)['current_source'] is None
    assert result['documents'][1]['hint'] == 'signature_declared'
    assert result['documents'][1]['status'] == 'unknown'
    assert result['documents'][2]['status'] == 'draft_suspected'


def test_confirmed_14_30_45_days_and_exact_source(texts):
    result = build_effective_terms(_docs(texts), _confirmations(), DAY)
    clause = _clause(result)
    assert clause['state'] == 'active'
    assert clause['current_source']['document_id'] == 'amend'
    assert clause['current_source']['quote'] == AMEND
    assert clause['current_source']['xpath'].startswith('/contract/clauses/clause[')
    assert [v['state'] for v in clause['versions']] == ['superseded', 'active', 'draft']
    assert '30 календарных дней' in clause['versions'][1]['text']
    assert '14 календарных дней' in clause['versions'][0]['text']
    assert '45 календарных дней' in clause['versions'][2]['text']
    assert result['requires_review']  # unnumbered text remains for manual review


def test_as_of_before_amendment(texts):
    result = build_effective_terms(_docs(texts), _confirmations(), date(2026, 12, 5))
    assert _clause(result)['current_source']['document_id'] == 'base'
    assert _clause(result)['versions'][1]['state'] == 'future'


def test_same_date_conflicting_changes_have_no_winner(texts, tmp_path):
    docs = _docs(texts)
    path = _doc(tmp_path / 'conflict.docx', 'Дополнительное соглашение № 3', AMEND.replace('30', '60'))
    parser = DocumentParser(); parser._redis = None
    docs.append(TermDocument('conflict', path.name, 'supplementary_agreement', parser.parse(str(path))))
    confirmed = {**_confirmations(), 'conflict': TermConfirmation('confirmed', date(2026, 12, 10))}
    result = build_effective_terms(docs, confirmed, DAY)
    assert _clause(result)['state'] == 'conflict'
    assert _clause(result)['current_source'] is None
    assert result['requires_review']


def test_explicit_cancellation_and_unrecognized_table(texts, tmp_path):
    docs = _docs(texts)
    path = _doc(tmp_path / 'remove.docx', 'Дополнительное соглашение № 3', 'Пункт 4.2 договора исключить.')
    parser = DocumentParser(); parser._redis = None
    docs.append(TermDocument('remove', path.name, 'supplementary_agreement', parser.parse(str(path))))
    confirmed = {**_confirmations(), 'remove': TermConfirmation('confirmed', date(2026, 12, 24))}
    assert _clause(build_effective_terms(docs, confirmed, DAY))['state'] == 'cancelled'
    doc = Document(); doc.add_heading('Спецификация', 0)
    table = doc.add_table(rows=2, cols=2)
    for i, values in enumerate((('Срок', 'Оплата'), ('30 дней', '60 дней'))):
        for j, value in enumerate(values): table.cell(i, j).text = value
    path = tmp_path / 'spec.docx'; doc.save(path)
    docs.append(TermDocument('spec', path.name, 'specification', parser.parse(str(path))))
    result = build_effective_terms(docs, {**confirmed, 'spec': TermConfirmation('confirmed', date(2026, 12, 24))}, DAY)
    assert any(v['source']['quote'] == '30 дней | 60 дней' and '/tables/' in v['source']['xpath'] for v in result['unresolved'])
    assert result['requires_review']


def test_unknown_document_and_incomplete_xml_not_hidden(texts):
    result = build_effective_terms(_docs(texts) + [TermDocument('missing', 'missing.docx', 'annex', None)], _confirmations(), DAY)
    assert result['requires_review']
    assert not result['documents'][-1]['has_text']


@pytest.fixture
def api(test_db, texts):
    a = User(id='a', email='a@example.test', name='A', role='lawyer')
    b = User(id='b', email='b@example.test', name='B', role='lawyer')
    test_db.add_all([a, b]); test_db.flush()
    for i, path in enumerate(texts):
        name = ('base', 'amend', 'draft')[i]
        test_db.add(Contract(id=name, file_name=path.name, file_path=str(path), document_type='contract' if i == 0 else 'derivative', assigned_to='a', status='completed'))
    test_db.add(Contract(id='foreign', file_name='secret-b.docx', file_path=str(texts[1]), document_type='derivative', assigned_to='b', status='completed'))
    test_db.flush()
    for child in ('amend', 'draft', 'foreign'):
        test_db.add(ContractRelation(parent_contract_id='base', child_contract_id=child, relation_type='supplementary_agreement'))
    test_db.commit()
    app = FastAPI(); app.include_router(effective_terms_routes.router, prefix='/contracts')
    ctx = SimpleNamespace(user=a)
    app.dependency_overrides[get_current_user] = lambda: ctx.user
    app.dependency_overrides[get_db] = lambda: test_db
    with TestClient(app) as client:
        yield client, ctx, a, b


def test_owner_scope_and_route_from_child(api):
    client, ctx, a, b = api
    resp = client.post('/contracts/amend/effective-terms', json={'as_of': str(DAY), 'confirmations': {
        k: {'status': v.status, 'effective_from': str(v.effective_from) if v.effective_from else None} for k, v in _confirmations().items()
    }})
    assert resp.status_code == 200, resp.text
    result = resp.json()
    assert result['root_id'] == 'base'
    assert {d['id'] for d in result['documents']} == {'base', 'amend', 'draft'}
    assert _clause(result)['current_source']['quote'] == AMEND
    assert 'secret-b' not in resp.text
    invalid = client.post('/contracts/base/effective-terms', json={'confirmations': {'foreign': {'status': 'draft'}}})
    assert invalid.status_code == 422 and 'secret-b' not in invalid.text
    assert client.post('/contracts/foreign/effective-terms', json={}).status_code == 404
    ctx.user = b
    assert client.post('/contracts/base/effective-terms', json={}).status_code == 404
    foreign = client.post('/contracts/foreign/effective-terms', json={})
    assert foreign.status_code == 200
    assert foreign.json()['root_id'] is None
    assert not foreign.json()['root_options']


def test_requires_effective_date(api):
    client, *_ = api
    response = client.post('/contracts/base/effective-terms', json={'confirmations': {'base': {'status': 'confirmed'}}})
    assert response.status_code == 422


def test_scoped_specification_does_not_override_main(texts, tmp_path):
    docs = _docs(texts)
    parser = DocumentParser(); parser._redis = None
    path = _doc(tmp_path / 'spec2.docx', 'Спецификация партии № 3', AMEND.replace('30', '90'))
    docs.append(TermDocument('spec', path.name, 'specification', parser.parse(str(path))))
    result = build_effective_terms(docs, {**_confirmations(), 'spec': TermConfirmation('confirmed', date(2026, 12, 24))}, DAY)
    assert _clause(result)['current_source']['document_id'] == 'amend'
    assert any(v['source']['document_id'] == 'spec' for v in result['unresolved'])


def test_conditional_amendment_needs_review(texts, tmp_path):
    docs = _docs(texts)
    parser = DocumentParser(); parser._redis = None
    path = _doc(tmp_path / 'conditional.docx', 'Дополнительное соглашение № 3', 'Только для партии № 3: ' + AMEND.replace('30', '90'))
    docs.append(TermDocument('conditional', path.name, 'supplementary_agreement', parser.parse(str(path))))
    result = build_effective_terms(docs, {**_confirmations(), 'conditional': TermConfirmation('confirmed', date(2026, 12, 24))}, DAY)
    assert _clause(result)['current_source']['document_id'] == 'amend'
    assert any(v['source']['document_id'] == 'conditional' for v in result['unresolved'])


def test_section_heading_has_body_and_numbered_subclauses(tmp_path):
    p = _doc(tmp_path / 'section.docx', 'Договор № 1', '1. Порядок оплаты', 'Оплата через 14 дней.',
             '2. Ответственность', '2.1. Неустойка 5 % от стоимости товара.')
    parser = DocumentParser(); parser._redis = None
    doc = TermDocument('base', p.name, 'main', parser.parse(str(p)))
    result = build_effective_terms([doc], {'base': _confirmations()['base']}, DAY)
    items = {c['number']: c for c in result['clauses']}
    assert set(items) == {'1', '2.1'}
    assert 'Оплата через 14 дней.' in items['1']['current_source']['quote']
    assert not items['1']['current_source']['xpath'].endswith('/title')
