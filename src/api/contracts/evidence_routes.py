"""Evidence for the owner's finished contract analysis."""
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from src.api.dependencies import get_current_user
from src.models.analyzer_models import ContractRisk
from src.models.auth_models import User
from src.models.database import AnalysisResult, Contract, get_db
from src.services.analysis_evidence import as_dict, build_report

router = APIRouter()


@router.get('/{contract_id}/analysis-evidence')
def get_analysis_evidence(contract_id: str, response: Response, analysis_id: str | None = None,
                          current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Never re-parse files or call an LLM; only use the owner's stored result."""
    contract = db.query(Contract).filter_by(id=contract_id, assigned_to=current_user.id).first()
    if contract is None or contract.status == 'deleted':
        raise HTTPException(404, 'Contract not found')
    if contract.status != 'completed':
        raise HTTPException(409, 'Analysis not completed')
    query = db.query(AnalysisResult).filter_by(contract_id=contract_id)
    if analysis_id:
        query = query.filter_by(id=analysis_id)
    analysis = query.order_by(AnalysisResult.created_at.desc(), AnalysisResult.version.desc()).first()
    if analysis is None:
        raise HTTPException(404, 'Analysis not found')
    risks = (db.query(ContractRisk).filter_by(analysis_id=analysis.id, contract_id=contract_id)
             .order_by(ContractRisk.id).all())
    response.headers['Cache-Control'] = 'private, no-store'
    return build_report(db, analysis, as_dict(contract.meta_info).get('xml'), risks)
