"""Cross-owner regressions using a real router, JWT sessions and synthetic files."""
from datetime import datetime, timezone
from pathlib import Path
import stat

import asyncio
import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from src.api.contracts import export_routes, listing_routes, version_routes
from src.api.v2 import templates as governance
from src.api import dependencies
from src.agents import quick_export_agent as exports
from src.core.identity_org.models import Organization, OrganizationMembership
from src.core.templates.models import ClausePolicy, TemplateVersion
from src.models.auth_models import User
from src.models.changes_models import ContractVersion
from src.models.database import Contract, Template, get_db, get_async_db
from src.services.auth_service import AuthService


@pytest.fixture
def boundary_api(test_db, monkeypatch, tmp_path):
    app = FastAPI()
    app.include_router(export_routes.router, prefix="/contracts")
    app.include_router(listing_routes.router, prefix="/contracts")
    app.include_router(version_routes.router, prefix="/contracts")
    app.include_router(governance.router, prefix="/v2")

    factory = sessionmaker(bind=test_db.bind)
    def db_override():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_async_db] = db_override
    monkeypatch.setattr(dependencies, "_get_redis", lambda: None)
    monkeypatch.setattr(dependencies, "_mem_cache", {})
    auth = AuthService(test_db)
    headers = {}
    users = {}
    for key, role in (("a", "lawyer"), ("b", "lawyer"), ("member", "lawyer"), ("former", "lawyer"), ("admin", "admin"), ("demo", "demo")):
        user = User(email=f"{key}@example.test", name=key, email_verified=True, active=True, role=role)
        test_db.add(user)
        test_db.flush()
        access = auth.create_access_token(user.id)
        auth.create_session(user.id, access, auth.create_refresh_token(user.id))
        users[key] = user
        headers[key] = {"Authorization": f"Bearer {access}"}
    test_db.commit()

    org_a, org_b = Organization(name="Synthetic A", slug="a"), Organization(name="Synthetic B", slug="b")
    test_db.add_all([org_a, org_b])
    test_db.flush()
    test_db.add_all([
        OrganizationMembership(org_id=org_a.id, user_id=users["a"].id, functional_role="org_admin"),
        OrganizationMembership(org_id=org_b.id, user_id=users["b"].id, functional_role="org_admin"),
        OrganizationMembership(org_id=org_a.id, user_id=users["member"].id, functional_role="viewer"),
        OrganizationMembership(org_id=org_a.id, user_id=users["former"].id, functional_role="org_admin", active=False),
        ClausePolicy(org_id=None, clause_type="general", status="approved", risk_explanation="platform"),
        ClausePolicy(org_id=org_a.id, clause_type="liability", status="prohibited", risk_explanation="SYNTHETIC-A"),
        ClausePolicy(org_id=org_b.id, clause_type="liability", status="prohibited", risk_explanation="SYNTHETIC-B"),
    ])
    templates = {}
    for key, owner in (("shared", None), ("a", users["a"].id), ("b", users["b"].id)):
        t = Template(name=f"synthetic-{key}", contract_type="supply", xml_content="<contract/>",
                     owner_id=owner, active=True, version=str(len(templates)+1)+".0")
        test_db.add(t)
        test_db.flush()
        templates[key] = t
    shared = templates["shared"]
    active = TemplateVersion(template_id=shared.id, version=1, content={"text": "platform-original"}, status="active")
    draft = TemplateVersion(template_id=shared.id, version=2, content={"text": "admin-draft"}, status="draft")
    test_db.add_all([active, draft])
    contracts = {}
    for key in ("a", "b"):
        p = tmp_path / f"{key}.txt"
        p.write_text(f"SYNTHETIC PRIVACY MARKER {key}", encoding="utf-8")
        c = Contract(file_name="same.txt", file_path=str(p), document_type="contract",
                     contract_type="supply", assigned_to=users[key].id, status="completed")
        test_db.add(c); contracts[key] = c
    test_db.commit()

    # Real agent + database and deterministic same-second output; no model instantiated.
    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 25, 23, 0, 0, tzinfo=tz)
    monkeypatch.setattr(exports, "datetime", Frozen)
    monkeypatch.setattr(export_routes, "_build_export_agent", lambda db: exports.QuickExportAgent(
        llm_gateway=None, db_session=db, config={"export_dir": str(tmp_path / "exports")}))
    return app, headers, org_a.id, org_b.id, templates, draft.id, contracts


def test_same_second_export_owner_bytes(boundary_api):
    app, headers, _, _, _, _, contracts = boundary_api
    a_id = contracts["a"].id
    with TestClient(app) as client:
        for key, other in (("a", "b"), ("b", "a")):
            assert client.get(f"/contracts/{contracts[other].id}/export?format=txt", headers=headers[key]).status_code == 403
        assert client.get(f"/contracts/{a_id}/export?format=txt").status_code == 401
        outputs = []
        for key in ("a", "b"):
            res = client.post("/contracts/export", headers=headers[key],
                              json={"contract_id": contracts[key].id, "export_format": "txt"})
            assert res.status_code == 200, res.text
            outputs.append(Path(res.json()["file_path"]))
        # Reproduces deterministic existing-path replacement before the first consumer reads.
        assert outputs[0] != outputs[1], f"Both exports use {outputs[0].name}"
        assert outputs[0].read_text() == "SYNTHETIC PRIVACY MARKER a"
        assert outputs[1].read_text() == "SYNTHETIC PRIVACY MARKER b"
        assert all(stat.S_IMODE(path.stat().st_mode) == 0o600 for path in outputs)
        assert all(stat.S_IMODE(path.parent.stat().st_mode) == 0o700 for path in outputs)


def test_same_second_stream_interleave_returns_each_owners_bytes(boundary_api, monkeypatch):
    app, headers, _, _, _, _, contracts = boundary_api
    original_response = export_routes.FileResponse
    a_id, b_id = contracts["a"].id, contracts["b"].id
    paths = []
    triggered = False
    original_call = original_response.__call__
    async def interleaved_call(self, scope, receive, send):
        nonlocal triggered
        paths.append(Path(self.path))
        if not triggered:
            triggered = True
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
                res = await c.get(f"/contracts/{b_id}/export?format=txt", headers=headers["b"])
                assert res.text == "SYNTHETIC PRIVACY MARKER b"
        await original_call(self, scope, receive, send)
    monkeypatch.setattr(original_response, "__call__", interleaved_call)
    with TestClient(app) as client:
        res = client.get(f"/contracts/{a_id}/export?format=txt", headers=headers["a"])
        assert res.text == "SYNTHETIC PRIVACY MARKER a"
        assert res.headers["cache-control"] == "private, no-store"
    assert len(set(paths)) == 2 and all(not p.exists() for p in paths)


def test_shared_template_is_read_only_for_nonadmin(boundary_api):
    app, headers, _, _, templates, draft, _ = boundary_api
    template_id = templates["shared"].id
    url = f"/v2/templates/{template_id}/versions"
    with TestClient(app) as client:
        for key in ("a", "b", "demo"):
            assert client.get(url, headers=headers[key]).status_code == 200
            assert client.post(url, headers=headers[key], json={"template_id": template_id, "content": {"text":"unauthorized"}}).status_code == 403
            assert client.post(f"/v2/templates/versions/{draft}/activate", headers=headers[key]).status_code == 403
        assert client.get(url).status_code == 401
        assert client.get(url + "/active", headers=headers["a"]).json()["content"]["text"] == "platform-original"
        own = templates["a"].id
        own_url = f"/v2/templates/{own}/versions"
        assert client.post(own_url, headers=headers["b"], json={"template_id":own,"content":{"text":"bad"}}).status_code == 404
        assert client.post(own_url, headers=headers["a"], json={"template_id":own,"content":{"text":"mine"}}).status_code == 201
        assert client.post(url, headers=headers["admin"], json={"template_id":template_id,"content":{"text":"admin"}}).status_code == 201
        assert client.post(f"/v2/templates/versions/{draft}/activate", headers=headers["admin"]).status_code == 200


def test_clause_policy_org_membership_and_admin_write(boundary_api):
    app, headers, a, b, _, _, _ = boundary_api
    url = "/v2/clause-policies"
    with TestClient(app) as client:
        assert client.get(url).status_code == 401
        for key in ("a", "member", "demo", "former"):
            # No org parameter gives only public policies, never the global database.
            res = client.get(url, headers=headers[key])
            assert res.status_code == 200
            assert {x["risk_explanation"] for x in res.json()} == {"platform"}
            for route in (url, url + "/check", url + "/prohibited"):
                assert client.get(route, params={"org_id": b, "clause_type":"liability"}, headers=headers[key]).status_code == 403
            assert client.post(url, headers=headers[key], json={"org_id":b,"clause_type":"termination","status":"prohibited"}).status_code == 403
            assert client.post(url, headers=headers[key], json={"clause_type":"termination","status":"prohibited"}).status_code == 403
        for key in ("a", "member"):
            res = client.get(url, params={"org_id":a}, headers=headers[key])
            assert {x["risk_explanation"] for x in res.json()} == {"platform", "SYNTHETIC-A"}
        assert client.get(url, params={"org_id":a}, headers=headers["former"]).status_code == 403
        assert client.post(url, headers=headers["member"], json={"org_id":a,"clause_type":"financial","status":"risky"}).status_code == 403
        assert client.post(url, headers=headers["a"], json={"org_id":a,"clause_type":"financial","status":"risky"}).status_code == 201
        assert client.get(url + "/check", params={"org_id":a,"clause_type":"financial"}, headers=headers["member"]).json()["allowed"] is False
        assert client.get(url, params={"org_id":b}, headers=headers["admin"]).status_code == 200
        assert client.post(url, headers=headers["admin"], json={"clause_type":"financial","status":"approved"}).status_code == 201


def test_stream_cleanup_when_send_aborts(tmp_path):
    directory = tmp_path / "export-test"
    directory.mkdir()
    path = directory / "synthetic.txt"
    path.write_text("synthetic")
    response = export_routes.PrivateExportResponse(path, filename="sample.txt")
    async def receive():
        return {"type": "http.request"}
    async def abort(_message):
        raise ConnectionError("synthetic aborted download")
    with pytest.raises(ConnectionError):
        asyncio.run(response({"type": "http", "method": "GET", "headers": []}, receive, abort))
    assert not directory.exists()


def test_v1_version_compare_rejects_foreign_version_id(boundary_api, test_db):
    app, headers, _, _, _, _, contracts = boundary_api
    a, b = contracts["a"], contracts["b"]
    va = ContractVersion(contract_id=a.id, version_number=1, file_path=a.file_path)
    vb = ContractVersion(contract_id=b.id, version_number=1, file_path=b.file_path)
    test_db.add_all([va, vb])
    test_db.commit()
    with TestClient(app) as client:
        for from_id, to_id in ((va.id, vb.id), (vb.id, va.id)):
            response = client.post(f"/contracts/{a.id}/compare", headers=headers["a"],
                                   json={"from_version_id": from_id, "to_version_id": to_id})
            assert response.status_code == 404
        assert client.get(f"/contracts/{b.id}/versions", headers=headers["a"]).status_code == 403
        assert client.get(f"/contracts/{b.id}/download", headers=headers["a"]).status_code == 403
        response = client.get(f"/contracts/{a.id}/download", headers=headers["a"])
        assert response.text == "SYNTHETIC PRIVACY MARKER a"
        assert response.headers["cache-control"] == "private, no-store"
