#!/usr/bin/env python3
"""
Comprehensive tests for portfolio_tracker.py

Coverage:
  - Return calculation (pct change entry → future price)
  - Win/loss classification (>0% = win)
  - 7d/14d/30d bucketing logic (days_since >= period gate)
  - LSE GBp/GBP 100x correction
  - Max drawdown calculation
  - Score correlation
  - win_stats() helper (win rate, avg return, median, best, worst)
  - _alpha_stats() helper
  - generate_summary() aggregation
  - generate_calibration() score buckets
  - Edge cases: zero entry price guard, missing prices, negative returns,
    same-day (0 days since signal), all losses, all wins, NaN returns
"""

import os
import sys
import json
import types
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch, PropertyMock
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd
import numpy as np
import pytest


# ─────────────────────────────────────────────────────────────────────────────
# Helpers shared across tests
# ─────────────────────────────────────────────────────────────────────────────

def _make_rec(
    ticker='AAPL',
    strategy='VALUE',
    signal_date=None,
    signal_price=100.0,
    value_score=65.0,
    sector='Technology',
    market_regime='BULL',
    return_7d=None, return_14d=None, return_30d=None,
    price_7d=None, price_14d=None, price_30d=None,
    win_7d=None, win_14d=None, win_30d=None,
    max_drawdown_30d=None,
    status='ACTIVE',
    benchmark_return_7d=None, benchmark_return_14d=None, benchmark_return_30d=None,
    alpha_7d=None, alpha_14d=None, alpha_30d=None,
    fcf_yield_pct=None,
    **kwargs,
) -> dict:
    if signal_date is None:
        # Must be >= portfolio_tracker.CLEAN_FROM (2026-04-08): generate_summary
        # only counts the clean post-recalibration period.
        signal_date = pd.Timestamp('2026-04-15')
    return {
        'ticker': ticker,
        'company_name': ticker,
        'strategy': strategy,
        'signal_date': signal_date,
        'signal_price': signal_price,
        'value_score': value_score,
        'momentum_score': None,
        'fcf_yield_pct': fcf_yield_pct,
        'risk_reward_ratio': 2.0,
        'analyst_upside_pct': 15.0,
        'sector': sector,
        'market_regime': market_regime,
        'return_7d': return_7d,
        'return_14d': return_14d,
        'return_30d': return_30d,
        'price_7d': price_7d,
        'price_14d': price_14d,
        'price_30d': price_30d,
        'win_7d': win_7d,
        'win_14d': win_14d,
        'win_30d': win_30d,
        'max_drawdown_30d': max_drawdown_30d,
        'status': status,
        'benchmark_return_7d': benchmark_return_7d,
        'benchmark_return_14d': benchmark_return_14d,
        'benchmark_return_30d': benchmark_return_30d,
        'alpha_7d': alpha_7d,
        'alpha_14d': alpha_14d,
        'alpha_30d': alpha_30d,
        **kwargs,
    }


def _make_df(*recs) -> pd.DataFrame:
    rows = [_make_rec(**r) if isinstance(r, dict) else r for r in recs]
    return pd.DataFrame(rows)


# ─────────────────────────────────────────────────────────────────────────────
# Import the module under test (mock TRACKER_DIR so nothing is written to disk)
# ─────────────────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def patch_tracker_dir(tmp_path, monkeypatch):
    """Redirect TRACKER_DIR to a temp location so tests don't touch docs/."""
    import portfolio_tracker as pt
    monkeypatch.setattr(pt, 'TRACKER_DIR', tmp_path)
    monkeypatch.setattr(pt, 'RECOMMENDATIONS_FILE', tmp_path / 'recommendations.csv')
    monkeypatch.setattr(pt, 'PERFORMANCE_FILE', tmp_path / 'performance.csv')
    monkeypatch.setattr(pt, 'SUMMARY_FILE', tmp_path / 'summary.json')
    monkeypatch.setattr(pt, 'CALIBRATION_FILE', tmp_path / 'calibration.json')
    yield tmp_path


def _make_tracker(recs_df=None) -> 'PortfolioTracker':
    """Return a PortfolioTracker with pre-loaded recommendations, skipping file I/O."""
    import portfolio_tracker as pt
    tracker = object.__new__(pt.PortfolioTracker)
    # Bypass __init__ (which tries to create dirs and read CSV)
    if recs_df is None:
        tracker.recommendations = pt.PortfolioTracker._load_recommendations(tracker)
        # But we want empty — just use the empty frame the real init would give
        tracker.recommendations = pd.DataFrame(columns=[
            'ticker', 'company_name', 'strategy', 'signal_date', 'signal_price',
            'value_score', 'momentum_score', 'fcf_yield_pct', 'risk_reward_ratio',
            'analyst_upside_pct', 'sector', 'market_regime',
            'return_7d', 'return_14d', 'return_30d',
            'price_7d', 'price_14d', 'price_30d',
            'win_7d', 'win_14d', 'win_30d',
            'max_drawdown_30d', 'status',
            'benchmark_return_7d', 'benchmark_return_14d', 'benchmark_return_30d',
            'alpha_7d', 'alpha_14d', 'alpha_30d',
        ])
    else:
        tracker.recommendations = recs_df.copy()
    return tracker


# ─────────────────────────────────────────────────────────────────────────────
# 1. RETURN CALCULATION — pct change formula
# ─────────────────────────────────────────────────────────────────────────────

class TestReturnCalculation:
    """Verify the core pct-return formula: (check_price - entry) / entry * 100"""

    def _pct(self, entry, future):
        return ((future - entry) / entry) * 100

    def test_positive_return(self):
        assert round(self._pct(100.0, 110.0), 2) == 10.0

    def test_negative_return(self):
        assert round(self._pct(100.0, 80.0), 2) == -20.0

    def test_flat_return(self):
        assert round(self._pct(50.0, 50.0), 2) == 0.0

    def test_small_fractional(self):
        result = round(self._pct(250.75, 253.26), 2)
        assert abs(result - 1.0) < 0.1  # roughly +1%

    def test_large_gain(self):
        assert round(self._pct(10.0, 30.0), 2) == 200.0

    def test_near_total_loss(self):
        result = self._pct(100.0, 1.0)
        assert result == pytest.approx(-99.0)


# ─────────────────────────────────────────────────────────────────────────────
# 2. WIN/LOSS CLASSIFICATION  — win_Xd = (return > 0)
# ─────────────────────────────────────────────────────────────────────────────

class TestWinLossClassification:
    """win_Xd is set to (pct_return > 0) in update_performance."""

    def test_positive_return_is_win(self):
        pct = 5.0
        assert (pct > 0) is True

    def test_zero_return_is_not_win(self):
        pct = 0.0
        assert (pct > 0) is False

    def test_negative_return_is_loss(self):
        pct = -3.5
        assert (pct > 0) is False

    def test_tiny_positive_is_win(self):
        pct = 0.01
        assert (pct > 0) is True

    def test_tiny_negative_is_loss(self):
        pct = -0.001
        assert (pct > 0) is False


# ─────────────────────────────────────────────────────────────────────────────
# 3. 7d/14d/30d BUCKETING — days_since >= period gate
# ─────────────────────────────────────────────────────────────────────────────

class TestPeriodBucketingGate:
    """
    update_performance only writes return_Xd when:
      days_since >= period AND pd.isna(current value)
    """

    def _days_since(self, signal_date_str, today_str):
        today = pd.Timestamp(today_str)
        sig = pd.Timestamp(signal_date_str)
        return (today - sig).days

    def test_exactly_7d_qualifies_for_7d(self):
        assert self._days_since('2026-01-01', '2026-01-08') >= 7

    def test_6d_does_not_qualify_for_7d(self):
        assert self._days_since('2026-01-01', '2026-01-07') < 7

    def test_14d_qualifies(self):
        assert self._days_since('2026-01-01', '2026-01-15') >= 14

    def test_13d_does_not_qualify_for_14d(self):
        assert self._days_since('2026-01-01', '2026-01-14') < 14

    def test_30d_qualifies(self):
        assert self._days_since('2026-01-01', '2026-01-31') >= 30

    def test_29d_does_not_qualify_for_30d(self):
        assert self._days_since('2026-01-01', '2026-01-30') < 30

    def test_same_day_does_not_qualify_for_any_period(self):
        ds = self._days_since('2026-01-01', '2026-01-01')
        assert ds < 7

    def test_already_filled_field_is_skipped(self):
        """If return_7d is not NaN, pd.isna returns False → skipped."""
        val = 5.0
        assert pd.isna(val) is False

    def test_none_field_triggers_update(self):
        """None → pd.isna = True → update runs."""
        assert pd.isna(None) is True

    def test_completed_status_after_30d(self):
        """Signal with 30d+ return filled should become COMPLETED."""
        days = self._days_since('2026-01-01', '2026-02-01')
        assert days >= 30


# ─────────────────────────────────────────────────────────────────────────────
# 4. LSE GBp/GBP UNIT CORRECTION
# ─────────────────────────────────────────────────────────────────────────────

class TestLSECurrencyCorrection:
    """
    If check_price / signal_price < 0.02 → multiply check by 100 (GBp→GBP).
    If ratio > 50 → divide check by 100 (GBP→GBp).
    """

    def _apply_correction(self, signal_price, check_price):
        if signal_price > 0 and check_price > 0:
            ratio = check_price / signal_price
            if ratio < 0.02:
                check_price = check_price * 100
            elif ratio > 50:
                check_price = check_price / 100
        return check_price

    def test_gbp_to_gbx_correction(self):
        """signal in GBp (e.g. 1000p), fetch gives GBP (10.0)."""
        corrected = self._apply_correction(1000.0, 10.0)
        assert corrected == 1000.0

    def test_gbx_to_gbp_correction(self):
        """signal in GBP (e.g. 10.0), fetch gives GBp (1050)."""
        corrected = self._apply_correction(10.0, 1050.0)
        assert corrected == pytest.approx(10.5)

    def test_no_correction_needed_normal_stock(self):
        """Normal US stock — ratio is near 1, no correction."""
        corrected = self._apply_correction(150.0, 157.5)
        assert corrected == 157.5

    def test_ratio_exactly_at_boundary_002(self):
        """ratio == 0.02 should NOT trigger correction (condition is strict <)."""
        corrected = self._apply_correction(100.0, 2.0)
        assert corrected == 2.0  # ratio = 0.02, no correction

    def test_ratio_just_below_002_triggers_correction(self):
        corrected = self._apply_correction(100.0, 1.9)
        assert corrected == 190.0

    def test_ratio_exactly_50_no_correction(self):
        """ratio == 50 should NOT trigger correction (condition is strict >)."""
        corrected = self._apply_correction(10.0, 500.0)
        assert corrected == 500.0


# ─────────────────────────────────────────────────────────────────────────────
# 5. MAX DRAWDOWN CALCULATION
# ─────────────────────────────────────────────────────────────────────────────

class TestMaxDrawdown:
    """
    max_drawdown_30d = (min_low - signal_price) / signal_price * 100
    Triggered when days_since >= 7 and current value is NaN.
    """

    def _drawdown(self, signal_price, low_prices):
        min_price = min(low_prices)
        return ((min_price - signal_price) / signal_price) * 100

    def test_drawdown_negative_when_price_drops(self):
        dd = self._drawdown(100.0, [98.0, 95.0, 92.0, 99.0])
        assert round(dd, 2) == -8.0

    def test_no_drawdown_when_price_only_rises(self):
        dd = self._drawdown(100.0, [101.0, 103.0, 105.0])
        assert dd > 0

    def test_drawdown_at_entry_price(self):
        dd = self._drawdown(100.0, [100.0, 100.0])
        assert dd == 0.0

    def test_severe_drawdown(self):
        dd = self._drawdown(200.0, [100.0])
        assert round(dd, 2) == -50.0

    def test_triggered_after_7_days_not_before(self):
        """days_since >= 7 triggers drawdown calc."""
        assert 7 >= 7       # trigger
        assert 6 < 7        # no trigger


# ─────────────────────────────────────────────────────────────────────────────
# 6. win_stats() HELPER (extracted from generate_summary)
# ─────────────────────────────────────────────────────────────────────────────

class TestWinStats:
    """Tests for the inner win_stats() closure in generate_summary."""

    def _win_stats(self, col_return, col_win, df):
        """Replicate win_stats as defined in generate_summary."""
        valid = df[df[col_return].notna()]
        if valid.empty:
            return {'count': 0, 'win_rate': None, 'avg_return': None,
                    'median_return': None, 'best': None, 'worst': None}
        wins = valid[valid[col_win] == True]
        return {
            'count': len(valid),
            'win_rate': round(len(wins) / len(valid) * 100, 1),
            'avg_return': round(valid[col_return].mean(), 2),
            'median_return': round(valid[col_return].median(), 2),
            'best': round(valid[col_return].max(), 2),
            'worst': round(valid[col_return].min(), 2),
        }

    def _make_win_df(self, returns_wins):
        """Build a minimal DataFrame from [(return, win)] pairs."""
        rows = [{'return_14d': r, 'win_14d': w} for r, w in returns_wins]
        return pd.DataFrame(rows)

    def test_100pct_win_rate(self):
        df = self._make_win_df([(5.0, True), (3.0, True), (1.0, True)])
        s = self._win_stats('return_14d', 'win_14d', df)
        assert s['win_rate'] == 100.0
        assert s['count'] == 3

    def test_0pct_win_rate(self):
        df = self._make_win_df([(-2.0, False), (-5.0, False)])
        s = self._win_stats('return_14d', 'win_14d', df)
        assert s['win_rate'] == 0.0

    def test_50pct_win_rate(self):
        df = self._make_win_df([(5.0, True), (-5.0, False)])
        s = self._win_stats('return_14d', 'win_14d', df)
        assert s['win_rate'] == 50.0

    def test_avg_return_correct(self):
        df = self._make_win_df([(10.0, True), (-4.0, False)])
        s = self._win_stats('return_14d', 'win_14d', df)
        assert s['avg_return'] == 3.0

    def test_median_return(self):
        df = self._make_win_df([(1.0, True), (3.0, True), (100.0, True)])
        s = self._win_stats('return_14d', 'win_14d', df)
        assert s['median_return'] == 3.0

    def test_best_and_worst(self):
        df = self._make_win_df([(10.0, True), (-20.0, False), (5.0, True)])
        s = self._win_stats('return_14d', 'win_14d', df)
        assert s['best'] == 10.0
        assert s['worst'] == -20.0

    def test_empty_returns_nan_values(self):
        """All NaN returns → count=0, all None."""
        df = pd.DataFrame({'return_14d': [np.nan, np.nan], 'win_14d': [None, None]})
        s = self._win_stats('return_14d', 'win_14d', df)
        assert s['count'] == 0
        assert s['win_rate'] is None

    def test_mixed_nan_and_valid(self):
        """NaN rows are excluded; only valid rows counted."""
        df = pd.DataFrame({
            'return_14d': [5.0, np.nan, -3.0],
            'win_14d': [True, None, False],
        })
        s = self._win_stats('return_14d', 'win_14d', df)
        assert s['count'] == 2
        assert s['win_rate'] == 50.0

    def test_single_record_win(self):
        df = self._make_win_df([(8.5, True)])
        s = self._win_stats('return_14d', 'win_14d', df)
        assert s['count'] == 1
        assert s['win_rate'] == 100.0
        assert s['best'] == 8.5
        assert s['worst'] == 8.5


# ─────────────────────────────────────────────────────────────────────────────
# 7. _alpha_stats() FUNCTION
# ─────────────────────────────────────────────────────────────────────────────

class TestAlphaStats:
    """Tests for the module-level _alpha_stats() function."""

    def setup_method(self):
        import portfolio_tracker as pt
        self.fn = pt._alpha_stats

    def _make_alpha_df(self, alphas, returns, bench_returns=None):
        rows = []
        for i, (a, r) in enumerate(zip(alphas, returns)):
            row = {'alpha_14d': a, 'return_14d': r}
            if bench_returns:
                row['benchmark_return_14d'] = bench_returns[i]
            rows.append(row)
        return pd.DataFrame(rows)

    def test_minimum_3_records_required(self):
        df = self._make_alpha_df([1.0, 2.0], [5.0, 10.0])
        result = self.fn(df, 'alpha_14d', 'return_14d')
        assert result['count'] == 0

    def test_exactly_3_records(self):
        df = self._make_alpha_df([1.0, 2.0, 3.0], [5.0, 10.0, 8.0])
        result = self.fn(df, 'alpha_14d', 'return_14d')
        assert result['count'] == 3

    def test_avg_alpha_calculation(self):
        df = self._make_alpha_df([2.0, 4.0, 6.0], [5.0, 8.0, 10.0])
        result = self.fn(df, 'alpha_14d', 'return_14d')
        assert result['avg_alpha'] == 4.0

    def test_positive_alpha_rate(self):
        df = self._make_alpha_df([1.0, -1.0, 2.0, -2.0], [5.0, -3.0, 8.0, -7.0])
        result = self.fn(df, 'alpha_14d', 'return_14d')
        assert result['positive_alpha_rate'] == 50.0

    def test_all_positive_alpha(self):
        df = self._make_alpha_df([1.0, 2.0, 3.0], [5.0, 6.0, 7.0])
        result = self.fn(df, 'alpha_14d', 'return_14d')
        assert result['positive_alpha_rate'] == 100.0

    def test_extreme_returns_excluded(self):
        """Returns > 500 or < -95 are filtered out."""
        df = self._make_alpha_df(
            [1.0, 2.0, 3.0, 99.0],
            [5.0, 8.0, 10.0, 600.0]  # last row return=600 → excluded
        )
        result = self.fn(df, 'alpha_14d', 'return_14d')
        assert result['count'] == 3

    def test_nan_alpha_excluded(self):
        """NaN alpha row dropped → 2 valid rows < 3 minimum → count=0."""
        df = self._make_alpha_df([1.0, np.nan, 3.0], [5.0, 8.0, 10.0])
        result = self.fn(df, 'alpha_14d', 'return_14d')
        assert result['count'] == 0

    def test_missing_columns_returns_empty(self):
        df = pd.DataFrame({'other_col': [1, 2, 3]})
        result = self.fn(df, 'alpha_14d', 'return_14d')
        assert result['count'] == 0
        assert result['avg_alpha'] is None

    def test_best_and_worst_alpha(self):
        df = self._make_alpha_df([5.0, -3.0, 2.0], [10.0, -5.0, 7.0])
        result = self.fn(df, 'alpha_14d', 'return_14d')
        assert result['best_alpha'] == 5.0
        assert result['worst_alpha'] == -3.0

    def test_avg_signal_return(self):
        df = self._make_alpha_df([1.0, 1.0, 1.0], [3.0, 6.0, 9.0])
        result = self.fn(df, 'alpha_14d', 'return_14d')
        assert result['avg_signal_return'] == 6.0

    def test_benchmark_return_calculated(self):
        df = self._make_alpha_df([1.0, 2.0, 3.0], [5.0, 6.0, 7.0], [4.0, 4.0, 4.0])
        result = self.fn(df, 'alpha_14d', 'return_14d')
        assert result['avg_benchmark_return'] == 4.0


# ─────────────────────────────────────────────────────────────────────────────
# 8. SCORE CORRELATION (generate_summary logic)
# ─────────────────────────────────────────────────────────────────────────────

class TestScoreCorrelation:
    """score_corr = value_score.corr(return_14d) for VALUE strategy, n >= 5."""

    def _score_corr(self, value_scores, returns_14d):
        df = pd.DataFrame({'value_score': value_scores, 'return_14d': returns_14d})
        valid = df[df['return_14d'].notna() & df['value_score'].notna()]
        if len(valid) < 5:
            return None
        return round(valid['value_score'].corr(valid['return_14d']), 3)

    def test_positive_correlation(self):
        """Higher scores → higher returns → positive correlation."""
        scores = [55, 60, 65, 70, 75]
        returns = [1.0, 2.0, 3.0, 4.0, 5.0]
        corr = self._score_corr(scores, returns)
        assert corr is not None
        assert corr > 0.9

    def test_negative_correlation(self):
        """Higher scores → lower returns → negative correlation."""
        scores = [55, 60, 65, 70, 75]
        returns = [5.0, 4.0, 3.0, 2.0, 1.0]
        corr = self._score_corr(scores, returns)
        assert corr is not None
        assert corr < -0.9

    def test_no_correlation_returns_none_when_less_than_5(self):
        corr = self._score_corr([60, 70, 80, 90], [1, 2, 3, 4])
        assert corr is None

    def test_exactly_5_required(self):
        corr = self._score_corr([55, 60, 65, 70, 75], [1, 2, 3, 4, 5])
        assert corr is not None

    def test_nan_values_excluded(self):
        """NaN return rows excluded → fewer than 5 valid → None."""
        scores = [55, 60, 65, 70, 75, 80]
        returns = [1.0, 2.0, np.nan, np.nan, np.nan, np.nan]
        corr = self._score_corr(scores, returns)
        assert corr is None  # only 2 valid, need 5

    def test_weak_correlation_near_zero(self):
        """Uncorrelated data."""
        scores = [55, 60, 65, 70, 75]
        returns = [3.0, 1.0, 5.0, 2.0, 4.0]  # no pattern
        corr = self._score_corr(scores, returns)
        assert corr is not None
        assert abs(corr) < 0.8  # not strongly correlated


# ─────────────────────────────────────────────────────────────────────────────
# 9. generate_summary() — INTEGRATION TESTS
# ─────────────────────────────────────────────────────────────────────────────

class TestGenerateSummary:
    """Tests for generate_summary() using pre-built DataFrames."""

    def _tracker_with(self, recs):
        t = _make_tracker(_make_df(*recs))
        return t

    def test_empty_recommendations_returns_zero_signals(self, tmp_path):
        tracker = _make_tracker()
        summary = tracker.generate_summary()
        assert summary['total_signals'] == 0
        assert 'message' in summary

    def test_total_signals_count_value_only(self, tmp_path):
        recs = [
            _make_rec(ticker='A', strategy='VALUE'),
            _make_rec(ticker='B', strategy='VALUE'),
            _make_rec(ticker='C', strategy='MOMENTUM'),  # excluded from VALUE core
        ]
        tracker = _make_tracker(_make_df(*recs))
        summary = tracker.generate_summary()
        # total_signals counts VALUE core strategies only
        assert summary['total_signals'] == 2

    def test_win_rate_all_wins(self, tmp_path):
        recs = [
            _make_rec(ticker='A', strategy='VALUE', return_90d=5.0, win_90d=True, status='COMPLETED'),
            _make_rec(ticker='B', strategy='VALUE', return_90d=3.0, win_90d=True, status='COMPLETED'),
            _make_rec(ticker='C', strategy='VALUE', return_90d=8.0, win_90d=True, status='COMPLETED'),
        ]
        tracker = _make_tracker(_make_df(*recs))
        summary = tracker.generate_summary()
        assert summary['overall']['90d']['win_rate'] == 100.0

    def test_win_rate_all_losses(self, tmp_path):
        recs = [
            _make_rec(ticker='A', strategy='VALUE', return_90d=-5.0, win_90d=False, status='COMPLETED'),
            _make_rec(ticker='B', strategy='VALUE', return_90d=-3.0, win_90d=False, status='COMPLETED'),
        ]
        tracker = _make_tracker(_make_df(*recs))
        summary = tracker.generate_summary()
        assert summary['overall']['90d']['win_rate'] == 0.0

    def test_win_rate_mixed(self, tmp_path):
        recs = [
            _make_rec(ticker='A', strategy='VALUE', return_90d=5.0, win_90d=True, status='COMPLETED'),
            _make_rec(ticker='B', strategy='VALUE', return_90d=-3.0, win_90d=False, status='COMPLETED'),
        ]
        tracker = _make_tracker(_make_df(*recs))
        summary = tracker.generate_summary()
        assert summary['overall']['90d']['win_rate'] == 50.0

    def test_el_resumen_no_publica_plazos_cortos(self, tmp_path):
        # Esta app no va del corto plazo: a 7/14/30 días el sistema no tiene
        # ventaja medible y publicar esos números invitaba a leer "el sistema
        # falla" cuando lo que dicen es "todavía no ha pasado nada".
        # La excepción viva —rebotes técnicos— está en bounce_strategies.
        recs = [
            _make_rec(ticker='A', strategy='VALUE', status='COMPLETED',
                      return_7d=1.0, win_7d=True, return_14d=2.0, win_14d=True,
                      return_30d=3.0, win_30d=True, return_90d=9.0, win_90d=True),
        ]
        tracker = _make_tracker(_make_df(*recs))
        summary = tracker.generate_summary()
        for corto in ('7d', '14d', '30d'):
            assert corto not in summary['overall'], f'{corto} no debería publicarse'
            assert corto not in summary.get('value_strategy', {}), f'{corto} no debería publicarse'
        assert '90d' in summary['overall']

    def test_active_vs_completed_counts(self, tmp_path):
        recs = [
            _make_rec(ticker='A', strategy='VALUE', status='ACTIVE'),
            _make_rec(ticker='B', strategy='VALUE', status='COMPLETED', return_14d=5.0, win_14d=True),
            _make_rec(ticker='C', strategy='VALUE', status='COMPLETED', return_14d=-2.0, win_14d=False),
        ]
        tracker = _make_tracker(_make_df(*recs))
        summary = tracker.generate_summary()
        assert summary['active_signals'] == 1
        assert summary['completed_signals'] == 2

    def test_score_correlation_in_summary(self, tmp_path):
        # score_correlation is computed over the golden-zone slice (value_score>=60)
        # using return_30d.
        recs = [
            _make_rec(ticker='A', strategy='VALUE', value_score=60, return_30d=1.0, win_14d=True),
            _make_rec(ticker='B', strategy='VALUE', value_score=64, return_30d=2.0, win_14d=True),
            _make_rec(ticker='C', strategy='VALUE', value_score=68, return_30d=3.0, win_14d=True),
            _make_rec(ticker='D', strategy='VALUE', value_score=72, return_30d=4.0, win_14d=True),
            _make_rec(ticker='E', strategy='VALUE', value_score=76, return_30d=5.0, win_14d=True),
        ]
        tracker = _make_tracker(_make_df(*recs))
        summary = tracker.generate_summary()
        corr = summary.get('score_correlation')
        assert corr is not None
        assert corr > 0.9

    def test_score_correlation_none_when_fewer_than_5(self, tmp_path):
        recs = [
            _make_rec(ticker='A', strategy='VALUE', value_score=55, return_14d=1.0, win_14d=True),
            _make_rec(ticker='B', strategy='VALUE', value_score=60, return_14d=2.0, win_14d=True),
        ]
        tracker = _make_tracker(_make_df(*recs))
        summary = tracker.generate_summary()
        assert summary.get('score_correlation') is None

    def test_avg_return_all_periods(self, tmp_path):
        recs = [
            _make_rec(ticker='A', strategy='VALUE',
                      return_90d=8.0, win_90d=True,
                      return_180d=14.0, win_180d=True,
                      status='COMPLETED'),
            _make_rec(ticker='B', strategy='VALUE',
                      return_90d=12.0, win_90d=True,
                      return_180d=20.0, win_180d=True,
                      status='COMPLETED'),
        ]
        tracker = _make_tracker(_make_df(*recs))
        summary = tracker.generate_summary()
        assert summary['overall']['90d']['avg_return'] == 10.0
        assert summary['overall']['180d']['avg_return'] == 17.0

    def test_top_performers_best_per_ticker(self, tmp_path):
        """Two signals for same ticker → top picks the best one."""
        recs = [
            _make_rec(ticker='AAPL', strategy='VALUE', return_14d=5.0, win_14d=True,
                      signal_date=pd.Timestamp('2026-04-15')),
            _make_rec(ticker='AAPL', strategy='VALUE', return_14d=15.0, win_14d=True,
                      signal_date=pd.Timestamp('2026-05-01')),
            _make_rec(ticker='MSFT', strategy='VALUE', return_14d=3.0, win_14d=True,
                      signal_date=pd.Timestamp('2026-04-15')),
        ]
        tracker = _make_tracker(_make_df(*recs))
        summary = tracker.generate_summary()
        top = summary.get('top_performers', [])
        aapl_entry = next((x for x in top if x['ticker'] == 'AAPL'), None)
        assert aapl_entry is not None
        # `return_pct` en vez de `return_14d`: desde el 9-sep-2026 el ranking
        # se ordena por el horizonte más largo con muestra (90d con datos
        # reales) y publica cuál es en `performers_horizon`. Con este fixture,
        # que solo tiene 14d, cae ahí — pero etiquetado, no dado por supuesto.
        assert aapl_entry['return_pct'] == 15.0
        assert summary['performers_horizon'] == '14d'

    def test_eu_value_excluded_from_value_strategy_stats(self, tmp_path):
        recs = [
            _make_rec(ticker='SAP', strategy='EU_VALUE', return_14d=6.0, win_14d=True),
        ]
        tracker = _make_tracker(_make_df(*recs))
        summary = tracker.generate_summary()
        # value_strategy (only 'VALUE') count should be 0
        assert summary['value_strategy']['count'] == 0

    def test_momentum_excluded_from_overall_stats(self, tmp_path):
        """MOMENTUM signals do NOT count in overall (VALUE core only)."""
        recs = [
            _make_rec(ticker='X', strategy='MOMENTUM', return_14d=10.0, win_14d=True),
        ]
        tracker = _make_tracker(_make_df(*recs))
        summary = tracker.generate_summary()
        assert summary['total_signals'] == 0

    def test_avg_max_drawdown_computed(self, tmp_path):
        recs = [
            _make_rec(ticker='A', strategy='VALUE', max_drawdown_30d=-5.0),
            _make_rec(ticker='B', strategy='VALUE', max_drawdown_30d=-10.0),
        ]
        tracker = _make_tracker(_make_df(*recs))
        summary = tracker.generate_summary()
        assert summary['avg_max_drawdown'] == pytest.approx(-7.5)

    def test_avg_max_drawdown_none_when_all_nan(self, tmp_path):
        recs = [_make_rec(ticker='A', strategy='VALUE')]
        tracker = _make_tracker(_make_df(*recs))
        summary = tracker.generate_summary()
        assert summary['avg_max_drawdown'] is None

    def test_generated_at_is_string(self, tmp_path):
        tracker = _make_tracker()
        summary = tracker.generate_summary()
        assert isinstance(summary['generated_at'], str)


# ─────────────────────────────────────────────────────────────────────────────
# 10. generate_calibration() — SCORE BUCKETS
# ─────────────────────────────────────────────────────────────────────────────

class TestGenerateCalibration:
    """Tests for generate_calibration() — requires >= 10 completed signals."""

    def _tracker_with_completed(self, n=10, base_score=60, base_return=3.0):
        recs = []
        for i in range(n):
            recs.append(_make_rec(
                ticker=f'T{i:02d}',
                strategy='VALUE',
                value_score=base_score + (i % 20),
                return_14d=base_return + (i % 5),
                win_14d=(base_return + (i % 5)) > 0,
                status='COMPLETED',
                sector='Technology',
                market_regime='BULL',
                fcf_yield_pct=5.0,
            ))
        return _make_tracker(_make_df(*recs))

    def test_no_calibration_below_10_signals(self, tmp_path):
        tracker = self._tracker_with_completed(n=9)
        import portfolio_tracker as pt
        cal_file = tmp_path / 'calibration.json'
        tracker.generate_calibration()
        assert not cal_file.exists()

    def test_calibration_file_created_with_10_signals(self, tmp_path):
        tracker = self._tracker_with_completed(n=10)
        import portfolio_tracker as pt
        # need to point the tracker's CALIBRATION_FILE reference
        tracker.generate_calibration()
        import portfolio_tracker as pt
        cal_file = pt.CALIBRATION_FILE
        assert cal_file.exists()

    def test_score_buckets_present(self, tmp_path):
        tracker = self._tracker_with_completed(n=12)
        tracker.generate_calibration()
        import portfolio_tracker as pt
        with open(pt.CALIBRATION_FILE) as f:
            cal = json.load(f)
        assert 'score_buckets' in cal
        assert isinstance(cal['score_buckets'], list)

    def test_bucket_stats_structure(self, tmp_path):
        tracker = self._tracker_with_completed(n=12)
        tracker.generate_calibration()
        import portfolio_tracker as pt
        with open(pt.CALIBRATION_FILE) as f:
            cal = json.load(f)
        for bucket in cal['score_buckets']:
            assert 'count' in bucket
            assert 'win_rate' in bucket
            assert 'avg_return' in bucket

    def test_total_completed_in_calibration(self, tmp_path):
        tracker = self._tracker_with_completed(n=10)
        tracker.generate_calibration()
        import portfolio_tracker as pt
        with open(pt.CALIBRATION_FILE) as f:
            cal = json.load(f)
        assert cal['total_completed'] == 10

    def test_extreme_returns_excluded_from_calibration(self, tmp_path):
        """Returns > 500 or < -95 excluded before bucketing."""
        recs = []
        for i in range(10):
            recs.append(_make_rec(
                ticker=f'T{i}',
                strategy='VALUE',
                value_score=60,
                return_14d=600.0,  # all extreme → all excluded
                win_14d=True,
                status='COMPLETED',
                sector='Technology',
                market_regime='BULL',
            ))
        tracker = _make_tracker(_make_df(*recs))
        # With all returns extreme, completed=0 → no calibration written
        tracker.generate_calibration()
        import portfolio_tracker as pt
        assert not pt.CALIBRATION_FILE.exists()


# ─────────────────────────────────────────────────────────────────────────────
# 11. EDGE CASES
# ─────────────────────────────────────────────────────────────────────────────

class TestEdgeCases:
    """Edge cases: zero entry price, same-day, extreme returns."""

    def test_zero_entry_price_guarded(self):
        """record_signals skips rows where price <= 0."""
        price = 0.0
        assert not (price and not pd.isna(price) and float(price) > 0)

    def test_negative_entry_price_guarded(self):
        price = -5.0
        assert not (price and not pd.isna(price) and float(price) > 0)

    def test_nan_entry_price_guarded(self):
        price = float('nan')
        assert not (price and not pd.isna(price) and float(price) > 0)

    def test_extreme_positive_return_in_summary(self, tmp_path):
        """Returns >= 500 excluded from top/worst performers table."""
        recs = [
            _make_rec(ticker='A', strategy='VALUE', return_14d=600.0, win_14d=True),
            _make_rec(ticker='B', strategy='VALUE', return_14d=5.0, win_14d=True),
        ]
        tracker = _make_tracker(_make_df(*recs))
        summary = tracker.generate_summary()
        top = summary.get('top_performers', [])
        tickers = [x['ticker'] for x in top]
        # A (return 600) should be excluded (>500 filter)
        assert 'A' not in tickers
        assert 'B' in tickers

    def test_extreme_negative_return_in_summary(self, tmp_path):
        """Returns <= -95 excluded from top/worst performers table."""
        recs = [
            _make_rec(ticker='A', strategy='VALUE', return_14d=-96.0, win_14d=False),
            _make_rec(ticker='B', strategy='VALUE', return_14d=-20.0, win_14d=False),
        ]
        tracker = _make_tracker(_make_df(*recs))
        summary = tracker.generate_summary()
        worst = summary.get('worst_performers', [])
        tickers = [x['ticker'] for x in worst]
        assert 'A' not in tickers
        assert 'B' in tickers

    def test_las_peores_solo_pierden_y_las_mejores_solo_ganan(self, tmp_path):
        """Con pocas negativas, «las cinco más bajas» metía a AUTO.L con +4,43 % entre las
        peores (3-dic-2026). Cada lista solo lleva las de su signo."""
        recs = [_make_rec(ticker=t, strategy='VALUE', return_14d=r, win_14d=r > 0)
                for t, r in (('A', 30.0), ('B', 4.43), ('C', -20.0), ('D', -1.7))]
        summary = _make_tracker(_make_df(*recs)).generate_summary()
        assert [x['ticker'] for x in summary['worst_performers']] == ['C', 'D']
        assert [x['ticker'] for x in summary['top_performers']] == ['A', 'B']

    def test_summary_handles_single_record(self, tmp_path):
        recs = [_make_rec(ticker='A', strategy='VALUE', return_90d=5.0, win_90d=True)]
        tracker = _make_tracker(_make_df(*recs))
        summary = tracker.generate_summary()
        assert summary['total_signals'] == 1
        assert summary['overall']['90d']['win_rate'] == 100.0

    def test_return_7d_none_at_init(self):
        """Newly recorded signal has all returns as None."""
        rec = _make_rec()
        assert rec['return_7d'] is None
        assert rec['return_14d'] is None
        assert rec['return_30d'] is None

    def test_win_fields_none_at_init(self):
        rec = _make_rec()
        assert rec['win_7d'] is None
        assert rec['win_14d'] is None
        assert rec['win_30d'] is None


# ─────────────────────────────────────────────────────────────────────────────
# 12. SECTOR PERFORMANCE AGGREGATION
# ─────────────────────────────────────────────────────────────────────────────

class TestSectorPerformance:
    """Sector stats require >= 2 completed signals in a sector."""

    def test_sector_requires_min_2(self, tmp_path):
        recs = [
            _make_rec(ticker='A', strategy='VALUE', sector='Tech', return_14d=5.0, win_14d=True),
        ]
        tracker = _make_tracker(_make_df(*recs))
        summary = tracker.generate_summary()
        # Only 1 signal in Tech → not in sector_performance
        assert 'Tech' not in summary.get('sector_performance', {})

    # sector_performance is computed over the golden-zone slice using return_30d.
    def test_sector_appears_with_2_signals(self, tmp_path):
        recs = [
            _make_rec(ticker='A', strategy='VALUE', sector='Tech', return_30d=5.0, win_14d=True),
            _make_rec(ticker='B', strategy='VALUE', sector='Tech', return_30d=3.0, win_14d=True),
        ]
        tracker = _make_tracker(_make_df(*recs))
        summary = tracker.generate_summary()
        assert 'Tech' in summary.get('sector_performance', {})

    def test_sector_avg_return(self, tmp_path):
        recs = [
            _make_rec(ticker='A', strategy='VALUE', sector='Finance', return_30d=10.0, win_14d=True),
            _make_rec(ticker='B', strategy='VALUE', sector='Finance', return_30d=6.0, win_14d=True),
        ]
        tracker = _make_tracker(_make_df(*recs))
        summary = tracker.generate_summary()
        sp = summary['sector_performance']
        assert sp['Finance']['avg_30d'] == pytest.approx(8.0)
        assert sp['Finance']['win_rate_30d'] == 100.0

    def test_sector_mixed_win_rate(self, tmp_path):
        recs = [
            _make_rec(ticker='A', strategy='VALUE', sector='Energy', return_30d=5.0, win_14d=True),
            _make_rec(ticker='B', strategy='VALUE', sector='Energy', return_30d=-5.0, win_14d=False),
        ]
        tracker = _make_tracker(_make_df(*recs))
        summary = tracker.generate_summary()
        sp = summary['sector_performance']
        assert sp['Energy']['win_rate_30d'] == 50.0


# ─────────────────────────────────────────────────────────────────────────────
# 13. COOLDOWN LOGIC
# ─────────────────────────────────────────────────────────────────────────────

class TestCooldownLogic:
    """Cooldown: tickers signalled within last 21 days are skipped on re-entry."""

    def test_ticker_in_cooldown_skipped(self):
        today = pd.Timestamp('2026-01-15')
        cutoff = today - pd.Timedelta(days=21)
        signal_date = pd.Timestamp('2026-01-10')  # 5 days ago → within cooldown

        df = pd.DataFrame([{'ticker': 'AAPL', 'signal_date': signal_date}])
        recent = df[df['signal_date'] >= cutoff]
        cooldown = set(recent['ticker'].str.upper())
        assert 'AAPL' in cooldown

    def test_ticker_outside_cooldown_allowed(self):
        today = pd.Timestamp('2026-01-15')
        cutoff = today - pd.Timedelta(days=21)
        signal_date = pd.Timestamp('2025-12-01')  # > 21 days ago

        df = pd.DataFrame([{'ticker': 'AAPL', 'signal_date': signal_date}])
        recent = df[df['signal_date'] >= cutoff]
        cooldown = set(recent['ticker'].str.upper())
        assert 'AAPL' not in cooldown

    def test_cooldown_window_exactly_21_days(self):
        today = pd.Timestamp('2026-01-22')
        cutoff = today - pd.Timedelta(days=21)
        signal_date = pd.Timestamp('2026-01-01')  # exactly 21 days ago

        df = pd.DataFrame([{'ticker': 'GOOG', 'signal_date': signal_date}])
        recent = df[df['signal_date'] >= cutoff]
        cooldown = set(recent['ticker'].str.upper())
        # signal_date == cutoff → included in recent → in cooldown
        assert 'GOOG' in cooldown


# ─────────────────────────────────────────────────────────────────────────────
# 14. ALPHA CALCULATION (integration)
# ─────────────────────────────────────────────────────────────────────────────

class TestAlphaCalculation:
    """alpha = signal_return - benchmark_return."""

    def test_alpha_positive_when_outperform(self):
        signal_ret = 10.0
        bench_ret = 5.0
        alpha = signal_ret - bench_ret
        assert alpha == 5.0

    def test_alpha_negative_when_underperform(self):
        signal_ret = 2.0
        bench_ret = 8.0
        alpha = signal_ret - bench_ret
        assert alpha == -6.0

    def test_alpha_zero_when_matched(self):
        signal_ret = 5.0
        bench_ret = 5.0
        alpha = signal_ret - bench_ret
        assert alpha == 0.0

    def test_eu_value_uses_vgk_benchmark(self):
        """EU_VALUE signals should use VGK, not SPY."""
        strategy = 'EU_VALUE'
        bench_key = 'VGK' if strategy == 'EU_VALUE' else 'SPY'
        assert bench_key == 'VGK'

    def test_value_uses_spy_benchmark(self):
        strategy = 'VALUE'
        bench_key = 'VGK' if strategy == 'EU_VALUE' else 'SPY'
        assert bench_key == 'SPY'

    def test_momentum_uses_spy_benchmark(self):
        strategy = 'MOMENTUM'
        bench_key = 'VGK' if strategy == 'EU_VALUE' else 'SPY'
        assert bench_key == 'SPY'


# ─────────────────────────────────────────────────────────────────────────────
# 15. _save_recommendations / _save_summary (file I/O via tmp_path)
# ─────────────────────────────────────────────────────────────────────────────

class TestFileIO:
    def test_save_recommendations_creates_csv(self, tmp_path):
        recs = [_make_rec()]
        tracker = _make_tracker(_make_df(*recs))
        tracker._save_recommendations()
        import portfolio_tracker as pt
        assert pt.RECOMMENDATIONS_FILE.exists()
        loaded = pd.read_csv(pt.RECOMMENDATIONS_FILE)
        assert len(loaded) == 1
        assert loaded.iloc[0]['ticker'] == 'AAPL'

    def test_save_summary_creates_json(self, tmp_path):
        tracker = _make_tracker()
        summary = {'total_signals': 0, 'generated_at': '2026-01-01'}
        tracker._save_summary(summary)
        import portfolio_tracker as pt
        assert pt.SUMMARY_FILE.exists()
        with open(pt.SUMMARY_FILE) as f:
            loaded = json.load(f)
        assert loaded['total_signals'] == 0

    def test_load_recommendations_from_empty_file(self, tmp_path):
        """If recommendations CSV doesn't exist → empty DataFrame with correct columns."""
        import portfolio_tracker as pt
        tracker = _make_tracker()
        assert tracker.recommendations.empty
        assert 'ticker' in tracker.recommendations.columns
        assert 'return_7d' in tracker.recommendations.columns
        assert 'win_30d' in tracker.recommendations.columns

    def test_save_and_reload_recommendations(self, tmp_path):
        """Round-trip: save → reload preserves data."""
        recs = [
            _make_rec(ticker='MSFT', return_14d=7.5, win_14d=True, status='COMPLETED'),
        ]
        tracker = _make_tracker(_make_df(*recs))
        tracker._save_recommendations()

        import portfolio_tracker as pt
        loaded = pd.read_csv(pt.RECOMMENDATIONS_FILE)
        assert loaded.iloc[0]['return_14d'] == 7.5
        assert loaded.iloc[0]['ticker'] == 'MSFT'


class TestRRNoEsUnFactorIndependiente:
    """`risk_reward_ratio` es `analyst_upside_pct / 8.0`, no un factor propio.

    super_score_integrator.py lo calcula así (stop estándar del 8%), de modo que
    correlaciona +1.0000 exacto con el upside sobre 1479 señales reales. Filtrar
    por R:R era, por tanto, aplicar una banda de upside encubierta:
        R:R >= 2.0  <=>  upside >= 16
        R:R <= 3.5  <=>  upside <= 28
    Esa banda [16, 28] pisaba a la declarada en value_bands.py y contradecía la
    regla de CLAUDE.md ("las bandas viven en value_bands.py, NUNCA inline").

    Efecto real medido en las 12 últimas señales US: todas entre 16,6 y 26,5 de
    upside. Nada por debajo de 16 pese a estar en zona dorada, y WMT (26,5),
    OTIS (26,3) y SPGI (25,3) registradas estando FUERA de ella — justo el tramo
    que peor alfa da en el periodo limpio.
    """

    def test_rr_es_upside_entre_ocho(self):
        """Si cambia la fórmula, el resto de este razonamiento deja de valer."""
        from pathlib import Path
        import super_score_integrator as ssi
        src = Path(ssi.__file__).read_text()
        assert "df['risk_reward_ratio'] = (_up / 8.0)" in src, \
            'la fórmula de R:R cambió — revisar si sigue siendo colineal con upside'

    def test_el_tracker_no_filtra_por_rr(self):
        """Filtrar por R:R reintroduce la banda encubierta.

        Mira solo CODIGO: el comentario que explica por que se quito menciona
        `_rr.between` a proposito, y no debe hacer saltar el test.
        """
        from pathlib import Path
        import portfolio_tracker as pt
        src = Path(pt.__file__).read_text()
        bloque = src[src.index('def record_signals'):src.index('# Record MOMENTUM')]
        codigo = '\n'.join(l for l in bloque.splitlines()
                            if not l.lstrip().startswith('#'))
        assert '_rr' not in codigo, \
            'vuelve a filtrarse por R:R: es una banda de upside inline disfrazada'


    def test_la_banda_encubierta_era_realmente_16_28(self):
        """Deja constancia numérica del razonamiento, por si alguien lo revisa."""
        STOP = 8.0
        assert 2.0 * STOP == 16.0
        assert 3.5 * STOP == 28.0


class TestAjusteSectorialSaleDeDatosLimpios:
    """El ajuste sectorial mueve hasta 12 puntos del value_score publicado.

    Salía de `golden_hist` = todo el histórico (79 señales contaminadas + 24
    limpias). Contrastado sector a sector, ese periodo NO predice al limpio:
    correlación de win-rate +0,26 (30d) / +0,41 (90d) sobre los únicos 4
    sectores con n>=15 en ambos. Y el sesgo es sistemático, no ruido: todos
    los sectores rinden peor en limpio, porque el contaminado registraba
    30-80 señales sin filtrar al día — otra población.

    Consecuencia real: Financial Services cobraba +5 por un 74,6% que en
    datos limpios es 42,9% (n=14, ni llega a muestra mínima).
    """

    def test_sector_perf_no_sale_de_golden_hist(self):
        from pathlib import Path
        import portfolio_tracker as pt
        src = Path(pt.__file__).read_text()
        from conftest import bloque_de_codigo
        # hasta el comentario del bloque siguiente: el cálculo sectorial
        # termina ahí y lo de abajo SÍ usa golden_hist a propósito
        bloque = bloque_de_codigo(src, 'sector_perf = {}', '# Score correlation')
        codigo = '\n'.join(l for l in bloque.splitlines()
                           if not l.lstrip().startswith('#'))
        assert 'golden_hist' not in codigo, \
            'el ajuste sectorial vuelve a calibrarse con el periodo contaminado'

    def test_sector_perf_usa_el_periodo_limpio(self):
        from pathlib import Path
        import portfolio_tracker as pt
        src = Path(pt.__file__).read_text()
        from conftest import bloque_de_codigo
        assert 'value_core[' in bloque_de_codigo(src, 'sector_perf = {}'), \
            'la base del ajuste sectorial debe ser value_core (periodo limpio)'

    def test_stats_basis_declara_la_base_nueva(self):
        """El JSON publicado no puede seguir diciendo que es golden_zone_hist."""
        from pathlib import Path
        import portfolio_tracker as pt
        src = Path(pt.__file__).read_text()
        assert "'sector_performance': 'clean_period_us_value'" in src
        assert "'clean_period_us_value':" in src, 'falta describir la base nueva'

    def test_golden_hist_usa_la_banda_dorada_no_la_de_hard_reject(self):
        """El histórico debe medir la MISMA población que se emite hoy.

        Usaba [UPSIDE_MIN, UPSIDE_ALTO) = [10,30) mientras
        record_signals emite [10,25). Además el tramo 25-30 destruye el
        retorno: con datos limpios a 90d, [10,25) da alpha +4,55% y [10,30)
        da -2,60%. Corregido, el golden_hist publicado pasa de alpha -2,38%
        a +4,54% a 90d con MÁS muestra (n=103 vs 99).
        """
        from pathlib import Path
        import portfolio_tracker as pt
        src = Path(pt.__file__).read_text()
        from conftest import bloque_de_codigo
        expr = bloque_de_codigo(src, 'golden_hist = _hist_us[')
        assert 'UPSIDE_GOLDEN_MAX' in expr, \
            'golden_hist debe cortar en la banda dorada, no en el hard reject'
        assert '_rr' not in expr, \
            'el filtro R:R recorta la banda a upside>=16 por la puerta de atrás'






class TestBaseEstadistica:
    """El resumen tiene que describir a las señales que el sistema emite HOY.

    `golden_zone_hist` incluye el tramo contaminado y es otra población: a 30d
    publicaba 76,9% de acierto y +5,05% cuando las señales del periodo limpio
    van al 21,0% y −4,68%. Se eligió esa base porque al montar el tracker el
    limpio no tenía señales vencidas a 30d; cuando las tuvo (100), nadie
    revisó la elección y quedó el titular inflado. `stats_basis` lo documentaba,
    pero nadie lee la letra pequeña de un 76,9%.
    """

    @staticmethod
    def _win_stats(ret, win, d):
        if ret not in d.columns:
            return {'count': 0, 'win_rate': None, 'avg_return': None}
        v = d[ret].dropna()
        if v.empty:
            return {'count': 0, 'win_rate': None, 'avg_return': None}
        return {'count': int(len(v)), 'win_rate': round(100 * (v > 0).mean(), 1),
                'avg_return': round(float(v.mean()), 2)}

    def _df(self, n, retorno, h='30d'):
        import pandas as pd
        return pd.DataFrame({f'return_{h}': [retorno] * n, f'win_{h}': [retorno > 0] * n})

    def test_con_muestra_comoda_manda_el_limpio_sin_nota(self):
        from portfolio_tracker import MUESTRA_COMODA, _mejor_base
        r = _mejor_base('30d', self._df(MUESTRA_COMODA, -4.7),
                        self._df(500, +5.0), self._win_stats)
        assert r['basis'] == 'clean_period'
        assert r['avg_return'] == -4.7, 'se coló el histórico teniendo muestra limpia'
        assert 'nota' not in r

    def test_muestra_corta_se_publica_pero_avisando(self):
        from portfolio_tracker import MIN_MUESTRA_LIMPIA, _mejor_base
        r = _mejor_base('90d', self._df(MIN_MUESTRA_LIMPIA + 1, +3.5, '90d'),
                        self._df(500, +15.9, '90d'), self._win_stats)
        assert r['basis'] == 'clean_period', 'el histórico no puede ganarle al limpio'
        assert r['avg_return'] == 3.5
        assert 'muestra corta' in r.get('nota', '')

    def test_sin_muestra_NO_se_cae_al_historico(self):
        """El histórico describe otra población por partida doble (tramo
        contaminado + política de upside que hoy es hard-reject) y siempre
        infla: a 90d daba 87,4% y +15,93% cuando lo emitible hoy va al 66,7%
        y +3,46%. Un hueco se lee como "aún no lo sé"; un 87,4%, como que el
        sistema funciona."""
        from portfolio_tracker import MIN_MUESTRA_LIMPIA, _mejor_base
        r = _mejor_base('90d', self._df(MIN_MUESTRA_LIMPIA - 1, +3.5, '90d'),
                        self._df(500, +15.9, '90d'), self._win_stats)
        assert r.get('win_rate') is None and r.get('avg_return') is None
        assert r.get('basis') != 'golden_zone_hist'
        assert 'sin muestra suficiente' in r.get('nota', '')

    def test_un_horizonte_aun_sin_columna_no_revienta(self):
        """180d/365d no existen hasta que las señales envejecen."""
        import pandas as pd
        from portfolio_tracker import _mejor_base
        r = _mejor_base('365d', pd.DataFrame({'return_30d': [1.0]}),
                        pd.DataFrame({'return_30d': [1.0]}), self._win_stats)
        assert r.get('count') == 0


class TestPoliticaVigente:
    """Las estadísticas tienen que describir lo que el sistema emite HOY.

    "Desde el periodo limpio" no basta: en abril-2026 aún se emitían señales
    con upside >=30%, que hoy son hard-reject. Eran 59 de 120 y las peores con
    diferencia (1,7% de acierto a 30d, -8,28% medio), así que hundían el
    resultado del sistema actual: a 30d se publicaba 21,0%/-4,68% cuando lo
    emitible hoy va al 48,8%/+0,51%.
    """

    def test_quita_las_que_hoy_serian_hard_reject(self):
        import pandas as pd
        from value_bands import UPSIDE_ALTO, solo_politica_vigente
        df = pd.DataFrame({'analyst_upside_pct': [12.0, 24.9, 30.0, 45.0, 29.9]})
        r = solo_politica_vigente(df)
        assert list(r.analyst_upside_pct) == [12.0, 24.9, 29.9]
        assert (r.analyst_upside_pct < UPSIDE_ALTO).all()

    def test_un_upside_desconocido_NO_se_descarta(self):
        """"Sin dato de upside" no es "upside alto": tirarlo sesgaría la
        muestra hacia las que tienen cobertura de analistas."""
        import numpy as np
        import pandas as pd
        from value_bands import solo_politica_vigente
        df = pd.DataFrame({'analyst_upside_pct': [12.0, np.nan, 40.0]})
        r = solo_politica_vigente(df)
        assert len(r) == 2 and r.analyst_upside_pct.isna().sum() == 1

    def test_el_tracker_y_el_postmortem_usan_LA_MISMA(self):
        """Duplicar el criterio fue el fallo: cada uno filtraba por su cuenta y
        publicaban 35,6% contra 61,5% de acierto a 90d — dos cifras del mismo
        sistema contradiciéndose (lo pilló coherence_check el 12-ago-2026)."""
        from pathlib import Path
        import portfolio_tracker as pt
        import signal_postmortem as sp
        for mod in (pt, sp):
            src = Path(mod.__file__).read_text()
            assert 'solo_politica_vigente' in src, f'{mod.__name__} no usa el corte canónico'
            # y que no se lo hayan reimplementado al lado: un filtrado real
            # indexa un DataFrame, así que lleva corchetes en la misma línea
            # (las menciones en comentarios y mensajes no cuentan)
            inline = [l for l in src.splitlines()
                      if 'UPSIDE_ALTO' in l and '[' in l and ']' in l
                      and not l.lstrip().startswith('#')]
            assert not inline, f'{mod.__name__} reimplementa el corte inline: {inline}'


class TestDesfaseNoEsIncoherencia:
    """El postmortem es semanal y el tracker diario: tras cambiar un criterio,
    el postmortem publicado se queda con el anterior hasta el lunes. Eso es un
    artefacto viejo, no una contradicción — y un check que salta en rojo sin
    nada que arreglar se aprende a ignorar."""

    def test_un_postmortem_mas_viejo_se_marca_como_desfase(self):
        from coherence_check import postmortem_vs_tracker_summary
        r = postmortem_vs_tracker_summary(
            {'generated_at': '2026-08-10T07:00:00',
             'resumen': {'horizonte': 'return_90d', 'win_rate': 35.6}},
            {'generated_at': '2026-08-12T07:00:00',
             'overall': {'90d': {'win_rate': 61.5}}})
        assert len(r) == 1 and r[0].startswith('⏳')

    def test_misma_fecha_y_discrepan_SI_es_incoherencia(self):
        """Si ambos corrieron el mismo día y no cuadran, hay un error real —
        es lo que pilló esta comprobación el 5-ago-2026."""
        from coherence_check import postmortem_vs_tracker_summary
        r = postmortem_vs_tracker_summary(
            {'generated_at': '2026-08-12T07:00:00',
             'resumen': {'horizonte': 'return_90d', 'win_rate': 35.6}},
            {'generated_at': '2026-08-12T07:00:00',
             'overall': {'90d': {'win_rate': 61.5}}})
        assert len(r) == 1 and not r[0].startswith('⏳')


class TestPrintReportNoTumbaElPipeline:
    """El 10-sep-2026 el pipeline entero murió con KeyError: 'return_14d' en
    print_report. El día anterior se renombró ese campo a `return_pct` (el
    ranking pasó de 14 días fijos al horizonte de tesis) y se actualizaron el
    JSON y el frontend, pero el print del informe por consola se quedó atrás.

    El paso es [CRITICAL] y no lleva `|| echo`, así que un print de adorno
    tumbó el job. Es el mismo patrón que ya cazó
    TestFilterOpportunitiesEndToEnd en ai_quality_filter: los tests unitarios
    validaban el summary, pero nadie EJECUTABA el informe.

    Por eso este test llama a print_report de verdad contra el summary que
    genera el propio tracker, en vez de mockearlo.
    """

    def test_informe_completo_sobre_summary_real(self, capsys):
        recs = [
            _make_rec(ticker='AAA', strategy='VALUE', return_14d=5.0, win_14d=True,
                      signal_date=pd.Timestamp('2026-04-15')),
            _make_rec(ticker='BBB', strategy='VALUE', return_14d=-3.0, win_14d=False,
                      signal_date=pd.Timestamp('2026-05-01')),
            _make_rec(ticker='CCC', strategy='EU_VALUE', return_14d=2.0, win_14d=True,
                      signal_date=pd.Timestamp('2026-05-02')),
        ]
        tracker = _make_tracker(_make_df(*recs))
        summary = tracker.generate_summary()
        tracker.print_report(summary)          # no debe lanzar
        salida = capsys.readouterr().out
        assert 'TOP 5 PERFORMERS' in salida
        assert 'AAA' in salida

    def test_no_revienta_con_un_summary_al_que_le_faltan_campos(self):
        """Un summary de una versión anterior, o recortado, no puede tumbar el
        paso: el informe es texto para el log, no una salida del pipeline."""
        tracker = _make_tracker(_make_df(_make_rec(ticker='AAA', strategy='VALUE')))
        tracker.print_report({
            'total_signals': 1,
            'top_performers': [{'ticker': 'AAA'}],        # sin return ni strategy
            'worst_performers': [{}],                     # vacío del todo
        })


class TestPrecioFosil:
    """`signal_price` se congela al registrar. Si el CSV trae un precio viejo,
    la señal nace con un precio que ya no existe y el rendimiento que se le
    calcula incluye un movimiento ANTERIOR a la señal.

    EME: 16 filas entre el 8-abr y el 12-jun-2026, todas con `signal_price`
    750,42 mientras la acción llegaba a 943. Cada reemisión se apuntaba una
    subida ya ocurrida. Son el 73% de las señales MOMENTUM del tracker, y con
    ellas la estrategia aparenta un alfa de +10,9% a 7 días.

    El cooldown de 21 días llegó después y ya impide las reemisiones. Lo que
    faltaba era impedir el precio fósil: la reemisión era el síntoma, el CSV sin
    regenerar la causa.
    """

    def test_un_csv_con_el_dato_viejo_no_registra_señales(self, capsys):
        import pandas as pd
        from portfolio_tracker import PortfolioTracker
        viejo = pd.Timestamp.now().normalize() - pd.Timedelta(days=10)
        df = pd.DataFrame([{'ticker': 'EME', 'current_price': 750.42,
                            'score_timestamp': viejo.strftime('%Y-%m-%d')}])
        assert PortfolioTracker._antiguedad_del_dato(df) == 10
        assert PortfolioTracker._dato_caducado(PortfolioTracker.__new__(PortfolioTracker), df, 'x.csv')

    def test_un_csv_de_hoy_sí_registra(self):
        import pandas as pd
        from portfolio_tracker import PortfolioTracker
        hoy = pd.Timestamp.now().normalize().strftime('%Y-%m-%d')
        df = pd.DataFrame([{'ticker': 'EME', 'current_price': 943.0, 'score_timestamp': hoy}])
        assert not PortfolioTracker._dato_caducado(PortfolioTracker.__new__(PortfolioTracker), df, 'x.csv')

    def test_un_csv_sin_fecha_declarada_no_se_bloquea(self):
        """No declarar la fecha no es prueba de estar caducado; bloquear ahí
        dejaría el tracker mudo por un motivo que nadie ha comprobado."""
        import pandas as pd
        from portfolio_tracker import PortfolioTracker
        df = pd.DataFrame([{'ticker': 'EME', 'current_price': 943.0}])
        assert PortfolioTracker._antiguedad_del_dato(df) is None
        assert not PortfolioTracker._dato_caducado(PortfolioTracker.__new__(PortfolioTracker), df, 'x.csv')


class TestSimulacionSinSesiones:
    """28-oct-2026: una señal registrada hoy no tiene sesiones detrás, el for de
    la simulación no daba vueltas y el else leía sim_day sin definir. La
    excepción saltaba el resto de señales del mismo ticker (CLPBY)."""

    def test_la_señal_de_hoy_no_tapa_a_las_demás_del_ticker(self, monkeypatch):
        import pandas as pd
        import portfolio_tracker as pt
        hoy = pd.Timestamp.now().normalize()
        antes = hoy - pd.Timedelta(days=10)
        base = dict(ticker='CLPBY', strategy='VALUE', status='ACTIVE',
                    signal_price=100.0, stop_loss=90.0, target_price=110.0)
        t = pt.PortfolioTracker.__new__(pt.PortfolioTracker)
        t.recommendations = pd.DataFrame([
            {**base, 'signal_date': hoy.strftime('%Y-%m-%d')},
            {**base, 'signal_date': antes.strftime('%Y-%m-%d')},
        ])
        dias = pd.date_range(antes, hoy, freq='D')
        hist = pd.DataFrame({'Open': 100.0, 'Close': 105.0, 'Low': 99.0,
                             'High': [100.0] * 3 + [112.0] * (len(dias) - 3)}, index=dias)
        ticker = MagicMock()
        ticker.history.return_value = hist
        monkeypatch.setattr(pt.yf, 'Ticker', lambda *_: ticker)
        monkeypatch.setattr(pt.time, 'sleep', lambda *_: None)
        monkeypatch.setattr(t, '_save_recommendations', lambda: None)

        t.update_performance()

        assert t.recommendations.loc[1, 'exit_reason'] == 'TARGET'
        assert pd.isna(t.recommendations.loc[0].get('exit_reason'))


class TestCotizacionTrasladada:
    """Ashtead (AHT.L → SUNB) y CRH dejaron Londres: Yahoo borra la línea vieja
    y sus filas se pedían cada día con un 404 sin llegar nunca a los 90 días."""

    def _yf(self, monkeypatch, series):
        import portfolio_tracker as pt

        def ticker(simbolo):
            t = MagicMock()
            t.history.return_value = series.get(simbolo, pd.DataFrame())
            return t
        monkeypatch.setattr(pt.yf, 'Ticker', ticker)
        monkeypatch.setitem(pt.COTIZACION_TRASLADADA, 'ZZZ.L', ('ZZZ', 'GBPUSD=X', 100.0))
        return pt

    def test_se_mide_con_la_linea_nueva_en_peniques(self, monkeypatch):
        dias = pd.date_range('2026-03-02', periods=3, freq='B', tz='America/New_York')
        usd = pd.DataFrame({c: [80.0, 84.0, 88.0] for c in ('Open', 'High', 'Low', 'Close')}, index=dias)
        fx = pd.DataFrame({'Close': [1.25, 1.25, 1.10]},
                          index=pd.date_range('2026-03-02', periods=3, freq='B', tz='Europe/London'))
        pt = self._yf(monkeypatch, {'ZZZ': usd, 'GBPUSD=X': fx})
        h = pt._historial('ZZZ.L', '2026-03-01', '2026-03-06')
        assert list(h['Close'].round(2)) == [6400.0, 6720.0, 8000.0]
        assert h.index.tz is None

    def test_sin_tipo_de_cambio_no_se_inventa_el_precio(self, monkeypatch):
        dias = pd.date_range('2026-03-02', periods=2, freq='B')
        usd = pd.DataFrame({c: [80.0, 84.0] for c in ('Open', 'High', 'Low', 'Close')}, index=dias)
        pt = self._yf(monkeypatch, {'ZZZ': usd})
        assert pt._historial('ZZZ.L', '2026-03-01', '2026-03-06').empty

    def test_lo_que_no_se_trasladó_va_tal_cual(self, monkeypatch):
        dias = pd.date_range('2026-03-02', periods=2, freq='B', tz='America/New_York')
        h0 = pd.DataFrame({c: [10.0, 11.0] for c in ('Open', 'High', 'Low', 'Close')}, index=dias)
        pt = self._yf(monkeypatch, {'AAA': h0})
        assert list(pt._historial('AAA', '2026-03-01', '2026-03-06')['Close']) == [10.0, 11.0]


class TestRegistroDelVigia:
    """El vigía avisa fuera de hora y el tracker no corre hasta la madrugada."""

    def test_la_señal_es_del_dia_del_aviso_y_no_se_duplica(self, monkeypatch, tmp_path):
        monkeypatch.chdir(tmp_path)
        (tmp_path / 'docs').mkdir()
        ayer = (pd.Timestamp.now().normalize() - pd.Timedelta(days=1)).strftime('%Y-%m-%d')
        pd.DataFrame([{'ticker': 'AAA', 'price': 88.0, 'target': 100.0, 'stop': 84.0,
                       'fecha_aviso': ayer, 'score_timestamp': ayer}]).to_csv(
            tmp_path / 'docs' / 'rebote_tras_resultados_extendido.csv', index=False)
        t = _make_tracker()
        monkeypatch.setattr(t, '_save_recommendations', lambda: None)
        t.record_signals()
        t.record_signals()
        r = t.recommendations[t.recommendations['strategy'] == 'TRAS_RESULTADOS']
        assert len(r) == 1
        assert r['signal_date'].iloc[0] == pd.Timestamp(ayer) and r['signal_price'].iloc[0] == 88.0


class TestRegistraLoQueSePublica:
    """El tracker medía una cartera aparte: nota 50-65, upside 10-30, sin tecnología
    ni inmobiliario, solo en tendencia alcista, sin ESPERAR, máximo 5 al día. La
    cifra de rendimiento hablaba de una selección que la app no enseñaba."""

    def _publicar(self, monkeypatch, tmp_path, filas):
        monkeypatch.chdir(tmp_path)
        (tmp_path / 'docs').mkdir()
        hoy = pd.Timestamp.now().strftime('%Y-%m-%d %H:%M:%S')
        pd.DataFrame([{'company_name': f['ticker'], 'current_price': 100.0, 'score_timestamp': hoy,
                       'data_as_of_date': hoy[:10], **f} for f in filas]).to_csv(
            tmp_path / 'docs' / 'value_opportunities_filtered.csv', index=False)
        t = _make_tracker()
        monkeypatch.setattr(t, '_save_recommendations', lambda: None)
        t.record_signals()
        return t.recommendations[t.recommendations['strategy'] == 'VALUE'].set_index('ticker')

    def test_entra_todo_lo_publicado(self, monkeypatch, tmp_path):
        filas = [{'ticker': f'T{i}', 'value_score': 85.0, 'value_grupo': 'PRIORIDAD', 'sector': 'Technology',
                  'analyst_upside_pct': 45.0, 'entry_readiness': 'ESPERAR', 'market_regime': 'CORRECTION',
                  'proximity_to_52w_high': -55.0} for i in range(8)]
        assert len(self._publicar(monkeypatch, tmp_path, filas)) == 8

    def test_guarda_lo_que_hace_falta_para_medir_por_grupos(self, monkeypatch, tmp_path):
        r = self._publicar(monkeypatch, tmp_path, [{
            'ticker': 'AAA', 'value_score': 84.0, 'value_grupo': 'PRIORIDAD', 'per_z': -1.8, 'ventas_anual_pct': 14.0,
            'revision_13s_pct': 2.1, 'bpa_sobre_tendencia_pct': 12.0, 'fundamental_score': 71.0}])
        fila = r.loc['AAA']
        assert fila['value_grupo'] == 'PRIORIDAD' and fila['per_z'] == -1.8
        assert fila['fundamental_score'] == 71.0 and fila['revision_13s_pct'] == 2.1
        assert fila['ventas_anual_pct'] == 14.0


class TestSubirAPrioridadEsSeñalNueva:
    """ADSK y FCNCA pasaron de OBSERVAR a PRIORIDAD el 20-nov con una fila de OBSERVAR
    de días antes. El enfriamiento de 21 días las saltó: ni se medían en su grupo ni
    tenían aviso de venta, que solo conoce lo que el tracker registró en PRIORIDAD."""

    def _registrar(self, monkeypatch, tmp_path, grupo_antes, grupo_hoy):
        monkeypatch.chdir(tmp_path)
        (tmp_path / 'docs').mkdir()
        hoy = pd.Timestamp.now()
        pd.DataFrame([{'ticker': 'ADSK', 'company_name': 'ADSK', 'current_price': 245.0, 'value_score': 90.0,
                       'value_grupo': grupo_hoy, 'score_timestamp': hoy.strftime('%Y-%m-%d %H:%M:%S'),
                       'data_as_of_date': hoy.strftime('%Y-%m-%d')}]).to_csv(
            tmp_path / 'docs' / 'value_opportunities_filtered.csv', index=False)
        t = _make_tracker()
        t.recommendations = pd.concat([t.recommendations, pd.DataFrame([{
            'ticker': 'ADSK', 'strategy': 'VALUE', 'signal_date': hoy.normalize() - pd.Timedelta(days=7),
            'signal_price': 240.0, 'value_grupo': grupo_antes, 'status': 'ACTIVE'}])], ignore_index=True)
        monkeypatch.setattr(t, '_save_recommendations', lambda: None)
        t.record_signals()
        return t.recommendations[t.recommendations['ticker'] == 'ADSK']

    def test_de_observar_a_prioridad_se_registra(self, monkeypatch, tmp_path):
        r = self._registrar(monkeypatch, tmp_path, 'OBSERVAR', 'PRIORIDAD')
        assert list(r['value_grupo']) == ['OBSERVAR', 'PRIORIDAD']
        assert r['signal_price'].iloc[-1] == 245.0

    def test_seguir_en_prioridad_no_repite(self, monkeypatch, tmp_path):
        assert len(self._registrar(monkeypatch, tmp_path, 'PRIORIDAD', 'PRIORIDAD')) == 1

    def test_seguir_en_observar_no_repite(self, monkeypatch, tmp_path):
        assert len(self._registrar(monkeypatch, tmp_path, 'OBSERVAR', 'OBSERVAR')) == 1

    def test_bajar_a_observar_no_es_señal(self, monkeypatch, tmp_path):
        assert len(self._registrar(monkeypatch, tmp_path, 'PRIORIDAD', 'OBSERVAR')) == 1


class TestSoloValueUS:
    """12-nov-2026, el usuario: «que solo calcule value us». Con los mercados de fuera
    de EE. UU. apagados, Europa ni se recalcula ni cuenta en el titular."""

    def _filas(self):
        columnas = list(_make_tracker().recommendations.columns)
        filas = []
        for i, (estr, ret) in enumerate([('VALUE', 5.0)] * 12 + [('EU_VALUE', -20.0)] * 12):
            f = {c: np.nan for c in columnas}
            f.update({'ticker': f'Z{i:03d}Q', 'company_name': 'Prueba', 'strategy': estr,
                      'signal_date': pd.Timestamp('2026-05-04') + pd.Timedelta(days=i),
                      'signal_price': 100.0, 'value_score': 70.0, 'analyst_upside_pct': 15.0,
                      'status': 'COMPLETED', 'return_90d': ret, 'win_90d': ret > 0,
                      'sector': 'Technology', 'market_regime': 'BULL'})
            filas.append(f)
        return pd.DataFrame(filas)

    def test_el_titular_no_mezcla_europa(self, monkeypatch):
        import portfolio_tracker as pt
        monkeypatch.setattr(pt, 'FUERA_DE_EEUU', False)
        s = _make_tracker(self._filas()).generate_summary()
        assert s['overall']['90d']['count'] == 12
        assert s['overall']['90d']['win_rate'] == 100.0
        assert 'eu_value_strategy' not in s and 'alpha_eu' not in s

    def test_con_europa_encendida_vuelve_a_contar(self, monkeypatch):
        import portfolio_tracker as pt
        monkeypatch.setattr(pt, 'FUERA_DE_EEUU', True)
        s = _make_tracker(self._filas()).generate_summary()
        assert s['overall']['90d']['count'] == 24
        assert 'eu_value_strategy' in s


class TestIdeasDePrioridad:
    """Página de Resultados (3-dic-2026): cada idea de Prioridad con su entrada y su salida.
    Se cierra cuando la regla dice vender, no con stop ni al objetivo del analista
    (a INTU le había puesto «STOP» y a BRO, PGR y PAYX «TARGET»)."""

    def _docs(self, tmp_path, per_z=-0.5, precio=110.0):
        docs = tmp_path / 'docs'
        (docs / 'portfolio_tracker').mkdir(parents=True)
        pd.DataFrame([{'ticker': 'AAA', 'strategy': 'VALUE', 'signal_date': '2026-11-09', 'signal_price': 100.0,
                       'value_grupo': 'PRIORIDAD', 'status': 'ACTIVE', 'company_name': 'Aaa Inc.'}]).to_csv(
            docs / 'portfolio_tracker' / 'recommendations.csv', index=False)
        pd.DataFrame([{'ticker': 'AAA', 'value_grupo': 'OBSERVAR', 'motivo_fuera': '', 'per_z': per_z,
                       'ventas_anual_pct': 14.0, 'analyst_upside_pct': 12.0}]).to_csv(docs / 'value_estado.csv', index=False)
        pd.DataFrame([{'ticker': 'AAA', 'current_price': precio}]).to_csv(docs / 'fundamental_scores.csv', index=False)
        t = _make_tracker(pd.read_csv(docs / 'portfolio_tracker' / 'recommendations.csv', parse_dates=['signal_date']))
        return docs, t

    def test_se_cierra_cuando_la_regla_dice_vender(self, tmp_path):
        docs, t = self._docs(tmp_path)
        assert t.cerrar_prioridades(docs, hoy=pd.Timestamp('2026-11-20')) == 1
        f = t.recommendations.iloc[0]
        assert f['exit_reason'] == 'VENTA_REGLA' and f['exit_price'] == 110.0 and f['exit_date'] == '2026-11-20'
        assert f['exit_day'] == 11 and f['exit_pnl_pct'] == 10.0
        assert 'PER ya no está barato' in f['exit_motivo']

    def test_sin_motivo_sigue_abierta(self, tmp_path):
        docs, t = self._docs(tmp_path, per_z=-0.9)
        assert t.cerrar_prioridades(docs) == 0 and pd.isna(t.recommendations.iloc[0].get('exit_reason'))

    def test_sin_precio_no_se_cierra(self, tmp_path):
        docs, t = self._docs(tmp_path, precio=float('nan'))
        assert t.cerrar_prioridades(docs) == 0

    def test_vendida_y_otra_vez_en_prioridad_es_idea_nueva(self, monkeypatch, tmp_path):
        """BRO: entró el 9-nov, se vendió el 26 y volvió a Prioridad el 1-dic."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / 'docs').mkdir()
        hoy = pd.Timestamp.now()
        pd.DataFrame([{'ticker': 'BRO', 'company_name': 'BRO', 'current_price': 75.5, 'value_score': 90.0,
                       'value_grupo': 'PRIORIDAD', 'score_timestamp': hoy.strftime('%Y-%m-%d %H:%M:%S'),
                       'data_as_of_date': hoy.strftime('%Y-%m-%d')}]).to_csv(
            tmp_path / 'docs' / 'value_opportunities_filtered.csv', index=False)
        t = _make_tracker()
        t.recommendations = pd.concat([t.recommendations, pd.DataFrame([{
            'ticker': 'BRO', 'strategy': 'VALUE', 'signal_date': hoy.normalize() - pd.Timedelta(days=10),
            'signal_price': 72.0, 'value_grupo': 'PRIORIDAD', 'status': 'ACTIVE', 'exit_reason': 'VENTA_REGLA'}])],
            ignore_index=True)
        monkeypatch.setattr(t, '_save_recommendations', lambda: None)
        t.record_signals()
        assert len(t.recommendations[t.recommendations['ticker'] == 'BRO']) == 2

    def test_historial_con_cerradas_y_abiertas(self, monkeypatch, tmp_path):
        import portfolio_tracker as pt
        docs, t = self._docs(tmp_path)
        t.cerrar_prioridades(docs, hoy=pd.Timestamp('2026-11-20'))
        t.recommendations = pd.concat([t.recommendations, pd.DataFrame([{
            'ticker': 'BBB', 'strategy': 'VALUE', 'signal_date': pd.Timestamp('2026-11-18'), 'signal_price': 50.0,
            'value_grupo': 'PRIORIDAD', 'company_name': 'Bbb'}])], ignore_index=True)
        pd.DataFrame([{'ticker': 'AAA', 'current_price': 110.0}, {'ticker': 'BBB', 'current_price': 45.0}]).to_csv(
            docs / 'fundamental_scores.csv', index=False)
        dias = pd.date_range('2026-11-02', '2026-12-03', freq='B')
        spy = pd.DataFrame({'Close': np.linspace(100, 110, len(dias))}, index=dias)
        monkeypatch.setattr(pt, '_historial', lambda *a, **k: spy)
        h = t.historial_ideas(docs, hoy=pd.Timestamp('2026-12-03'))
        a, b = h['ideas']
        assert (a['ticker'], a['abierta'], a['resultado_pct'], a['salida'], a['dias']) == ('AAA', False, 10.0, '2026-11-20', 11)
        assert (b['ticker'], b['abierta'], b['resultado_pct'], b['salida']) == ('BBB', True, -10.0, None)
        assert a['sp500_pct'] is not None and 0 < a['sp500_pct'] < 10
        assert h['resumen'] == {'ideas': 2, 'cerradas': 1, 'abiertas': 1, 'ganadoras': 1, 'le_ganan_al_sp500': 1,
                                'resultado_medio_pct': 10.0, 'sp500_medio_pct': a['sp500_pct']}
        import json
        json.dumps(h, allow_nan=False)


def test_historial_con_un_dia_sin_cierre_del_sp500(monkeypatch, tmp_path):
    """4-dic-2026: yfinance trajo un día sin cierre del S&P y el NaN tumbó el registro entero."""
    import json
    import portfolio_tracker as pt
    docs = tmp_path / 'docs'
    docs.mkdir()
    pd.DataFrame([{'ticker': 'AAA', 'current_price': 110.0}]).to_csv(docs / 'fundamental_scores.csv', index=False)
    t = _make_tracker(pd.DataFrame([{'ticker': 'AAA', 'strategy': 'VALUE', 'signal_date': pd.Timestamp('2026-11-18'),
                                     'signal_price': 100.0, 'value_grupo': 'PRIORIDAD', 'company_name': float('nan')}]))
    dias = pd.date_range('2026-11-16', '2026-12-03', freq='B')
    cierre = np.linspace(100, 110, len(dias))
    cierre[-1] = np.nan                                      # el último día, sin cierre
    monkeypatch.setattr(pt, '_historial', lambda *a, **k: pd.DataFrame({'Close': cierre}, index=dias))
    h = t.historial_ideas(docs, hoy=pd.Timestamp('2026-12-03'))
    json.dumps(h, allow_nan=False)
    assert h['ideas'][0]['empresa'] == 'AAA' and h['ideas'][0]['sp500_pct'] is not None


def test_una_prioridad_abierta_no_se_repite_aunque_pase_el_enfriamiento(monkeypatch, tmp_path):
    """4-dic-2026: ADBE, abierta desde el 12-nov, se volvió a apuntar a los 22 días."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'docs').mkdir()
    hoy = pd.Timestamp.now()
    pd.DataFrame([{'ticker': 'ADBE', 'company_name': 'ADBE', 'current_price': 217.8, 'value_score': 98.0,
                   'value_grupo': 'PRIORIDAD', 'score_timestamp': hoy.strftime('%Y-%m-%d %H:%M:%S'),
                   'data_as_of_date': hoy.strftime('%Y-%m-%d')}]).to_csv(tmp_path / 'docs' / 'value_opportunities_filtered.csv', index=False)
    t = _make_tracker()
    t.recommendations = pd.concat([t.recommendations, pd.DataFrame([{
        'ticker': 'ADBE', 'strategy': 'VALUE', 'signal_date': hoy.normalize() - pd.Timedelta(days=22),
        'signal_price': 237.6, 'value_grupo': 'PRIORIDAD', 'status': 'ACTIVE'}])], ignore_index=True)
    monkeypatch.setattr(t, '_save_recommendations', lambda: None)
    t.record_signals()
    assert len(t.recommendations[t.recommendations['ticker'] == 'ADBE']) == 1
