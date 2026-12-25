"""
Analytics Service for Contract AI System

Provides comprehensive analytics and insights:
- Risk trend analysis
- Cost tracking (LLM usage)
- Productivity metrics (time saved)
- ROI calculation
- Performance benchmarking
- Risk distribution analytics

Features:
- Real-time metrics calculation
- Historical trend analysis
- Predictive analytics
- Export to various formats (JSON, CSV, PDF)
- Integration with ML Risk Predictor

Author: AI Contract System
"""

import os
import tempfile
from typing import Dict, List, Optional, Tuple
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass, asdict
from collections import defaultdict
from enum import Enum
import json

from loguru import logger


class MetricType(str, Enum):
    """Metric type classification"""
    PRODUCTIVITY = "productivity"
    COST = "cost"
    QUALITY = "quality"
    RISK = "risk"
    USER_ENGAGEMENT = "user_engagement"


@dataclass
class AnalyticsMetric:
    """Single analytics metric"""
    name: str
    value: Optional[float]
    unit: str
    metric_type: MetricType
    timestamp: datetime
    trend: Optional[str] = None  # 'up', 'down', 'stable'
    trend_percentage: Optional[float] = None
    benchmark: Optional[float] = None
    basis: str = "recorded"  # recorded, derived, unavailable


@dataclass
class RiskTrend:
    """Risk trend over time"""
    date: datetime
    critical_count: int
    high_count: int
    medium_count: int
    low_count: int
    total_contracts: int
    average_risk_score: Optional[float]


@dataclass
class CostAnalysis:
    """LLM cost analysis"""
    period_start: datetime
    period_end: datetime
    total_cost_usd: Optional[float]
    llm_calls: Optional[int]
    tokens_used: Optional[int]
    cost_per_contract: Optional[float]
    ml_prediction_savings: Optional[float]
    estimated_monthly_cost: Optional[float]
    basis: str = "unavailable"


@dataclass
class ProductivityMetrics:
    """Productivity metrics"""
    contracts_analyzed: Optional[int]
    total_time_saved_hours: Optional[float]
    average_analysis_time_seconds: Optional[float]
    automated_tasks: Optional[int]
    manual_tasks_prevented: Optional[int]
    roi_multiplier: Optional[float]


@dataclass
class RiskDistribution:
    """Risk distribution by category"""
    category: str
    count: int
    percentage: float
    average_severity: float
    trend: str  # 'increasing', 'decreasing', 'stable'


class AnalyticsService:
    """
    Comprehensive Analytics Service

    Responsibilities:
    1. Collect metrics from all system components
    2. Calculate trends and aggregations
    3. Generate insights and recommendations
    4. Provide data for dashboard visualization
    5. Export analytics reports
    """

    def __init__(self, db_session=None, *, load_history=True):
        self.db_session = db_session

        # Metrics storage (in-memory cache, bounded per key)
        self.metrics_cache: Dict[str, List[AnalyticsMetric]] = defaultdict(list)
        self._max_metrics_per_key = 500

        # Load historical data
        if load_history:
            self._load_historical_metrics()

    def _load_historical_metrics(self):
        """Load historical metrics from database"""
        try:
            from ..models import AnalyticsMetricLog
            from datetime import datetime, timedelta, timezone
            # Load metrics from last 90 days
            cutoff_date = datetime.now(timezone.utc) - timedelta(days=90)

            recent_metrics = self.db_session.query(AnalyticsMetricLog).filter(
                AnalyticsMetricLog.timestamp >= cutoff_date
            ).order_by(AnalyticsMetricLog.timestamp.desc()).limit(10000).all()

            # Group metrics by name
            for metric in recent_metrics:
                self.metrics_cache[metric.metric_name].append({
                    'value': metric.value,
                    'timestamp': metric.timestamp,
                    'user_id': metric.user_id,
                    'extra_metadata': metric.extra_metadata
                })

            logger.info(f"📊 Analytics Service initialized - loaded {len(recent_metrics)} historical metrics")

        except Exception as e:
            logger.warning(f"Could not load historical metrics: {e}")
            logger.info("📊 Analytics Service initialized - using in-memory cache only")

    def get_dashboard_summary(
        self,
        user_id: Optional[str] = None,
        period_days: int = 30
    ) -> Dict:
        """
        Get dashboard summary with key metrics

        Returns:
            Dictionary with:
            - headline_metrics: Quick stats (contracts, time saved, etc.)
            - risk_trends: Risk trends over time
            - cost_analysis: Cost breakdown
            - productivity: Productivity metrics
            - top_risks: Most common risks
            - recommendations: Actionable insights
        """
        end_date = datetime.now()
        start_date = end_date - timedelta(days=period_days)

        # Calculate all metrics
        headline = self._calculate_headline_metrics(start_date, end_date, user_id)
        risk_trends = self._calculate_risk_trends(start_date, end_date, user_id)
        costs = self._calculate_cost_analysis(start_date, end_date, user_id)
        productivity = self._calculate_productivity_metrics(start_date, end_date, user_id)
        top_risks = self._get_top_risks(start_date, end_date, user_id, limit=10)
        risk_distribution = self._calculate_risk_distribution(start_date, end_date, user_id)

        # Generate recommendations
        recommendations = self._generate_recommendations(
            headline, risk_trends, costs, productivity
        )

        return {
            'period': {
                'start': start_date.isoformat(),
                'end': end_date.isoformat(),
                'days': period_days
            },
            'headline_metrics': {k: asdict(v) for k, v in headline.items()},
            'risk_trends': [asdict(t) for t in risk_trends],
            'cost_analysis': asdict(costs),
            'productivity': asdict(productivity),
            'top_risks': top_risks,
            'risk_distribution': [asdict(r) for r in risk_distribution],
            'recommendations': recommendations,
            'generated_at': datetime.now().isoformat()
        }

    @staticmethod
    def _visible_contracts(user_id: Optional[str]):
        """Match the dashboard owner's active documents, not the global corpus."""
        from ..models import Contract
        filters = [Contract.status != 'deleted']
        if user_id is not None:
            filters.append(Contract.assigned_to == user_id)
        return filters

    def _analyzed_count(self, start_date, end_date, user_id):
        """Distinct completed documents with a persisted result in the period."""
        from ..models import AnalysisResult, Contract
        try:
            return self.db_session.query(Contract.id).join(
                AnalysisResult, AnalysisResult.contract_id == Contract.id
            ).filter(
                *self._visible_contracts(user_id), Contract.status == 'completed',
                AnalysisResult.created_at >= start_date, AnalysisResult.created_at < end_date
            ).distinct().count()
        except Exception as e:
            logger.warning(f"Analysis count unavailable: {e}")
            return None

    def _risk_query(self, query, start_date, end_date, user_id):
        from ..models import Contract, ContractRisk
        return query.join(Contract, Contract.id == ContractRisk.contract_id).filter(
            *self._visible_contracts(user_id), ContractRisk.created_at >= start_date,
            ContractRisk.created_at < end_date,
        )

    @staticmethod
    def _severity_score():
        from ..models import ContractRisk
        from sqlalchemy import case
        return case(
            (ContractRisk.severity == 'critical', 100.0),
            (ContractRisk.severity == 'high', 75.0),
            (ContractRisk.severity == 'medium', 50.0),
            (ContractRisk.severity == 'low', 25.0),
            (ContractRisk.severity == 'info', 10.0),
            else_=None,
        )

    def _calculate_headline_metrics(
        self,
        start_date: datetime,
        end_date: datetime,
        user_id: Optional[str]
    ) -> Dict[str, AnalyticsMetric]:
        """Report recorded activity; unmeasured savings and acceptance remain unknown."""
        total_contracts = self._analyzed_count(start_date, end_date, user_id)
        previous_contracts = self._analyzed_count(
            start_date - (end_date - start_date), start_date, user_id
        )
        risk_count = avg_risk_score = None
        try:
            from ..models import ContractRisk
            from sqlalchemy import func
            risk_count, avg = self._risk_query(
                self.db_session.query(func.count(ContractRisk.id), func.avg(self._severity_score())),
                start_date, end_date, user_id,
            ).one()
            avg_risk_score = round(float(avg), 1) if avg is not None else None
        except Exception as e:
            logger.warning(f"Risk metrics unavailable: {e}")

        trend = trend_percentage = None
        if total_contracts is not None and previous_contracts is not None:
            trend = 'up' if total_contracts > previous_contracts else (
                'down' if total_contracts < previous_contracts else 'stable'
            )
            if previous_contracts > 0:
                trend_percentage = round(abs(total_contracts - previous_contracts) / previous_contracts * 100, 1)

        def metric(name, value, unit, kind, basis='recorded', **kwargs):
            return AnalyticsMetric(
                name=name, value=value, unit=unit, metric_type=kind, timestamp=end_date,
                basis=basis if value is not None else 'unavailable', **kwargs,
            )

        return {
            'total_contracts': metric('Completed contract analyses', total_contracts, 'contracts',
                                      MetricType.PRODUCTIVITY, trend=trend, trend_percentage=trend_percentage),
            'time_saved': metric('Measured time saved', None, 'hours', MetricType.PRODUCTIVITY),
            'cost_saved': metric('Measured cost saved', None, 'USD', MetricType.COST),
            'total_risks': metric('Recorded risks', risk_count, 'risks', MetricType.RISK),
            'average_risk_score': metric('Weighted risk severity (0–100)', avg_risk_score, 'score',
                                         MetricType.RISK, basis='derived'),
            'acceptance_rate': metric('Measured recommendation acceptance', None, '%', MetricType.QUALITY),
        }

    def _calculate_risk_trends(
        self,
        start_date: datetime,
        end_date: datetime,
        user_id: Optional[str]
    ) -> List[RiskTrend]:
        """Calculate risk trends over time from real DB data"""

        trends = []

        try:
            from ..models import ContractRisk
            from sqlalchemy import func as sqlfunc

            # Weekly buckets
            current_date = start_date
            while current_date < end_date:
                week_end = min(current_date + timedelta(days=7), end_date)

                # Count risks by severity in this week
                severity_counts = self._risk_query(
                    self.db_session.query(ContractRisk.severity, sqlfunc.count(ContractRisk.id)),
                    current_date, week_end, user_id,
                ).group_by(ContractRisk.severity).all()

                severity_map = {s: c for s, c in severity_counts}

                critical = severity_map.get('critical', 0)
                high = severity_map.get('high', 0) + severity_map.get('significant', 0)
                medium = severity_map.get('medium', 0)
                low = severity_map.get('low', 0) + severity_map.get('minor', 0)

                # Contracts in this week
                total_contracts = self._analyzed_count(current_date, week_end, user_id)
                if total_contracts is None:
                    return []

                info = severity_map.get('info', 0)
                total_risks = critical + high + medium + low + info
                avg_risk = None
                if total_risks > 0:
                    avg_risk = (critical * 100 + high * 75 + medium * 50 + low * 25 + info * 10) / total_risks

                trends.append(RiskTrend(
                    date=current_date,
                    critical_count=critical,
                    high_count=high,
                    medium_count=medium,
                    low_count=low,
                    total_contracts=total_contracts,
                    average_risk_score=round(avg_risk, 1) if avg_risk is not None else None
                ))

                current_date = week_end

        except Exception as e:
            logger.warning(f"DB query failed for risk trends: {e}")
            return []

        return trends

    def _calculate_cost_analysis(
        self,
        start_date: datetime,
        end_date: datetime,
        user_id: Optional[str]
    ) -> CostAnalysis:
        """Calculate LLM cost analysis"""

        # LLMCache has no owner identifier; counters are not a per-user cost ledger.
        return CostAnalysis(start_date, end_date, None, None, None, None, None, None)

    def _calculate_productivity_metrics(
        self,
        start_date: datetime,
        end_date: datetime,
        user_id: Optional[str]
    ) -> ProductivityMetrics:
        """No measured manual-review baseline, adoption or cost ledger exists."""
        return ProductivityMetrics(
            contracts_analyzed=self._analyzed_count(start_date, end_date, user_id),
            total_time_saved_hours=None,
            average_analysis_time_seconds=None,
            automated_tasks=None,
            manual_tasks_prevented=None,
            roi_multiplier=None,
        )

    def _get_top_risks(
        self,
        start_date: datetime,
        end_date: datetime,
        user_id: Optional[str],
        limit: int = 10
    ) -> List[Dict]:
        """Get most common risks detected from real DB data"""

        try:
            from ..models import ContractRisk
            from sqlalchemy import func as sqlfunc

            results = (
                self._risk_query(
                    self.db_session.query(
                        ContractRisk.title, ContractRisk.severity,
                        sqlfunc.count(ContractRisk.id).label("count"),
                        sqlfunc.avg(self._severity_score()).label("avg_score"),
                    ),
                    start_date, end_date, user_id,
                )
                .group_by(ContractRisk.title, ContractRisk.severity)
                .order_by(sqlfunc.count(ContractRisk.id).desc())
                .limit(limit)
                .all()
            )

            if results:
                return [
                    {
                        'risk_type': row.title or 'Unknown',
                        'count': row.count,
                        'severity': row.severity or 'medium',
                        'avg_impact_score': round(float(row.avg_score or 0), 1),
                        'trend': 'stable'
                    }
                    for row in results
                ]

        except Exception as e:
            logger.warning(f"DB query failed for top risks: {e}")

        return []

    def _calculate_risk_distribution(
        self,
        start_date: datetime,
        end_date: datetime,
        user_id: Optional[str]
    ) -> List[RiskDistribution]:
        """Calculate risk distribution by category from real DB data"""

        try:
            from ..models import ContractRisk
            from sqlalchemy import func as sqlfunc

            results = (
                self._risk_query(
                    self.db_session.query(
                        ContractRisk.risk_type, sqlfunc.count(ContractRisk.id).label("count"),
                        sqlfunc.avg(self._severity_score()).label("avg_severity"),
                    ),
                    start_date, end_date, user_id,
                )
                .group_by(ContractRisk.risk_type)
                .all()
            )

            if results:
                total_risks = sum(r.count for r in results)
                distributions = []
                for row in results:
                    category = (row.risk_type or 'other').capitalize()
                    distributions.append(RiskDistribution(
                        category=category,
                        count=row.count,
                        percentage=round((row.count / total_risks) * 100, 1) if total_risks > 0 else 0,
                        average_severity=round(float(row.avg_severity or 0), 1),
                        trend='stable'
                    ))
                distributions.sort(key=lambda x: x.count, reverse=True)
                return distributions

        except Exception as e:
            logger.warning(f"DB query failed for risk distribution: {e}")

        return []

    def get_clause_stats(self) -> Dict:
        """Get clause library statistics for analytics dashboard"""
        try:
            from ..models.clause_models import ExtractedClause
            from sqlalchemy import func as sqlfunc

            total = self.db_session.query(sqlfunc.count(ExtractedClause.id)).scalar() or 0

            type_stats = (
                self.db_session.query(
                    ExtractedClause.clause_type,
                    sqlfunc.count(ExtractedClause.id)
                )
                .group_by(ExtractedClause.clause_type)
                .order_by(sqlfunc.count(ExtractedClause.id).desc())
                .all()
            )

            return {
                'total_clauses': total,
                'by_type': [{'type': t, 'count': c} for t, c in type_stats]
            }
        except Exception as e:
            logger.warning(f"Could not get clause stats: {e}")
            return {'total_clauses': 0, 'by_type': []}

    def _generate_recommendations(
        self,
        headline: Dict[str, AnalyticsMetric],
        risk_trends: List[RiskTrend],
        costs: CostAnalysis,
        productivity: ProductivityMetrics
    ) -> List[Dict[str, str]]:
        """Generate actionable recommendations based on analytics"""

        recs = []
        critical = sum(t.critical_count for t in risk_trends)
        if critical > 0:
            recs.append({
                'type': 'warning',
                'title': 'Критические риски',
                'message': f'За период в ваших документах зафиксировано критических рисков: {critical}. '
                           'Проверьте выводы и необходимые действия.',
                'priority': 'high',
            })
        recs.append({
            'type': 'info',
            'title': 'Экономический эффект пока не измерен',
            'message': 'Для расчёта экономии, принятия рекомендаций и окупаемости нужны фактические '
                       'затраты времени, расходы и решения по рекомендациям. Данных пока нет.',
            'priority': 'low',
        })
        return recs

    def export_analytics_report(
        self,
        format: str = 'json',
        period_days: int = 30,
        user_id: Optional[str] = None
    ) -> str:
        """
        Export analytics report

        Args:
            format: 'json', 'csv', or 'pdf'
            period_days: Number of days to include
            user_id: Optional user ID for filtering

        Returns:
            File path to generated report
        """
        if format not in ('json', 'csv', 'pdf'):
            raise ValueError("Unsupported analytics export format")
        dashboard_data = self.get_dashboard_summary(user_id, period_days)
        # A concurrent export must never overwrite another user's report.
        fd, filepath = tempfile.mkstemp(prefix="analytics_report_", suffix=f".{format}")
        os.close(fd)
        try:
            self._write_report(filepath, format, dashboard_data)
        except Exception:
            os.unlink(filepath)
            raise
        logger.info("Analytics report generated")
        return filepath

    def _write_report(self, filepath: str, format: str, dashboard_data: Dict):
        if format == 'json':
            with open(filepath, 'w', encoding='utf-8') as f:
                json.dump(dashboard_data, f, indent=2, ensure_ascii=False, default=str)

        elif format == 'csv':
            # Flatten data to CSV
            import csv
            with open(filepath, 'w', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)

                # Write headline metrics
                writer.writerow(['Metric', 'Value', 'Unit', 'Trend', 'Trend %'])
                for metric in dashboard_data['headline_metrics'].values():
                    writer.writerow([
                        metric['name'],
                        metric['value'] if metric['value'] is not None else 'N/A',
                        metric['unit'],
                        metric.get('trend'),
                        metric.get('trend_percentage')
                    ])

        elif format == 'pdf':
            # Generate PDF report with charts
            import io
            from reportlab.lib import colors
            from reportlab.lib.pagesizes import letter, A4
            from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
            from reportlab.lib.units import inch
            from reportlab.platypus import (
                SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
                PageBreak, Image, KeepTogether
            )
            from reportlab.lib.enums import TA_CENTER, TA_RIGHT, TA_LEFT
            import plotly.graph_objects as go

            logger.info("📄 Generating PDF report with charts...")

            # Create PDF document
            doc = SimpleDocTemplate(filepath, pagesize=A4)
            story = []
            styles = getSampleStyleSheet()

            # Custom styles
            title_style = ParagraphStyle(
                'CustomTitle',
                parent=styles['Heading1'],
                fontSize=24,
                textColor=colors.HexColor('#3B82F6'),
                spaceAfter=30,
                alignment=TA_CENTER
            )

            heading_style = ParagraphStyle(
                'CustomHeading',
                parent=styles['Heading2'],
                fontSize=16,
                textColor=colors.HexColor('#1E40AF'),
                spaceAfter=12,
                spaceBefore=20
            )

            # Title
            story.append(Paragraph("📊 Analytics Report", title_style))
            story.append(Paragraph(
                f"Period: {dashboard_data['period']['start'][:10]} to {dashboard_data['period']['end'][:10]}",
                styles['Normal']
            ))
            story.append(Spacer(1, 0.3*inch))

            # Headline Metrics
            story.append(Paragraph("Key Metrics", heading_style))

            metrics_data = [['Metric', 'Value', 'Unit', 'Trend']]
            for metric_name, metric in dashboard_data['headline_metrics'].items():
                trend_text = f"{metric.get('trend_percentage', 0):+.1f}%" if metric.get('trend_percentage') else 'N/A'
                metrics_data.append([
                    metric['name'],
                    str(metric['value']) if metric['value'] is not None else 'N/A',
                    metric['unit'],
                    trend_text
                ])

            metrics_table = Table(metrics_data, colWidths=[3*inch, 1.5*inch, 1*inch, 1*inch])
            metrics_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#3B82F6')),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
                ('ALIGN', (1, 0), (-1, -1), 'RIGHT'),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('FONTSIZE', (0, 0), (-1, 0), 12),
                ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
                ('BACKGROUND', (0, 1), (-1, -1), colors.beige),
                ('GRID', (0, 0), (-1, -1), 1, colors.black)
            ]))
            story.append(metrics_table)
            story.append(Spacer(1, 0.3*inch))

            # Risk Trends Chart
            if dashboard_data.get('risk_trends'):
                story.append(Paragraph("Risk Trends Over Time", heading_style))

                try:
                    # Create plotly chart
                    risk_data = dashboard_data['risk_trends']
                    dates = [r['date'] for r in risk_data]
                    critical = [r['critical'] for r in risk_data]
                    high = [r['high'] for r in risk_data]
                    medium = [r['medium'] for r in risk_data]

                    fig = go.Figure()
                    fig.add_trace(go.Scatter(x=dates, y=critical, name='Critical', line=dict(color='red')))
                    fig.add_trace(go.Scatter(x=dates, y=high, name='High', line=dict(color='orange')))
                    fig.add_trace(go.Scatter(x=dates, y=medium, name='Medium', line=dict(color='yellow')))

                    fig.update_layout(
                        title='Risk Levels Trend',
                        xaxis_title='Date',
                        yaxis_title='Count',
                        height=400,
                        width=700
                    )

                    # Export to image
                    img_bytes = fig.to_image(format="png", width=700, height=400)
                    img_buffer = io.BytesIO(img_bytes)
                    img = Image(img_buffer, width=6*inch, height=3.4*inch)
                    story.append(img)
                    story.append(Spacer(1, 0.2*inch))

                except Exception as e:
                    logger.warning(f"Could not generate risk trends chart: {e}")
                    story.append(Paragraph("(Chart generation skipped)", styles['Italic']))

            # Top Risks
            story.append(PageBreak())
            story.append(Paragraph("Top Identified Risks", heading_style))

            if dashboard_data.get('top_risks'):
                risks_data = [['Risk', 'Severity', 'Count']]
                for risk in dashboard_data['top_risks'][:10]:
                    risks_data.append([
                        risk.get('risk_type', 'Unknown'),
                        risk.get('severity', 'N/A'),
                        str(risk.get('count', 0))
                    ])

                risks_table = Table(risks_data, colWidths=[4*inch, 1.5*inch, 1*inch])
                risks_table.setStyle(TableStyle([
                    ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#DC2626')),
                    ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                    ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
                    ('ALIGN', (-1, 0), (-1, -1), 'RIGHT'),
                    ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                    ('GRID', (0, 0), (-1, -1), 1, colors.black)
                ]))
                story.append(risks_table)

            story.append(Spacer(1, 0.3*inch))

            # Cost Analysis
            if dashboard_data.get('cost_analysis'):
                story.append(Paragraph("Cost Analysis", heading_style))
                cost_data = dashboard_data['cost_analysis']

                def display_cost(key, fmt):
                    value = cost_data.get(key)
                    return fmt.format(value) if value is not None else 'N/A'

                cost_info = [
                    ['Total LLM Cost', display_cost('total_cost_usd', '${:.2f}')],
                    ['Total Tokens Used', display_cost('tokens_used', '{:,}')],
                    ['Average Cost per Contract', display_cost('cost_per_contract', '${:.2f}')],
                    ['ML Prediction Savings', display_cost('ml_prediction_savings', '${:.2f}')],
                ]

                cost_table = Table(cost_info, colWidths=[4*inch, 2.5*inch])
                cost_table.setStyle(TableStyle([
                    ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
                    ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
                    ('GRID', (0, 0), (-1, -1), 1, colors.grey)
                ]))
                story.append(cost_table)

            story.append(Spacer(1, 0.3*inch))

            # Recommendations
            if dashboard_data.get('recommendations'):
                story.append(PageBreak())
                story.append(Paragraph("💡 Recommendations", heading_style))

                for i, rec in enumerate(dashboard_data['recommendations'], 1):
                    rec_text = f"<b>{i}.</b> {rec}"
                    story.append(Paragraph(rec_text, styles['Normal']))
                    story.append(Spacer(1, 0.1*inch))

            # Footer
            story.append(Spacer(1, 0.5*inch))
            story.append(Paragraph(
                f"Generated at: {dashboard_data['generated_at']}",
                styles['Italic']
            ))
            story.append(Paragraph(
                "Contract AI System - Analytics Report",
                styles['Italic']
            ))

            # Build PDF
            doc.build(story)
            logger.info(f"✅ PDF report generated successfully: {filepath}")

    def track_metric(
        self,
        name: str,
        value: float,
        unit: str,
        metric_type: MetricType,
        user_id: Optional[str] = None,
        contract_id: Optional[int] = None,
        metadata: Optional[Dict] = None
    ):
        """
        Track a custom metric

        Args:
            name: Metric name
            value: Metric value
            unit: Unit of measurement
            metric_type: Type of metric
            user_id: Optional user ID for filtering
            contract_id: Optional contract ID for context
            metadata: Optional additional metadata
        """
        metric = AnalyticsMetric(
            name=name,
            value=value,
            unit=unit,
            metric_type=metric_type,
            timestamp=datetime.now()
        )

        self.metrics_cache[name].append(metric)
        # Trim oldest entries if over limit
        if len(self.metrics_cache[name]) > self._max_metrics_per_key:
            self.metrics_cache[name] = self.metrics_cache[name][-self._max_metrics_per_key:]

        # Persist to database
        try:
            from ..models import AnalyticsMetricLog

            log_entry = AnalyticsMetricLog(
                metric_name=name,
                metric_type=metric_type.value,
                value=value,
                unit=unit,
                user_id=user_id,
                contract_id=contract_id,
                extra_metadata=metadata,
                timestamp=datetime.now()
            )

            self.db_session.add(log_entry)
            self.db_session.commit()

            logger.debug(f"📊 Tracked and persisted metric: {name} = {value} {unit}")

        except Exception as e:
            logger.warning(f"Could not persist metric to database: {e}")
            logger.debug(f"📊 Tracked metric (in-memory only): {name} = {value} {unit}")


# Singleton instance
_analytics_instance = None


def get_analytics_service(db_session=None) -> AnalyticsService:
    """Use the current request session; keep singleton only without a DB."""
    if db_session is not None:
        return AnalyticsService(db_session, load_history=False)
    global _analytics_instance
    if _analytics_instance is None:
        _analytics_instance = AnalyticsService(db_session)
    return _analytics_instance
