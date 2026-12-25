"""Contract performance register: real synthetic DOCX and isolated API/DB."""
from datetime import date, timedelta

import httpx
import pytest
from docx import Document
from fastapi import FastAPI

from src.api.contracts.routes import router
from src.api.dependencies import get_current_user
from src.models import Contract, ContractObligation, User
from src.models.database import get_db
from src.services.document_parser import DocumentParser
from src.services.obligation_extractor import extract_candidates

PREFIX = "/api/v1/contracts"
CONDITIONAL = "Покупатель обязуется оплатить товар в течение 14 календарных дней после получения товара."
FIXED = "Поставщик обязан предоставить акт не позднее 01.12.2026."
UNKNOWN = "Поставщик обязан предоставить паспорт качества."


@pytest.fixture()
def register(test_db, tmp_path, monkeypatch):
    # No Redis or external LLM path, real local document parsing.
    monkeypatch.setattr("src.services.document_parser._get_redis", lambda: None)
    a = User(email="owner@example.test", name="Owner", role="lawyer")
    b = User(email="other@example.test", name="Other", role="admin")
    test_db.add_all([a, b])
    test_db.flush()
    path = tmp_path / "synthetic.docx"
    doc = Document()
    doc.add_heading("Договор поставки от 01.01.2026", level=1)
    doc.add_paragraph(CONDITIONAL)
    doc.add_paragraph(FIXED)
    doc.add_paragraph(UNKNOWN)
    doc.add_paragraph("Покупатель вправе потребовать скидку.")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Сторона"
    table.cell(0, 1).text = "Условие"
    table.cell(1, 0).text = "Заказчик"
    table.cell(1, 1).text = "обязан перечислить аванс до 31.12.2026"
    doc.save(path)
    contract = Contract(file_name=path.name, file_path=str(path), document_type="contract",
                        status="uploaded", assigned_to=a.id, parsed_text="truncated preview")
    test_db.add(contract)
    test_db.commit()
    ctx = {"owner": a}
    app = FastAPI()
    app.include_router(router, prefix=PREFIX)
    app.dependency_overrides[get_db] = lambda: test_db
    app.dependency_overrides[get_current_user] = lambda: ctx["owner"]
    return app, ctx, a, b, contract


def body(candidate, **overrides):
    return {
        "candidate_id": candidate["candidate_id"],
        "confirmed_applicable": True, "party": candidate["party"],
        "action": candidate["action"], "timing_kind": candidate["timing_kind"],
        "timing_text": candidate["timing_text"], "trigger": candidate["trigger"],
        "due_date": candidate["due_date"], "event_date": None, **overrides,
    }


@pytest.mark.asyncio
async def test_real_docx_confirmation_and_due_states(register, test_db):
    app, _, _, _, contract = register
    path = f"{PREFIX}/{contract.id}/obligations"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post(path + "/extract")
        assert resp.status_code == 200
        data = resp.json()
        candidates = data["candidates"]
        assert len(candidates) == 4
        by_text = {x["source_quote"]: x for x in candidates}
        cond, fixed, unknown = by_text[CONDITIONAL], by_text[FIXED], by_text[UNKNOWN]
        assert cond["timing_kind"] == "conditional" and cond["due_date"] is None
        assert cond["trigger"] == "получения товара"
        assert cond["party"] == "Покупатель"
        assert fixed["due_date"] == "2026-12-01"
        assert unknown["timing_kind"] == "unknown"
        assert any("/tables/" in x["source_anchor"] and "аванс" in x["source_quote"] for x in candidates)
        assert not test_db.query(ContractObligation).count()

        assert (await client.post(path, json=body(cond, confirmed_applicable=False))).status_code == 422
        assert (await client.post(path, json=body(cond, due_date="2027-01-15"))).status_code == 422
        assert (await client.post(path, json=body(cond, source_quote="подделка"))).status_code == 422
        saved = await client.post(path, json=body(cond))
        assert saved.status_code == 201, saved.text
        row = saved.json()
        assert row["source_quote"] == CONDITIONAL
        assert row["source_anchor"].endswith("paragraph[1]")
        assert row["due_state"] == "waiting_event"
        assert (await client.post(path, json=body(cond))).status_code == 409

        saved_fixed = await client.post(path, json=body(fixed))
        assert saved_fixed.status_code == 201
        got = (await client.get(path)).json()["items"]
        assert len(got) == 2

        # No deadline before the event; no future event declared as fact.
        patch = path + "/" + row["id"]
        assert (await client.patch(patch, json={"due_date": "2027-01-15"})).status_code == 422
        future = (date.today() + timedelta(days=1)).isoformat()
        assert (await client.patch(patch, json={"event_date": future})).status_code == 422
        event = (date.today() - timedelta(days=15)).isoformat()
        due = (date.today() - timedelta(days=1)).isoformat()
        response = await client.patch(patch, json={"event_date": event, "due_date": due})
        assert response.status_code == 200 and response.json()["due_state"] == "overdue"
        assert (await client.patch(patch, json={"event_date": None})).status_code == 422
        assert (await client.patch(patch, json={"status": "completed"})).json()["due_state"] == "completed"
        portfolio = (await client.get(f"{PREFIX}/obligations/due")).json()
        assert portfolio["total"] == 1
        assert portfolio["items"][0]["id"] == saved_fixed.json()["id"]
        assert (await client.patch(patch, json={"status": "open"})).json()["due_state"] == "overdue"
        assert (await client.get(f"{PREFIX}/obligations/due")).json()["total"] == 2
        again = (await client.post(path + "/extract")).json()
        assert sum(c["already_confirmed"] for c in again["candidates"]) == 2


@pytest.mark.asyncio
async def test_owner_only_even_for_admin_and_deleted_contract(register, test_db):
    app, ctx, a, b, contract = register
    path = f"{PREFIX}/{contract.id}/obligations"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        cond = (await client.post(path + "/extract")).json()["candidates"][0]
        row = (await client.post(path, json=body(cond))).json()
        patch = path + "/" + row["id"]
        ctx["owner"] = b
        assert (await client.get(path)).status_code == 404
        assert (await client.post(path + "/extract")).status_code == 404
        assert (await client.post(path, json=body(cond))).status_code == 404
        assert (await client.patch(patch, json={"status": "completed"})).status_code == 404
        assert (await client.get(f"{PREFIX}/obligations/due")).json()["total"] == 0
        ctx["owner"] = a
        contract.status = "deleted"
        test_db.commit()
        assert (await client.get(path)).status_code == 404
        assert (await client.get(f"{PREFIX}/obligations/due")).json()["total"] == 0


@pytest.mark.asyncio
async def test_changed_source_refuses_stale_candidate(register):
    app, _, _, _, contract = register
    path = f"{PREFIX}/{contract.id}/obligations"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        candidate = (await client.post(path + "/extract")).json()["candidates"][0]
        doc = Document(contract.file_path)
        doc.paragraphs[1].text = CONDITIONAL.replace("14", "30")
        doc.save(contract.file_path)
        assert (await client.post(path, json=body(candidate))).status_code == 409


def test_conflicting_dates_and_indeterminate_deadlines(tmp_path, monkeypatch):
    monkeypatch.setattr("src.services.document_parser._get_redis", lambda: None)
    path = tmp_path / "different_dates.txt"
    path.write_text(
        "Договор от 01.01.2026\n"
        "Покупатель обязан оплатить до 10.02.2026 либо до 15.02.2026.\n"
        "Поставщик обязан предоставить акт в течение 2 рабочих дней после приёмки.\n"
        "Поставщик должен отгрузить товар не позднее 31.02.2026.\n",
        encoding="utf-8",
    )
    candidates = extract_candidates(DocumentParser().parse(str(path)))["candidates"]
    assert candidates[0]["timing_kind"] == "unknown" and candidates[0]["due_date"] is None
    assert candidates[1]["timing_kind"] == "conditional" and candidates[1]["due_date"] is None
    assert candidates[2]["timing_kind"] == "unknown" and candidates[2]["due_date"] is None


def test_distinct_obligations_in_one_paragraph_and_textual_date(tmp_path, monkeypatch):
    monkeypatch.setattr("src.services.document_parser._get_redis", lambda: None)
    path = tmp_path / "multiple.docx"
    doc = Document()
    doc.add_paragraph(
        "Покупатель обязан оплатить товар не позднее 30 декабря 2026 года. "
        "Поставщик обязан направить уведомление в течение 2 (двух) рабочих дней после приёмки."
    )
    doc.save(path)
    items = extract_candidates(DocumentParser().parse(str(path)))["candidates"]
    assert len(items) == 2
    assert items[0]["due_date"] == "2026-12-30"
    assert items[1]["due_date"] is None and items[1]["timing_kind"] == "conditional"
    assert items[0]["candidate_id"] != items[1]["candidate_id"]
    assert items[0]["source_anchor"] == items[1]["source_anchor"]
    assert items[1]["timing_text"].startswith("в течение 2 (двух)")


@pytest.mark.asyncio
async def test_auth_required(register):
    app, _, _, _, contract = register
    app.dependency_overrides.pop(get_current_user)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get(f"{PREFIX}/{contract.id}/obligations")).status_code == 401
        assert (await client.get(f"{PREFIX}/obligations/due")).status_code == 401


def test_numbered_heading_duty_preserved_but_section_label_ignored():
    xml = '''<contract><clauses>
    <clause><title>1. Обязанности сторон</title><content/></clause>
    <clause><title>2. Покупатель обязан перечислить аванс до 31.12.2026.</title>
    <content><paragraph>Порядок расчёта указан в приложении.</paragraph></content></clause>
    </clauses></contract>'''
    data = extract_candidates(xml)
    assert len(data['candidates']) == 1
    row = data['candidates'][0]
    assert row['source_anchor'] == '/contract/clauses/clause[2]/title'
    assert row['party'] == 'Покупатель' and row['due_date'] == '2026-12-31'
