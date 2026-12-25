"""Draft negotiation strategy for existing, owner-scoped contract analysis.

No model calls or external communication: the lawyer explicitly chooses all
positions. Internal negotiation limits never enter a counterparty protocol.
"""

from datetime import datetime
from hashlib import sha256
from io import BytesIO
import re
from typing import Literal
from uuid import NAMESPACE_URL, uuid5

from fastapi import HTTPException
from lxml import etree
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.api.contracts.utils import load_json_dict
from src.models.analyzer_models import ContractRisk, ContractSuggestedChange
from src.models.auth_models import User
from src.models.database import AnalysisResult, Contract
from src.services.disagreement_service import DisagreementProtocol, DisagreementService, Objection
from src.utils.xml_security import XMLSecurityError, parse_xml_safely

from .models import Negotiation


MAX_ROWS = 300
DRAFT_STATUS = 'matrix_draft'


class MatrixRowEdit(BaseModel):
    risk_id: int = Field(gt=0)
    stance: Literal['review', 'must_change', 'conditional', 'omit'] = 'review'
    reference: str = Field('', max_length=500)
    original_text: str = Field('', max_length=16000)
    proposed_text: str = Field('', max_length=16000)
    external_reason: str = Field('', max_length=5000)
    legal_basis: str = Field('', max_length=3000)
    concession_limit: str = Field('', max_length=5000)
    exchange: str = Field('', max_length=5000)
    confirmed: bool = False

    @model_validator(mode='after')
    def valid_docx_text(self):
        for value in self.model_dump().values():
            if isinstance(value, str) and re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]', value):
                raise ValueError('Недопустимый символ в тексте пункта')
        return self


class MatrixDraft(BaseModel):
    analysis_id: str = Field(min_length=1, max_length=36)
    source_hash: str = Field(pattern=r'^[a-f0-9]{64}$')
    revision: int = Field(default=0, ge=0)
    goal: str = Field('', max_length=2000)
    strategy: Literal['strict', 'balanced', 'cooperative'] = 'balanced'
    rows: list[MatrixRowEdit] = Field(default_factory=list, max_length=MAX_ROWS)

    @model_validator(mode='after')
    def validate_rows(self):
        if len({r.risk_id for r in self.rows}) != len(self.rows):
            raise ValueError('Повторы рисков недопустимы')
        if len(self.model_dump_json()) > 1_000_000:
            raise ValueError('Черновик слишком большой, сократите текст')
        return self


def _get_xml(contract: Contract):
    xml = load_json_dict(contract.meta_info).get('xml')
    if not isinstance(xml, str):
        xml = ''
    fingerprint = sha256(xml.encode('utf-8')).hexdigest()
    root = None
    if xml and len(xml.encode('utf-8')) <= 20_000_000:
        try:
            root = parse_xml_safely(xml)
        except (XMLSecurityError, etree.XMLSyntaxError):
            pass
    return root, fingerprint


def _source_for_risk(root, risk: ContractRisk) -> tuple[str, str, str]:
    """Resolve only explicit numeric paths; no arbitrary XPath from LLM output."""
    path = (risk.xpath_location or '').strip()
    if root is not None and root.tag == 'contract':
        clause = re.fullmatch(r'/?(?:contract/)?clauses/clause\[([1-9]\d{0,6})\]', path)
        table = re.fullmatch(r'/?(?:contract/)?tables/table\[([1-9]\d{0,6})\]/row\[([1-9]\d{0,6})\]', path)
        if clause:
            idx = int(clause[1])
            nodes = root.findall('./clauses/clause')
            if idx <= len(nodes):
                elem = nodes[idx - 1]
                title = (elem.findtext('title') or '').strip()
                text = '\n'.join(''.join(p.itertext()) for p in elem.findall('./content/paragraph')).strip()
                if not text:
                    text = title  # Same heading-only source as analysis evidence.
                if text:
                    return title or f'Раздел {idx}', text, 'located'
        elif table:
            table_idx = int(table[1])
            row_idx = int(table[2])
            tables = root.findall('./tables/table')
            if table_idx <= len(tables):
                rows = tables[table_idx - 1].findall('./row')
                if row_idx <= len(rows):
                    cells = [''.join(cell.itertext()).strip() for cell in rows[row_idx - 1].findall('./cell')]
                    text = ' | '.join(cells)
                    if any(cells):
                        return f'Таблица {table_idx}, строка {row_idx}', text, 'located'
    return risk.section_name or '', '', 'unresolved'


class NegotiationMatrix:
    def __init__(self, db: Session, contract: Contract, user: User):
        # Even platform administrators should not read a client's private strategy.
        if contract.assigned_to != user.id:
            raise HTTPException(403, 'Матрица доступна только владельцу документа')
        if contract.status == 'deleted':
            raise HTTPException(404, 'Документ удалён')
        self.db = db
        self.contract = contract
        self.user = user
        self.analysis = (
            db.query(AnalysisResult)
            .filter(AnalysisResult.contract_id == contract.id)
            .order_by(AnalysisResult.created_at.desc(), AnalysisResult.version.desc(), AnalysisResult.id.desc())
            .first()
            if contract.status == 'completed' else None
        )
        self.root, self.source_hash = _get_xml(contract)

    def _draft_id(self) -> str:
        key = f'contract-ai:negotiation-matrix:{self.user.id}:{self.contract.organization_id}:{self.contract.id}:{self.analysis.id}:{self.source_hash}'
        return str(uuid5(NAMESPACE_URL, key))

    def _saved(self, lock: bool = False):
        query = self.db.query(Negotiation).filter(
            Negotiation.id == self._draft_id(),
            Negotiation.document_id == self.contract.id,
            Negotiation.user_id == self.user.id,
            Negotiation.organization_id == self.contract.organization_id,
            Negotiation.analysis_id == self.analysis.id,
            Negotiation.status == DRAFT_STATUS,
        )
        if lock:
            query = query.with_for_update()
        return query.first()

    def _risks(self) -> list[ContractRisk]:
        rows = self.db.query(ContractRisk).filter(
            ContractRisk.contract_id == self.contract.id,
            ContractRisk.analysis_id == self.analysis.id,
        ).all()
        weight = {'critical': 0, 'high': 1, 'medium': 2, 'low': 3, 'info': 4}
        return sorted(rows, key=lambda row: (weight.get(row.severity, 9), row.id))

    def view(self) -> dict:
        if not self.analysis:
            return {'ready': False, 'contract_id': self.contract.id, 'candidates': [], 'draft': None}
        risks = self._risks()
        changes = self.db.query(ContractSuggestedChange).filter(
            ContractSuggestedChange.contract_id == self.contract.id,
            ContractSuggestedChange.analysis_id == self.analysis.id,
            ContractSuggestedChange.status.in_(['pending', 'approved', 'modified']),
        ).order_by(ContractSuggestedChange.id).all()
        suggestions = {}
        for change in changes:
            if change.related_risk_id is not None and change.suggested_text:
                suggestions.setdefault(change.related_risk_id, []).append(change.suggested_text)
        candidates = []
        for risk in risks:
            ref, text, source_status = _source_for_risk(self.root, risk)
            candidates.append({
                'risk_id': risk.id,
                'severity': risk.severity,
                'title': risk.title,
                'description': risk.description,
                'consequences': risk.consequences or '',
                'xpath': risk.xpath_location or '',
                'reference': ref,
                'original_text': text,
                'source_status': source_status,
                'suggestions': list(dict.fromkeys(suggestions.get(risk.id, []))),
            })
        saved = self._saved()
        # The stored payload is limited to user's editable strategy, never a copy of the risks.
        draft = (saved.position_metadata or {}).get('matrix') if saved else None
        if draft is None:
            draft = MatrixDraft(analysis_id=self.analysis.id, source_hash=self.source_hash).model_dump()
        return {
            'ready': True, 'contract_id': self.contract.id, 'contract_name': self.contract.file_name,
            'analysis_id': self.analysis.id, 'analysis_date': self.analysis.created_at.isoformat() if self.analysis.created_at else None,
            'source_hash': self.source_hash, 'candidates': candidates, 'draft': draft,
        }

    def _validate(self, body: MatrixDraft) -> None:
        if not self.analysis or body.analysis_id != self.analysis.id or body.source_hash != self.source_hash:
            raise HTTPException(409, 'Договор или анализ изменились. Обновите матрицу.')
        allowed = {r.id for r in self._risks()}
        if any(row.risk_id not in allowed for row in body.rows):
            raise HTTPException(422, 'В черновике есть риск из другого договора или анализа')

    def save(self, body: MatrixDraft) -> dict:
        self._validate(body)
        saved = self._saved(lock=True)
        revision = ((saved.position_metadata or {}).get('matrix') or {}).get('revision', 0) if saved else 0
        if revision != body.revision:
            raise HTTPException(409, 'Черновик уже изменён. Обновите матрицу.')
        draft = body.model_dump()
        draft['revision'] = revision + 1
        if saved is None:
            saved = Negotiation(
                id=self._draft_id(), document_id=self.contract.id, user_id=self.user.id,
                organization_id=self.contract.organization_id, analysis_id=self.analysis.id,
                goal=body.goal, status=DRAFT_STATUS, objections_count=0, by_priority={},
                position_metadata={'matrix': draft},
            )
            self.db.add(saved)
        else:
            saved.goal = body.goal
            saved.position_metadata = {'matrix': draft}
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            raise HTTPException(409, 'Черновик уже создан. Обновите матрицу.')
        return draft

    def export(self, body: MatrixDraft) -> BytesIO:
        self._validate(body)
        saved = self._saved()
        revision = ((saved.position_metadata or {}).get('matrix') or {}).get('revision', 0) if saved else 0
        if revision != body.revision:
            raise HTTPException(409, 'Черновик уже изменён. Обновите матрицу.')
        selected = [r for r in body.rows if r.stance in ('must_change', 'conditional')]
        if not selected:
            raise HTTPException(422, 'Выберите хотя бы одно изменение')
        # The reviewer can edit or correct the source, but must explicitly confirm it.
        if any(not (r.confirmed and r.reference.strip() and r.original_text.strip() and r.proposed_text.strip()) for r in selected):
            raise HTTPException(422, 'У каждого выбранного изменения подтвердите пункт, исходную и предлагаемую редакции')
        if any(r.stance == 'conditional' and not (r.concession_limit.strip() and r.exchange.strip()) for r in selected):
            raise HTTPException(422, 'Для допустимых уступок определите предел уступки и встречное условие')
        objections = [Objection(
            section_title=r.reference.strip(), original_text=r.original_text.strip(),
            proposed_formulation=r.proposed_text.strip(), issue_description=r.external_reason.strip(),
            legal_basis=r.legal_basis.strip(),
        ) for r in selected]
        # No severity, internal strategy, goal, fallback or exchange goes into this file.
        protocol = DisagreementProtocol(
            contract_name=self.contract.file_name, date=datetime.now().strftime('%d.%m.%Y'),
            objections=objections,
        )
        buf = BytesIO()
        DisagreementService._save_to_docx(protocol, buf, draft=True)
        buf.seek(0)
        return buf
