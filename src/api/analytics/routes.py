"""
Analytics API Endpoints

Provides access to analytics dashboard data, metrics, and insights.

Endpoints:
- GET /api/v1/analytics/dashboard - Get dashboard summary
- GET /api/v1/analytics/risks/trends - Get risk trends
- GET /api/v1/analytics/costs - Get cost analysis
- GET /api/v1/analytics/productivity - Get productivity metrics
- POST /api/v1/analytics/export - Export analytics report
- POST /api/v1/analytics/track - Track custom metric

Author: AI Contract System
"""

from typing import Optional
from datetime import datetime
from fastapi import APIRouter, Depends, Query, HTTPException, BackgroundTasks
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from src.services.analytics_service import get_analytics_service, MetricType
from src.models.database import get_db
from src.models.auth_models import User
from src.api.dependencies import get_current_user
from sqlalchemy.orm import Session


# Router
router = APIRouter(tags=["analytics"])


# Request/Response Models
class DashboardRequest(BaseModel):
    """Dashboard request"""
    period_days: int = Field(default=30, ge=1, le=365)
    user_id: Optional[str] = None


class DashboardResponse(BaseModel):
    """Dashboard response with all analytics data"""
    period: dict
    headline_metrics: dict
    risk_trends: list
    cost_analysis: dict
    productivity: dict
    top_risks: list
    risk_distribution: list
    recommendations: list
    generated_at: str


class TrackMetricRequest(BaseModel):
    """Track custom metric request"""
    name: str = Field(..., min_length=1, max_length=100)
    value: float
    unit: str = Field(..., min_length=1, max_length=20)
    metric_type: MetricType


class ExportRequest(BaseModel):
    """Export analytics report request"""
    format: str = Field(default='json', pattern='^(json|csv|pdf)$')
    period_days: int = Field(default=30, ge=1, le=365)
    user_id: Optional[str] = None


# Endpoints

@router.get("/dashboard", response_model=DashboardResponse)
async def get_dashboard(
    period_days: int = Query(default=30, ge=1, le=365),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Get analytics dashboard summary

    Returns comprehensive analytics including:
    - Headline metrics (contracts, time saved, costs)
    - Risk trends over time
    - Cost analysis (LLM usage)
    - Productivity metrics
    - Top 10 risks
    - Risk distribution by category
    - Actionable recommendations

    **Access:** Requires authentication
    """
    # Recalculate from current owners; a cached result can outlive reassignment/deletion.
    analytics = get_analytics_service(db)
    return analytics.get_dashboard_summary(user_id=current_user.id, period_days=period_days)


@router.get("/risks/trends")
async def get_risk_trends(
    period_days: int = Query(default=30, ge=1, le=365),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Get risk trends over time

    Returns daily/weekly risk statistics including count by severity level.

    **Access:** Requires authentication
    """
    analytics = get_analytics_service(db)

    # Use internal method to get just risk trends
    end_date = datetime.now()
    start_date = end_date - timedelta(days=period_days)

    trends = analytics._calculate_risk_trends(start_date, end_date, current_user.id)

    return {
        'period': {
            'start': start_date.isoformat(),
            'end': end_date.isoformat(),
            'days': period_days
        },
        'trends': [asdict(t) for t in trends]
    }


@router.get("/costs")
async def get_cost_analysis(
    period_days: int = Query(default=30, ge=1, le=365),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Get cost analysis (LLM usage, ML savings)

    Returns:
    - Total LLM costs
    - Token usage
    - ML predictor savings
    - Cost per contract
    - Estimated monthly cost

    **Access:** Requires authentication
    """
    analytics = get_analytics_service(db)

    end_date = datetime.now()
    start_date = end_date - timedelta(days=period_days)

    costs = analytics._calculate_cost_analysis(start_date, end_date, current_user.id)

    return asdict(costs)


@router.get("/productivity")
async def get_productivity_metrics(
    period_days: int = Query(default=30, ge=1, le=365),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Get productivity metrics

    Returns:
    - Contracts analyzed
    - Time saved (hours)
    - ROI multiplier
    - Automated tasks count
    - Average analysis time

    **Access:** Requires authentication
    """
    analytics = get_analytics_service(db)

    end_date = datetime.now()
    start_date = end_date - timedelta(days=period_days)

    productivity = analytics._calculate_productivity_metrics(
        start_date, end_date, current_user.id
    )

    return asdict(productivity)


@router.post("/export")
async def export_analytics(
    request: ExportRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Export analytics report

    Generates downloadable report in requested format (JSON, CSV, PDF).

    **Access:** Requires authentication
    """
    analytics = get_analytics_service(db)

    try:
        filepath = analytics.export_analytics_report(
            format=request.format,
            period_days=request.period_days,
            user_id=current_user.id
        )

        if not filepath or not os.path.exists(filepath):
            raise HTTPException(
                status_code=500,
                detail=f"Failed to generate {request.format.upper()} report"
            )

        # FileResponse runs the background task after streaming the private file.
        background_tasks.add_task(os.unlink, filepath)
        media_types = {'json': 'application/json', 'csv': 'text/csv', 'pdf': 'application/pdf'}
        return FileResponse(
            path=filepath,
            filename=f"analytics_report.{request.format}",
            media_type=media_types[request.format],
            headers={"Cache-Control": "no-store"},
            background=background_tasks,
        )

    except Exception as e:
        logger.error(f"Export failed: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")


@router.post("/track")
async def track_metric(
    request: TrackMetricRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Track custom metric

    Allows tracking of custom business metrics for analytics.

    **Access:** Requires authentication
    """
    analytics = get_analytics_service(db)

    analytics.track_metric(
        name=request.name,
        value=request.value,
        unit=request.unit,
        metric_type=request.metric_type,
        user_id=current_user.id,
    )

    return {
        'success': True,
        'message': f'Metric "{request.name}" tracked successfully'
    }


@router.get("/top-risks")
async def get_top_risks(
    limit: int = Query(default=10, ge=1, le=50),
    period_days: int = Query(default=30, ge=1, le=365),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Get most common risks detected

    Returns top N risks by frequency with severity and trend information.

    **Access:** Requires authentication
    """
    analytics = get_analytics_service(db)

    end_date = datetime.now()
    start_date = end_date - timedelta(days=period_days)

    top_risks = analytics._get_top_risks(
        start_date, end_date, current_user.id, limit=limit
    )

    return {
        'period': {
            'start': start_date.isoformat(),
            'end': end_date.isoformat()
        },
        'top_risks': top_risks
    }


# Import needed for datetime
from datetime import timedelta
from dataclasses import asdict
import os
from loguru import logger
from sqlalchemy import func
from src.services.quota_service import get_contract_quota


@router.get("/personal")
async def get_personal_stats(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Личная статистика пользователя.

    Агрегированные метрики за всё время + за последний месяц.
    """
    from src.models.database import Contract
    from src.models.analyzer_models import ContractRisk

    contract_owner_filter = (Contract.assigned_to == current_user.id) & (Contract.status != "deleted")

    # Contracts total
    total_contracts = db.query(func.count(Contract.id)).filter(
        contract_owner_filter
    ).scalar() or 0

    # Contracts this month
    month_start = datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    month_contracts = db.query(func.count(Contract.id)).filter(
        contract_owner_filter,
        Contract.created_at >= month_start
    ).scalar() or 0

    # Risks found
    total_risks = db.query(func.count(ContractRisk.id)).join(
        Contract, Contract.id == ContractRisk.contract_id
    ).filter(
        contract_owner_filter
    ).scalar() or 0

    # Risks by severity
    risk_by_severity = dict(
        db.query(ContractRisk.severity, func.count(ContractRisk.id)).join(
            Contract, Contract.id == ContractRisk.contract_id
        ).filter(
            contract_owner_filter
        ).group_by(ContractRisk.severity).all()
    )

    contract_quota = get_contract_quota(db, current_user)
    return {
        "total_contracts": total_contracts,
        "month_contracts": month_contracts,
        "contracts_month": contract_quota["used"],
        "contracts_today": current_user.contracts_today or 0,
        "llm_requests_today": current_user.llm_requests_today or 0,
        "total_risks": total_risks,
        "risks_by_severity": {
            "critical": risk_by_severity.get("critical", 0),
            "high": risk_by_severity.get("high", 0),
            "medium": risk_by_severity.get("medium", 0),
            "low": risk_by_severity.get("low", 0),
        },
        "subscription_tier": current_user.subscription_tier,
    }


@router.get("/group")
async def get_group_stats(
    org_id: str = Query(..., description="ID организации"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Групповая статистика организации.

    Доступна только участникам организации.
    """
    from src.core.identity_org.models import Organization, OrganizationMembership
    from src.models.database import Contract
    from src.models.analyzer_models import ContractRisk

    # Verify membership
    membership = db.query(OrganizationMembership).join(
        Organization, Organization.id == OrganizationMembership.org_id
    ).filter(
        Organization.active.is_(True),
        OrganizationMembership.user_id == current_user.id,
        OrganizationMembership.org_id == org_id,
        OrganizationMembership.active.is_(True)
    ).first()

    if not membership:
        raise HTTPException(status_code=403, detail="Вы не являетесь участником этой организации")

    # Get all org member IDs
    member_ids = [
        m.user_id for m in db.query(OrganizationMembership.user_id).filter(
            OrganizationMembership.org_id == org_id,
            OrganizationMembership.active.is_(True)
        ).all()
    ]

    org_contracts = (
        Contract.organization_id == org_id,
        Contract.assigned_to.in_(member_ids),
        Contract.status != "deleted",
    )
    # Contracts total for org (membership alone does not grant access to personal files).
    total_contracts = db.query(func.count(Contract.id)).filter(*org_contracts).scalar() or 0

    # This month
    month_start = datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    month_contracts = db.query(func.count(Contract.id)).filter(
        *org_contracts,
        Contract.created_at >= month_start
    ).scalar() or 0

    # Risks total
    total_risks = db.query(func.count(ContractRisk.id)).join(
        Contract, Contract.id == ContractRisk.contract_id
    ).filter(*org_contracts).scalar() or 0

    # Per-member stats
    per_member = []
    for mid in member_ids:
        member_user = db.query(User).filter(User.id == mid).first()
        if not member_user:
            continue
        count = db.query(func.count(Contract.id)).filter(
            *org_contracts, Contract.assigned_to == mid
        ).scalar() or 0
        per_member.append({
            "user_id": mid,
            "name": member_user.name,
            "contracts_count": count,
        })

    per_member.sort(key=lambda x: x["contracts_count"], reverse=True)

    return {
        "org_id": org_id,
        "total_members": len(member_ids),
        "total_contracts": total_contracts,
        "month_contracts": month_contracts,
        "total_risks": total_risks,
        "per_member": per_member,
    }
