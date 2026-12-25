"""Owner-scoped editable negotiation drafts, without LLM or network."""

from datetime import datetime, timedelta
from io import BytesIO
from types import SimpleNamespace

import httpx
import pytest
from docx import Document
from fastapi import FastAPI
from sqlalchemy.orm import sessionmaker

from src.api.dependencies import get_current_user
from src.api.v2.dependencies import get_org_context
from src.api.v2.negotiations import router
from src.core.negotiation.models import Negotiation
from src.models.analyzer_models import ContractRisk, ContractSuggestedChange
from src.models.auth_models import User
from src.models.database import AnalysisResult, Contract, get_db
from src.services.disagreement_service import DisagreementProtocol, DisagreementService, Objection


XML = '''<contract><clauses><clause id="1"><title>4.1. Оплата</title><content>
<paragraph>Оплата после реализации без ограничения срока.</paragraph></content></clause></clauses>
<tables><table><row><cell>Штраф</cell><cell>100 процентов</cell></row></table></tables></contract>'''


@pytest.fixture
def matrix(test_db):
    owner = User(id='owner', email='owner@example.test', name='Owner', role='lawyer')
    foreign = User(id='foreign', email='foreign@example.test', name='Foreign', role='lawyer')
    admin = User(id='admin-matrix', email='admin-matrix@example.test', name='Admin', role='admin')
    test_db.add_all([owner, foreign, admin])
    c = Contract(id='matrix-doc', file_name='Тестовый договор.docx', file_path='unused',
                 document_type='contract', assigned_to=owner.id, status='completed', meta_info={'xml': XML})
    other = Contract(id='other-doc', file_name='Чужой договор.docx', file_path='unused',
                     document_type='contract', assigned_to=foreign.id, status='completed', meta_info={'xml': XML})
    test_db.add_all([c, other])
    past = AnalysisResult(id='analysis-old', contract_id=c.id, created_at=datetime(2026, 12, 1))
    latest = AnalysisResult(id='analysis-new', contract_id=c.id, created_at=datetime(2026, 12, 25))
    other_analysis = AnalysisResult(id='analysis-other', contract_id=other.id, created_at=datetime(2026, 12, 25))
    test_db.add_all([past, latest, other_analysis])
    risks = [
        ContractRisk(id=1, contract_id=c.id, analysis_id=latest.id, risk_type='financial', severity='critical',
                     title='Отсутствие срока оплаты', description='ВНУТРЕННИЙ РИСК', consequences='ВНУТРЕННИЕ ПОСЛЕДСТВИЯ', xpath_location='/clauses/clause[1]'),
        ContractRisk(id=2, contract_id=c.id, analysis_id=latest.id, risk_type='legal', severity='high',
                     title='Штраф', description='ВНУТРЕННИЙ РИСК 2', xpath_location='/tables/table[1]/row[1]'),
        ContractRisk(id=3, contract_id=c.id, analysis_id=latest.id, risk_type='legal', severity='medium',
                     title='Нет адреса', description='Не подтверждено', xpath_location='//metadata', section_name='Неясный пункт'),
        ContractRisk(id=4, contract_id=c.id, analysis_id=past.id, risk_type='legal', severity='medium', title='Устарело', description='Устарело'),
        ContractRisk(id=5, contract_id=other.id, analysis_id=other_analysis.id, risk_type='financial', severity='critical', title='Чужой риск', description='Чужой риск'),
    ]
    test_db.add_all(risks)
    test_db.flush()
    for i, contract, analysis, status, text in [
        (1, c.id, latest.id, 'pending', 'Оплата в течение 10 рабочих дней.'),
        (2, c.id, latest.id, 'rejected', 'Отклонённая редакция'),
        (3, other.id, other_analysis.id, 'pending', 'Чужая редакция'),
    ]:
        test_db.add(ContractSuggestedChange(
            id=i, contract_id=contract, analysis_id=analysis, related_risk_id=1,
            xpath_location='/clauses/clause[1]', original_text='Оплата', suggested_text=text,
            issue='Тест', reasoning='Тест', status=status,
        ))
    test_db.commit()
    app = FastAPI()
    app.include_router(router, prefix='/api/v2')
    scope = SimpleNamespace(user=SimpleNamespace(id=owner.id, role=owner.role), org=None)
    factory = sessionmaker(bind=test_db.bind)

    def isolated_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_current_user] = lambda: scope.user
    app.dependency_overrides[get_org_context] = lambda: scope.org
    app.dependency_overrides[get_db] = isolated_db
    return app, scope


URL = '/api/v2/negotiations/matrix/matrix-doc'


def edit_draft(view, *, stance='conditional'):
    body = view['draft'].copy()
    body.update(goal='СЕКРЕТНАЯ ЦЕЛЬ', strategy='strict', rows=[{
        'risk_id': 1, 'stance': stance,
        'reference': '4.1. Оплата', 'original_text': view['candidates'][0]['original_text'],
        'proposed_text': 'Оплата в течение 10 рабочих дней с момента поставки.',
        'external_reason': 'Определить срок оплаты.', 'legal_basis': 'Проверенная ссылка пользователя',
        'concession_limit': 'СЕКРЕТНЫЙ ПРЕДЕЛ', 'exchange': 'СЕКРЕТНОЕ ВСТРЕЧНОЕ УСЛОВИЕ',
        'confirmed': True,
    }])
    return body


@pytest.mark.asyncio
async def test_matrix_read_save_export_without_private_terms(matrix, test_db):
    app, scope = matrix
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
        response = await client.get(URL)
        assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
        view = response.json()
        assert view['analysis_id'] == 'analysis-new'
        assert [x['risk_id'] for x in view['candidates']] == [1, 2, 3]
        one, two, three = view['candidates']
        assert one['reference'] == '4.1. Оплата' and one['source_status'] == 'located'
        assert one['original_text'] == 'Оплата после реализации без ограничения срока.'
        assert one['suggestions'] == ['Оплата в течение 10 рабочих дней.']
        assert two['reference'] == 'Таблица 1, строка 1' and two['original_text'] == 'Штраф | 100 процентов'
        assert three['source_status'] == 'unresolved' and not three['original_text']
        assert not view['draft']['rows']
        assert test_db.query(Negotiation).count() == 0
        body = edit_draft(view)
        saved = await client.put(URL, json=body)
        assert saved.status_code == 200, saved.text
        draft = saved.json()
        assert draft['revision'] == 1 and draft['rows'][0]['exchange'] == 'СЕКРЕТНОЕ ВСТРЕЧНОЕ УСЛОВИЕ'
        assert (await client.get(URL)).json()['draft'] == draft
        assert (await client.put(URL, json=body)).status_code == 409
        assert (await client.post(URL + '/export', json=body)).status_code == 409
        response = await client.post(URL + '/export', json=draft)
        assert response.status_code == 200, response.text
        assert response.headers['content-disposition'].startswith('attachment;')
        assert response.headers['cache-control'] == 'no-store'
        doc = Document(BytesIO(response.content))
        text = '\n'.join([p.text for p in doc.paragraphs] + [cell.text for table in doc.tables for row in table.rows for cell in row.cells])
        assert 'ПРОЕКТ ПРОТОКОЛА РАЗНОГЛАСИЙ' in text and 'Не подписан и не направлен' in text
        assert doc.sections[0].page_width > doc.sections[0].page_height
        assert doc.tables[0].rows[0]._tr.xpath('./w:trPr/w:tblHeader')
        for required in (one['original_text'], draft['rows'][0]['proposed_text'], draft['rows'][0]['external_reason'], draft['rows'][0]['legal_basis']):
            assert required in text
        for private in ('СЕКРЕТНАЯ ЦЕЛЬ', 'СЕКРЕТНЫЙ ПРЕДЕЛ', 'СЕКРЕТНОЕ ВСТРЕЧНОЕ УСЛОВИЕ', 'ВНУТРЕННИЙ РИСК', 'ВНУТРЕННИЕ ПОСЛЕДСТВИЯ', 'Приоритет:'):
            assert private not in text
        saved_id = test_db.query(Negotiation).one().id
        assert (await client.get('/api/v2/negotiations/' + saved_id)).status_code == 404
        assert (await client.post('/api/v2/negotiations/position', json={'negotiation_id': saved_id})).status_code == 404
        # Admin can normally inspect negotiations, but this private draft stays hidden.
        scope.user = SimpleNamespace(id='admin-matrix', role='admin')
        assert (await client.get('/api/v2/negotiations/' + saved_id)).status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize('identity,role', [('foreign', 'lawyer'), ('admin-matrix', 'admin')])
async def test_private_strategy_requires_document_owner(matrix, identity, role):
    app, scope = matrix
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
        view = (await client.get(URL)).json()
        body = edit_draft(view)
        scope.user = SimpleNamespace(id=identity, role=role)
        assert (await client.get(URL)).status_code == 403
        assert (await client.put(URL, json=body)).status_code == 403
        assert (await client.post(URL + '/export', json=body)).status_code == 403


@pytest.mark.asyncio
async def test_stale_analysis_or_source_is_rejected(matrix, test_db):
    app, _ = matrix
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
        body = edit_draft((await client.get(URL)).json())
        contract = test_db.get(Contract, 'matrix-doc')
        contract.meta_info = {'xml': XML.replace('реализации', 'поставки')}
        test_db.commit()
        assert (await client.put(URL, json=body)).status_code == 409
        assert (await client.post(URL + '/export', json=body)).status_code == 409
        new = edit_draft((await client.get(URL)).json())
        test_db.add(AnalysisResult(id='analysis-newer', contract_id='matrix-doc', created_at=datetime(2026, 12, 25) + timedelta(days=1)))
        test_db.commit()
        assert (await client.post(URL + '/export', json=new)).status_code == 409
        contract.status = 'analyzing'
        test_db.commit()
        assert not (await client.get(URL)).json()['ready']


@pytest.mark.asyncio
@pytest.mark.parametrize('change', [
    {'risk_id': 5}, {'risk_id': 4}, {'confirmed': False}, {'original_text': ''},
    {'reference': ''}, {'proposed_text': ''}, {'concession_limit': ''}, {'exchange': ''},
    {'proposed_text': '\x00'},
])
async def test_export_refuses_invalid_or_unconfirmed_rows(matrix, change):
    app, _ = matrix
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
        body = edit_draft((await client.get(URL)).json())
        body['rows'][0].update(change)
        response = await client.post(URL + '/export', json=body)
        assert response.status_code == 422, response.text


@pytest.mark.asyncio
async def test_empty_or_duplicate_selection_and_tenant_mismatch(matrix, test_db):
    app, scope = matrix
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
        view = (await client.get(URL)).json()
        assert (await client.post(URL + '/export', json=view['draft'])).status_code == 422
        body = edit_draft(view)
        body['rows'].append(body['rows'][0].copy())
        assert (await client.put(URL, json=body)).status_code == 422
        contract = test_db.get(Contract, 'matrix-doc')
        contract.organization_id = 'org-a'
        test_db.commit()
        scope.org = SimpleNamespace(org=SimpleNamespace(id='org-b'))
        assert (await client.get(URL)).status_code == 403


def test_legacy_renderer_title_stays_unchanged():
    buf = BytesIO()
    DisagreementService._save_to_docx(DisagreementProtocol(objections=[Objection(section_number='1', proposed_formulation='Новая редакция')]), buf)
    doc = Document(BytesIO(buf.getvalue()))
    assert doc.paragraphs[0].text == 'ПРОТОКОЛ РАЗНОГЛАСИЙ'
    assert doc.tables[0].rows[0].cells[1].text == 'Пункт договора'
