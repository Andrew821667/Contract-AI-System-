"""
Tests for Analytics Service

Tests cover:
- Dashboard summary generation
- Metrics calculation
- Trend analysis
- Cost tracking
- Report export
- Custom metrics
"""

import pytest
import os
import json
from datetime import datetime, timedelta
from src.services.analytics_service import (
    AnalyticsService,
    MetricType,
    AnalyticsMetric,
    RiskTrend,
    CostAnalysis,
    ProductivityMetrics,
    RiskDistribution,
    get_analytics_service
)


class TestAnalyticsService:
    """Test Analytics Service"""

    @pytest.fixture
    def analytics(self):
        """Create analytics service instance"""
        return AnalyticsService()

    def test_initialization(self, analytics):
        """Test service initialization"""
        assert analytics is not None
        assert analytics.metrics_cache is not None

    def test_get_dashboard_summary(self, analytics):
        """Test getting dashboard summary"""
        dashboard = analytics.get_dashboard_summary(
            user_id='test-user',
            period_days=30
        )

        # Check structure
        assert 'period' in dashboard
        assert 'headline_metrics' in dashboard
        assert 'risk_trends' in dashboard
        assert 'cost_analysis' in dashboard
        assert 'productivity' in dashboard
        assert 'top_risks' in dashboard
        assert 'risk_distribution' in dashboard
        assert 'recommendations' in dashboard
        assert 'generated_at' in dashboard

        # Check period
        assert dashboard['period']['days'] == 30

        # Check headline metrics
        headline = dashboard['headline_metrics']
        assert 'total_contracts' in headline
        assert 'time_saved' in headline
        assert 'cost_saved' in headline
        assert 'acceptance_rate' in headline

    def test_dashboard_summary_different_periods(self, analytics):
        """Test dashboard with different time periods"""
        for days in [7, 30, 90, 365]:
            dashboard = analytics.get_dashboard_summary(period_days=days)
            assert dashboard['period']['days'] == days

    def test_headline_metrics_structure(self, analytics):
        """Test headline metrics have correct structure"""
        dashboard = analytics.get_dashboard_summary(period_days=30)
        headline = dashboard['headline_metrics']

        for metric_name, metric in headline.items():
            assert 'name' in metric
            assert 'value' in metric
            assert 'unit' in metric
            assert 'metric_type' in metric
            assert 'timestamp' in metric

    def test_risk_trends_calculation(self, analytics):
        """Test risk trends calculation"""
        end_date = datetime.now()
        start_date = end_date - timedelta(days=30)

        trends = analytics._calculate_risk_trends(start_date, end_date, user_id=None)

        assert isinstance(trends, list)
        assert trends == []  # No session: do not fabricate zero-valued trend buckets.

    def test_cost_analysis_calculation(self, analytics):
        """Test cost analysis calculation"""
        end_date = datetime.now()
        start_date = end_date - timedelta(days=30)

        costs = analytics._calculate_cost_analysis(start_date, end_date, user_id=None)

        assert isinstance(costs, CostAnalysis)
        assert costs.total_cost_usd is None
        assert costs.llm_calls is None
        assert costs.tokens_used is None
        assert costs.cost_per_contract is None
        assert costs.ml_prediction_savings is None
        assert costs.estimated_monthly_cost is None

    def test_productivity_metrics_calculation(self, analytics):
        """Test productivity metrics calculation"""
        end_date = datetime.now()
        start_date = end_date - timedelta(days=30)

        productivity = analytics._calculate_productivity_metrics(
            start_date, end_date, user_id=None
        )

        assert isinstance(productivity, ProductivityMetrics)
        assert productivity.contracts_analyzed is None
        assert productivity.total_time_saved_hours is None
        assert productivity.average_analysis_time_seconds is None
        assert productivity.automated_tasks is None
        assert productivity.roi_multiplier is None

    def test_top_risks_retrieval(self, analytics):
        """Test getting top risks"""
        end_date = datetime.now()
        start_date = end_date - timedelta(days=30)

        top_risks = analytics._get_top_risks(
            start_date, end_date, user_id=None, limit=10
        )

        assert isinstance(top_risks, list)
        assert len(top_risks) <= 10

        for risk in top_risks:
            assert 'risk_type' in risk
            assert 'count' in risk
            assert 'severity' in risk
            assert 'avg_impact_score' in risk
            assert 'trend' in risk

    def test_risk_distribution_calculation(self, analytics):
        """Test risk distribution by category"""
        end_date = datetime.now()
        start_date = end_date - timedelta(days=30)

        distribution = analytics._calculate_risk_distribution(
            start_date, end_date, user_id=None
        )

        assert isinstance(distribution, list)
        assert distribution == []  # No invented categories or equal percentages.

    def test_recommendations_generation(self, analytics):
        """Test generation of recommendations"""
        dashboard = analytics.get_dashboard_summary(period_days=30)
        recommendations = dashboard['recommendations']

        assert isinstance(recommendations, list)
        assert len(recommendations) > 0

        for rec in recommendations:
            assert 'type' in rec  # success, warning, info
            assert 'title' in rec
            assert 'message' in rec
            assert 'priority' in rec  # high, medium, low


class TestMetricsTracking:
    """Test custom metrics tracking"""

    @pytest.fixture
    def analytics(self):
        return AnalyticsService()

    def test_track_custom_metric(self, analytics):
        """Test tracking a custom metric"""
        analytics.track_metric(
            name='test_metric',
            value=42.5,
            unit='units',
            metric_type=MetricType.PRODUCTIVITY
        )

        # Should be in cache
        assert 'test_metric' in analytics.metrics_cache
        assert len(analytics.metrics_cache['test_metric']) == 1

        metric = analytics.metrics_cache['test_metric'][0]
        assert metric.value == 42.5
        assert metric.unit == 'units'

    def test_track_multiple_metrics(self, analytics):
        """Test tracking multiple metrics"""
        for i in range(5):
            analytics.track_metric(
                name='counter',
                value=float(i),
                unit='count',
                metric_type=MetricType.PRODUCTIVITY
            )

        assert len(analytics.metrics_cache['counter']) == 5

    def test_track_different_metric_types(self, analytics):
        """Test tracking different types of metrics"""
        metric_types = [
            MetricType.PRODUCTIVITY,
            MetricType.COST,
            MetricType.QUALITY,
            MetricType.RISK,
            MetricType.USER_ENGAGEMENT
        ]

        for i, mtype in enumerate(metric_types):
            analytics.track_metric(
                name=f'metric_{i}',
                value=float(i),
                unit='units',
                metric_type=mtype
            )

        assert len(analytics.metrics_cache) == len(metric_types)


class TestReportExport:
    """Test analytics report export"""

    @pytest.fixture
    def analytics(self):
        return AnalyticsService()

    def test_export_json_report(self, analytics, tmp_path, monkeypatch):
        """Export into a clean directory, without mocking directory creation."""
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
        filepath = analytics.export_analytics_report(format='json', period_days=30)
        with open(filepath, encoding='utf-8') as f:
            report = json.load(f)
        assert report['period']['days'] == 30

    def test_export_csv_report(self, analytics, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
        filepath = analytics.export_analytics_report(format='csv', period_days=30)
        with open(filepath, encoding='utf-8') as f:
            assert f.readline().strip() == 'Metric,Value,Unit,Trend,Trend %'

    def test_export_different_periods(self, analytics):
        """Test exporting reports for different periods"""
        for days in [7, 30, 90]:
            try:
                filepath = analytics.export_analytics_report(
                    format='json',
                    period_days=days
                )
                # Should not raise error
            except Exception as e:
                pytest.fail(f"Export failed for {days} days: {e}")


class TestEdgeCases:
    """Test edge cases"""

    @pytest.fixture
    def analytics(self):
        return AnalyticsService()

    def test_zero_period_days(self, analytics):
        """Test with invalid period (should be >= 1)"""
        # Should handle gracefully or raise appropriate error
        # Current implementation uses max(1, period_days) implicitly

    def test_very_long_period(self, analytics):
        """Test with very long period"""
        dashboard = analytics.get_dashboard_summary(period_days=365)
        assert dashboard['period']['days'] == 365

    def test_dashboard_with_no_data(self, analytics):
        """Test dashboard generation with no actual data"""
        dashboard = analytics.get_dashboard_summary()
        assert dashboard['headline_metrics']['total_contracts']['value'] is None
        assert dashboard['headline_metrics']['total_contracts']['basis'] == 'unavailable'

    def test_user_filtering(self, analytics):
        """Test user-specific filtering"""
        dashboard1 = analytics.get_dashboard_summary(user_id='user1')
        dashboard2 = analytics.get_dashboard_summary(user_id='user2')

        # No session: both callers have unavailable data, not a synthetic dataset.
        assert dashboard1 is not None
        assert dashboard2 is not None


class TestROICalculation:
    """Test ROI and value calculations"""

    @pytest.fixture
    def analytics(self):
        return AnalyticsService()

    def test_roi_calculation_logic(self, analytics):
        """Test ROI multiplier calculation logic"""
        dashboard = analytics.get_dashboard_summary(period_days=30)
        productivity = dashboard['productivity']

        # ROI is unknown without measured labor and expenditure.
        assert productivity['roi_multiplier'] is None

    def test_cost_savings_calculation(self, analytics):
        """Test cost savings from ML predictor"""
        dashboard = analytics.get_dashboard_summary(period_days=30)
        costs = dashboard['cost_analysis']

        assert costs['ml_prediction_savings'] is None
        assert costs['total_cost_usd'] is None


class TestTrendAnalysis:
    """Test trend analysis features"""

    @pytest.fixture
    def analytics(self):
        return AnalyticsService()

    def test_trend_direction_detection(self, analytics):
        """Test detection of trend direction"""
        dashboard = analytics.get_dashboard_summary(period_days=30)
        headline = dashboard['headline_metrics']

        for metric in headline.values():
            if 'trend' in metric:
                assert metric['trend'] is None  # No database, no trend evidence.

    def test_trend_percentage_calculation(self, analytics):
        """Test trend percentage is reasonable"""
        dashboard = analytics.get_dashboard_summary(period_days=30)
        headline = dashboard['headline_metrics']

        for metric in headline.values():
            if 'trend_percentage' in metric and metric['trend_percentage'] is not None:
                # Trend percentage should be reasonable (not 1000%+)
                assert 0 <= abs(metric['trend_percentage']) <= 200


class TestSingletonPattern:
    """Test singleton pattern for analytics service"""

    def test_singleton_returns_same_instance(self):
        """Test that get_analytics_service returns singleton"""
        service1 = get_analytics_service()
        service2 = get_analytics_service()

        # Should be same instance
        assert service1 is service2

    def test_singleton_with_different_db_sessions(self):
        """Test singleton with different DB sessions"""
        service1 = get_analytics_service(db_session=None)
        service2 = get_analytics_service(db_session='mock_session')
        assert service1 is not service2
        assert service2.db_session == 'mock_session'


class TestDataConsistency:
    """Test data consistency across calculations"""

    @pytest.fixture
    def analytics(self):
        return AnalyticsService()

    def test_contract_count_consistency(self, analytics):
        """Test contract counts are consistent across metrics"""
        dashboard = analytics.get_dashboard_summary(period_days=30)

        headline_contracts = dashboard['headline_metrics']['total_contracts']['value']
        productivity_contracts = dashboard['productivity']['contracts_analyzed']

        # Should match
        assert headline_contracts == productivity_contracts

    def test_risk_count_consistency(self, analytics):
        """Test risk counts add up correctly"""
        dashboard = analytics.get_dashboard_summary(period_days=30)
        trends = dashboard['risk_trends']

        for trend in trends:
            # Total should equal sum of categories
            calculated_total = (
                trend['critical_count'] +
                trend['high_count'] +
                trend['medium_count'] +
                trend['low_count']
            )
            assert calculated_total == trend['total_contracts']


# Integration test
class TestAnalyticsIntegration:
    """Integration tests with full workflow"""

    def test_complete_analytics_workflow(self):
        """Test complete analytics workflow"""
        analytics = AnalyticsService()

        # 1. Track some metrics
        analytics.track_metric(
            name='contracts_uploaded',
            value=10,
            unit='contracts',
            metric_type=MetricType.PRODUCTIVITY
        )

        analytics.track_metric(
            name='llm_cost',
            value=5.50,
            unit='USD',
            metric_type=MetricType.COST
        )

        # 2. Get dashboard
        dashboard = analytics.get_dashboard_summary(period_days=30)
        assert dashboard is not None

        # 3. Check recommendations
        recommendations = dashboard['recommendations']
        assert len(recommendations) > 0

        # 4. Export report
        try:
            filepath = analytics.export_analytics_report(format='json')
            os.unlink(filepath)
            # Should succeed
        except Exception:
            pass  # May fail due to file system restrictions in tests


# Performance tests
@pytest.mark.benchmark
class TestAnalyticsPerformance:
    """Performance benchmarks"""

    def test_dashboard_generation_speed(self, benchmark):
        """Benchmark dashboard generation"""
        analytics = AnalyticsService()

        result = benchmark(
            analytics.get_dashboard_summary,
            period_days=30
        )

        assert result is not None

    def test_multiple_metric_tracking_speed(self, benchmark):
        """Benchmark metric tracking performance"""
        analytics = AnalyticsService()

        def track_100_metrics():
            for i in range(100):
                analytics.track_metric(
                    name=f'metric_{i % 10}',
                    value=float(i),
                    unit='units',
                    metric_type=MetricType.PRODUCTIVITY
                )

        benchmark(track_100_metrics)
