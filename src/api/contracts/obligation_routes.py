"""Owner-scoped performance register. No AI or external notifications."""
from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import case
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.api.dependencies import get_current_user
from src.models import Contract, ContractObligation, User
from src.models.database import get_db
from src.services.document_parser import DocumentParser
from src.services.obligation_extractor import extract_candidates

router = APIRouter()
TimingKind = Literal["fixed", "conditional", "unknown"]
Status = Literal["open", "completed", "cancelled"]


def _check_dates(kind: str, due: date | None, event: date | None, trigger: str | None):
    if kind == "fixed" and (due is None or event is not None or trigger):
        raise ValueError("Для фиксированного срока укажите дату без события.")
    if kind == "conditional":
        if not (trigger and trigger.strip()):
            raise ValueError("Укажите условие наступления срока.")
        if event and event > date.today():
            raise ValueError("Событие ещё не наступило.")
        if due is not None and (event is None or due < event):
            raise ValueError("Срок можно задать после подтверждения события, не раньше его даты.")
    if kind == "unknown" and (due is not None or event is not None or trigger):
        raise ValueError("Для неопределённого срока оставьте даты и событие пустыми.")


class ConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    candidate_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirmed_applicable: Literal[True]
    party: str = Field(min_length=1, max_length=255)
    action: str = Field(min_length=1, max_length=6000)
    timing_kind: TimingKind
    timing_text: str = Field(default="", max_length=6000)
    trigger: str | None = Field(default=None, max_length=6000)
    due_date: date | None = None
    event_date: date | None = None

    @model_validator(mode="after")
    def check_timing(self):
        _check_dates(self.timing_kind, self.due_date, self.event_date, self.trigger)
        return self


class UpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Status | None = None
    event_date: date | None = None
    due_date: date | None = None

    @model_validator(mode="after")
    def check_fields(self):
        if not self.model_fields_set:
            raise ValueError("Передайте хотя бы одно изменение.")
        if "status" in self.model_fields_set and self.status is None:
            raise ValueError("Статус не может быть пустым.")
        return self


def _get_contract(db: Session, owner: User, contract_id: str) -> Contract:
    contract = db.query(Contract).filter(
        Contract.id == contract_id, Contract.assigned_to == owner.id,
        Contract.status != "deleted",
    ).first()
    if contract is None:
        raise HTTPException(404, "Договор не найден")
    return contract


def _source(contract: Contract) -> dict:
    try:
        # parsed_text — это усечённый preview для поиска (10 КБ), не источник
        # реестра. Повторно используем штатный локальный parser полного файла.
        xml = DocumentParser().parse(contract.file_path)
        return extract_candidates(xml)
    except Exception:
        raise HTTPException(
            422, "Не удалось извлечь текст исходного документа. Проверьте файл."
        ) from None


def _row_data(row: ContractObligation, *, as_of: date | None = None) -> dict:
    today = as_of or date.today()
    if row.status != "open":
        state = row.status
    elif row.timing_kind == "conditional" and row.event_date is None:
        state = "waiting_event"
    elif row.due_date is None:
        state = "unset"
    elif row.due_date < today:
        state = "overdue"
    elif row.due_date == today:
        state = "today"
    else:
        state = "upcoming"
    data = {field: getattr(row, field) for field in (
        "id", "contract_id", "candidate_id", "party", "action", "timing_kind",
        "timing_text", "trigger", "event_date", "due_date", "status",
        "source_anchor", "source_quote", "source_fingerprint", "confirmed_at",
        "closed_at", "updated_at",
    )}
    data["due_state"] = state
    return data


def _owned_rows(db: Session, owner: User):
    return db.query(ContractObligation).join(
        Contract, Contract.id == ContractObligation.contract_id
    ).filter(ContractObligation.owner_id == owner.id,
             Contract.assigned_to == owner.id, Contract.status != "deleted")


@router.get("/obligations/due")
def list_due_obligations(
    offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=200),
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    """In-app portfolio reminder list. No mail or calendar events sent."""
    query = _owned_rows(db, current_user).filter(ContractObligation.status == "open")
    # Date-less obligations remain visible, after dated items.
    rows = query.order_by(
        case((ContractObligation.due_date.is_(None), 1), else_=0),
        ContractObligation.due_date, ContractObligation.id,
    ).offset(offset).limit(limit).all()
    return {
        "as_of": date.today(),
        "total": query.count(),
        "items": [_row_data(row) for row in rows],
    }


@router.get("/{contract_id}/obligations")
def list_obligations(
    contract_id: str, current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    contract = _get_contract(db, current_user, contract_id)
    rows = _owned_rows(db, current_user).filter(
        ContractObligation.contract_id == contract.id
    ).order_by(
        case((ContractObligation.due_date.is_(None), 1), else_=0),
        ContractObligation.due_date, ContractObligation.confirmed_at,
    ).all()
    return {"as_of": date.today(), "items": [_row_data(row) for row in rows]}


@router.post("/{contract_id}/obligations/extract")
def suggest_obligations(
    contract_id: str, current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    contract = _get_contract(db, current_user, contract_id)
    result = _source(contract)
    confirmed = {r.candidate_id for r in _owned_rows(db, current_user).filter(
        ContractObligation.contract_id == contract.id
    ).all()}
    for item in result["candidates"]:
        item["already_confirmed"] = item["candidate_id"] in confirmed
    return result


@router.post("/{contract_id}/obligations", status_code=201)
def confirm_obligation(
    contract_id: str, data: ConfirmRequest,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    contract = _get_contract(db, current_user, contract_id)
    if contract.document_type not in {"contract", "derivative"}:
        raise HTTPException(422, "Подтвердите обязательство по действующему договору или приложению.")
    found = next((item for item in _source(contract)["candidates"]
                  if item["candidate_id"] == data.candidate_id), None)
    if found is None:
        raise HTTPException(409, "Источник изменился. Найдите условия заново.")
    row = ContractObligation(
        contract_id=contract.id, owner_id=current_user.id,
        candidate_id=found["candidate_id"], source_anchor=found["source_anchor"],
        source_quote=found["source_quote"], source_fingerprint=found["source_fingerprint"],
        party=data.party, action=data.action, timing_kind=data.timing_kind,
        timing_text=data.timing_text, trigger=data.trigger or None,
        event_date=data.event_date, due_date=data.due_date, status="open",
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        # Не менять уже подтвержденную запись при повторной/конкурентной отправке.
        existing = _owned_rows(db, current_user).filter(
            ContractObligation.contract_id == contract.id,
            ContractObligation.candidate_id == data.candidate_id,
        ).first()
        if existing:
            raise HTTPException(409, "Это обязательство уже есть в реестре.") from None
        raise HTTPException(409, "Не удалось сохранить обязательство.") from None
    db.refresh(row)
    return _row_data(row)


@router.patch("/{contract_id}/obligations/{obligation_id}")
def update_obligation(
    contract_id: str, obligation_id: str, data: UpdateRequest,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    contract = _get_contract(db, current_user, contract_id)
    row = _owned_rows(db, current_user).filter(
        ContractObligation.contract_id == contract.id,
        ContractObligation.id == obligation_id,
    ).first()
    if row is None:
        raise HTTPException(404, "Обязательство не найдено")
    patch = data.model_dump(exclude_unset=True)
    try:
        _check_dates(row.timing_kind, patch.get("due_date", row.due_date),
                     patch.get("event_date", row.event_date), row.trigger)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if row.status != "open" and patch.keys() - {"status"} and patch.get("status") != "open":
        raise HTTPException(409, "Сначала возобновите закрытое обязательство.")
    for key, value in patch.items():
        setattr(row, key, value)
    if "status" in patch:
        row.closed_at = (None if row.status == "open"
                         else row.closed_at or datetime.now(timezone.utc))
    db.commit()
    db.refresh(row)
    return _row_data(row)
