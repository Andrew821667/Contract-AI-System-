"""Analytics must report only current owner data, and no fabricated ROI."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import stat

import httpx
import pytest
from fastapi import FastAPI

from src.api.analytics.routes import router
from src.api.dependencies import get_current_user
from src.core.identity_org.models import Organization, OrganizationMembership
from src.models import AnalysisResult, Contract, ContractRisk, User, AnalyticsMetricLog
from src.models.database import get_db
from src.services.analytics_service import AnalyticsService, get_analytics_service


@pytest.fixture
def portfolio(test_db):
    a = User(email='owner-a@example.test', name='A', role='lawyer')
    b = User(email='owner-b@example.test', name='B', role='lawyer')
    c = User(email='owner-c@example.test', name='C', role='lawyer')
    org = Organization(name='Org', slug='org')
    foreign = Organization(name='Foreign', slug='foreign')
    test_db.add_all([a, b, c, org, foreign]); test_db.flush()
    test_db.add_all([
        OrganizationMembership(user_id=a.id, org_id=org.id),
        OrganizationMembership(user_id=b.id, org_id=org.id),
        OrganizationMembership(user_id=b.id, org_id=foreign.id),
    ])
    now = datetime.now() - timedelta(days=1)

    def contract(owner, name, status='completed', org_id=None, when=now, results=1, title=None):
        item = Contract(file_name=name, file_path='/synthetic/not-a-file', document_type='contract',
                        status=status, assigned_to=owner.id, organization_id=org_id, created_at=when)
        test_db.add(item); test_db.flush()
        for idx in range(results):
            test_db.add(AnalysisResult(contract_id=item.id, version=idx+1, created_at=now))
        if title:
            test_db.add(ContractRisk(contract_id=item.id, risk_type='legal', severity='critical',
                                     title=title, description='Synthetic', created_at=now))
        return item

    # A's completed document was uploaded outside the period, analyzed twice within it.
    completed = contract(a, 'A-completed', org_id=org.id, when=now-timedelta(days=60), results=2,
                         title='OWNER A RISK')
    contract(a, 'A-uploaded', status='uploaded', results=0)
    contract(a, 'A-generated', results=0)  # status alone is not evidence of analysis
    contract(a, 'A-deleted', status='deleted', org_id=org.id, title='DELETED A RISK')
    contract(b, 'B-org', org_id=org.id, title='FOREIGN B RISK')
    contract(b, 'B-personal', title='B PERSONAL RISK')
    contract(b, 'B-other-org', org_id=foreign.id, title='B OTHER ORG RISK')
    test_db.commit()
    ctx = {'owner': a}
    app = FastAPI(); app.include_router(router, prefix='/analytics')
    app.dependency_overrides[get_db] = lambda: test_db
    app.dependency_overrides[get_current_user] = lambda: ctx['owner']
    return app, ctx, a, b, c, org, foreign, completed


def test_factual_metrics_and_owner_scope(portfolio, test_db):
    _, _, a, b, c, _, _, _ = portfolio
    svc = AnalyticsService(test_db, load_history=False)
    dashboard = svc.get_dashboard_summary(a.id)
    headline = dashboard['headline_metrics']
    assert headline['total_contracts']['value'] == 1
    assert headline['total_contracts']['basis'] == 'recorded'
    assert headline['total_risks']['value'] == 1
    assert headline['average_risk_score']['value'] == 100
    assert headline['average_risk_score']['basis'] == 'derived'
    for key in ('time_saved', 'cost_saved', 'acceptance_rate'):
        assert headline[key]['value'] is None and headline[key]['basis'] == 'unavailable'
    assert dashboard['productivity']['contracts_analyzed'] == 1
    assert dashboard['productivity']['roi_multiplier'] is None
    assert dashboard['cost_analysis']['llm_calls'] is None
    assert sum(t['critical_count'] for t in dashboard['risk_trends']) == 1
    assert sum(t['count'] for t in dashboard['risk_distribution']) == 1
    assert [r['risk_type'] for r in dashboard['top_risks']] == ['OWNER A RISK']
    assert 'FOREIGN' not in json.dumps(dashboard, default=str)
    assert 'DELETED' not in json.dumps(dashboard, default=str)
    assert svc.get_dashboard_summary(b.id)['headline_metrics']['total_contracts']['value'] == 3
    empty = svc.get_dashboard_summary(c.id)
    assert empty['headline_metrics']['total_contracts']['value'] == 0
    assert empty['headline_metrics']['total_risks']['value'] == 0
    assert empty['headline_metrics']['average_risk_score']['value'] is None
    assert empty['risk_distribution'] == []
    assert empty['top_risks'] == []


@pytest.mark.asyncio
async def test_scoped_api_and_reassignment_without_stale_cache(portfolio, test_db):
    app, ctx, a, b, _, _, _, completed = portfolio
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
        result = await client.get('/analytics/dashboard')
        assert result.status_code == 200, result.text
        assert result.json()['headline_metrics']['total_contracts']['value'] == 1
        tops = (await client.get('/analytics/top-risks')).json()['top_risks']
        assert [x['risk_type'] for x in tops] == ['OWNER A RISK']
        assert (await client.get('/analytics/costs')).json()['total_cost_usd'] is None
        assert (await client.get('/analytics/productivity')).json()['roi_multiplier'] is None
        assert sum(t['critical_count'] for t in (await client.get('/analytics/risks/trends')).json()['trends']) == 1
        ctx['owner'] = b
        result = (await client.get('/analytics/dashboard')).json()
        assert result['headline_metrics']['total_contracts']['value'] == 3
        assert 'OWNER A RISK' not in json.dumps(result)
        ctx['owner'] = a
        completed.assigned_to = b.id; test_db.commit()
        refreshed = (await client.get('/analytics/dashboard')).json()
        assert refreshed['headline_metrics']['total_contracts']['value'] == 0
        assert refreshed['top_risks'] == []


@pytest.mark.asyncio
async def test_group_scope_and_track_user(portfolio, test_db):
    app, ctx, a, b, c, org, foreign, _ = portfolio
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
        result = await client.get('/analytics/group', params={'org_id':org.id})
        assert result.status_code == 200, result.text
        group = result.json()
        assert group['total_members'] == 2
        assert group['total_contracts'] == group['total_risks'] == 2
        assert group['month_contracts'] == int(datetime.now().day > 1)
        assert {m['user_id']:m['contracts_count'] for m in group['per_member']} == {a.id:1,b.id:1}
        assert (await client.get('/analytics/group', params={'org_id':foreign.id})).status_code == 403
        ctx['owner'] = c
        assert (await client.get('/analytics/group', params={'org_id':org.id})).status_code == 403
        ctx['owner'] = a
        assert (await client.post('/analytics/track', json={'name':'test', 'value':1, 'unit':'count', 'metric_type':'quality'})).status_code == 200
        assert test_db.query(AnalyticsMetricLog).one().user_id == a.id


@pytest.mark.asyncio
async def test_export_unique_private_scoped_and_cleanup(portfolio, test_db, tmp_path, monkeypatch):
    app, ctx, a, b, _, _, _, _ = portfolio
    monkeypatch.setattr('tempfile.tempdir', str(tmp_path))
    svc = get_analytics_service(test_db)
    assert get_analytics_service(test_db) is not svc
    paths = [Path(svc.export_analytics_report('json', user_id=owner.id)) for owner in (a,b)]
    assert paths[0] != paths[1]
    for path in paths:
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert 'FOREIGN B RISK' not in paths[0].read_text()
    assert 'OWNER A RISK' not in paths[1].read_text()
    for path in paths:
        path.unlink()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
        resp = await client.post('/analytics/export', json={'format':'json', 'user_id':b.id})
        assert resp.status_code == 200, resp.text
        assert resp.headers['cache-control'] == 'no-store'
        assert 'OWNER A RISK' in resp.text and 'FOREIGN B RISK' not in resp.text
        assert not list(tmp_path.glob('analytics_report_*'))
        assert (await client.post('/analytics/export', json={'format':'../bad'})).status_code == 422
