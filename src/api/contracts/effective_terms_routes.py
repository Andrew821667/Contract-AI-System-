"""Owner-scoped, read-only scenario for applicable contract terms."""
from datetime import date
from pathlib import Path
from typing import Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session

from src.api.dependencies import get_current_user
from src.models.auth_models import User
from src.models.contract_relations_models import ContractRelation
from src.models.database import Contract, get_db
from src.services.document_parser import DocumentParser
from src.services.effective_terms import TermConfirmation, TermDocument, build_effective_terms

router = APIRouter()
_MAX_DOCS = 30
_MAX_BYTES = 20 * 1024 * 1024


class Confirmation(BaseModel):
    status: Literal["unknown", "confirmed", "draft", "excluded"] = "unknown"
    effective_from: Optional[date] = None

    @model_validator(mode="after")
    def confirmed_date(self):
        if self.status == "confirmed" and not self.effective_from:
            raise ValueError("Укажите дату начала действия подтверждённого документа")
        return self


class EffectiveTermsRequest(BaseModel):
    root_id: Optional[str] = Field(default=None, max_length=36)
    as_of: date = Field(default_factory=date.today)
    confirmations: Dict[str, Confirmation] = Field(default_factory=dict, max_length=_MAX_DOCS)


def _scoped(db, user, org_id):
    return db.query(Contract).filter(
        Contract.assigned_to == user.id,
        Contract.organization_id == org_id,
        Contract.status != "deleted",
    )


def _linked(db, user, org_id, doc_id, parents=False):
    edge = ContractRelation.parent_contract_id if parents else ContractRelation.child_contract_id
    anchor = ContractRelation.child_contract_id if parents else ContractRelation.parent_contract_id
    return (_scoped(db, user, org_id).add_entity(ContractRelation)
            .join(ContractRelation, edge == Contract.id)
            .filter(anchor == doc_id).order_by(Contract.id, ContractRelation.id)
            .limit(_MAX_DOCS + 1).all())


def _root_options(db, user, doc):
    pending, visited, roots = [doc], set(), {}
    while pending:
        item = pending.pop()
        if item.id in visited:
            continue
        visited.add(item.id)
        if len(visited) > _MAX_DOCS:
            raise HTTPException(422, "Группа документов слишком велика для карты условий")
        links = _linked(db, user, doc.organization_id, item.id, parents=True)
        if len(links) > _MAX_DOCS:
            raise HTTPException(422, "Слишком много связей — уточните основной договор")
        if links:
            pending.extend(parent for parent, _ in links)
        elif item.document_type != "derivative":
            roots[item.id] = item
    return sorted(roots.values(), key=lambda c: (c.file_name, c.id))


def _family(db, user, root):
    queue = [(root, [], 0)]
    found = {}
    edge_types = {}
    while queue:
        doc, links, depth = queue.pop(0)
        if doc.id in found:
            # Repeated/cyclic paths: do not infer applicability from these edges.
            if doc.id != root.id:
                edge_types[doc.id]["ambiguous"] = True
            continue
        found[doc.id] = doc
        if len(found) > _MAX_DOCS:
            raise HTTPException(422, "Группа документов слишком велика для карты условий")
        edge_types[doc.id] = {"relation": links[0].relation_type if links else "main",
                              "ambiguous": depth > 1 or len(links) > 1}
        children = _linked(db, user, root.organization_id, doc.id)
        if len(children) > _MAX_DOCS:
            raise HTTPException(422, "Слишком много связанных документов для карты условий")
        grouped = {}
        for child, link in children:
            if child.id == root.id:
                raise HTTPException(422, "Обнаружена циклическая связь документов")
            grouped.setdefault(child.id, (child, []))[1].append(link)
        for child, child_links in grouped.values():
            # Unrelated visible parents make scope ambiguous; no foreign details returned.
            parent_ids = {p.id for p, _ in _linked(db, user, root.organization_id, child.id, parents=True)}
            queue.append((child, child_links, depth + 1 if len(parent_ids) == 1 else max(2, depth + 1)))
    return found, edge_types


def _parse(doc, parser):
    try:
        path = Path(doc.file_path)
        return parser.parse(str(path)) if path.is_file() else None
    except Exception as exc:
        # Log the failure type, not a document path, content or parser error text.
        logger.warning("Effective-terms document parsing failed: {}", type(exc).__name__)
        return None


@router.post("/{contract_id}/effective-terms")
def effective_terms(
    contract_id: str,
    data: EffectiveTermsRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Evaluate a lawyer-confirmed scenario without persisting or changing documents."""
    doc = db.query(Contract).filter(
        Contract.id == contract_id,
        Contract.assigned_to == current_user.id,
        Contract.status != "deleted",
    ).first()
    if not doc:
        raise HTTPException(404, "Договор не найден")
    roots = _root_options(db, current_user, doc)
    choices = [{"id": root.id, "file_name": root.file_name} for root in roots]
    if not roots or (len(roots) > 1 and not data.root_id):
        return {"root_id": None, "root_options": choices, "requires_review": True,
                "documents": [], "clauses": [], "unresolved": [],
                "warnings": ["Укажите основной договор" if roots else "Основной договор не определён; проверьте связи."],
                "as_of": data.as_of, "scope": "explicit_numbered_clauses"}
    root = next((r for r in roots if r.id == data.root_id), None) if data.root_id else roots[0]
    if not root:
        raise HTTPException(404, "Основной договор не найден")
    family, edges = _family(db, current_user, root)
    if doc.id not in family or not set(data.confirmations).issubset(family):
        raise HTTPException(422, "Подтверждения должны относиться к выбранной группе документов")
    total_bytes = 0
    for item in family.values():
        try:
            total_bytes += Path(item.file_path).stat().st_size
        except OSError:
            continue
    if total_bytes > _MAX_BYTES:
        raise HTTPException(422, "Размер группы превышает 20 МБ; разделите документы для проверки")
    parser = DocumentParser()
    parser._redis = None  # Read original files only; no shared cache writes.
    source_docs = [TermDocument(item.id, item.file_name, edges[item.id]["relation"],
                               _parse(item, parser), edges[item.id]["ambiguous"])
                   for item in family.values()]
    confirmations = {key: TermConfirmation(value.status, value.effective_from)
                     for key, value in data.confirmations.items()}
    try:
        result = build_effective_terms(source_docs, confirmations, data.as_of)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {**result, "root_id": root.id, "root_options": choices}
