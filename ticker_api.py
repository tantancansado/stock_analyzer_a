#!/usr/bin/env python3
from __future__ import annotations
from supabase_auth import bearer

"""
TICKER ANALYZER API - Flask backend para el dashboard
Estrategia CACHE-FIRST:
  1. Si el ticker está en los CSVs del pipeline diario → respuesta completa en <1s
  2. Si no → análisis live con yfinance (funciona en local, puede fallar en Railway)

Ejecutar:
    python3 ticker_api.py

API:
    GET /api/analyze/<ticker>           → análisis completo en JSON
    GET /api/health                     → estado del servidor
    GET /api/tickers                    → lista de tickers en cache
    GET /api/value-opportunities        → VALUE picks (US)
    GET /api/eu-value-opportunities     → VALUE picks (EU)
    GET /api/global-value               → VALUE picks (Global: BR/KR/JP/HK)
    GET /api/momentum-opportunities     → Momentum picks
    GET /api/sector-rotation            → Sector rotation data
    GET /api/options-flow               → Options flow data
    GET /api/mean-reversion             → Mean reversion opportunities
    GET /api/recurring-insiders         → Recurring insider buys
    GET /api/portfolio-tracker          → Portfolio tracker summary
    GET /api/market-regime              → US + EU market regime
    GET /api/backtest                   → Latest backtest results
    GET /api/theses/<ticker>            → Investment thesis for ticker
    GET /api/search?q=<query>          → Autocomplete: ticker/empresa

Puerto: 5002 (local) | PORT env var (Railway)

PRINCIPIO: null si no hay dato, nunca 50 inventado.
"""

from flask import Flask, jsonify, request
from flask.json.provider import DefaultJSONProvider
from flask_cors import CORS
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
import pandas as pd
import json
import jwt as pyjwt
import time
import re
import os
import logging
import math
from pathlib import Path
from datetime import date, datetime

from currency_normalizer import normalize_info
from ticker_api_config import load_runtime_config
from ticker_api_data import build_dataset_summary, load_csv_file, load_json_file, load_static_datasets
from ticker_api_helpers import (
    sf as _sf,
    sfl as _sfl,
    safe_int as _safe_int,
    clamp as _clamp,
    truthy as _truthy,
    first_value as _first_value,
    pct_from_ratio as _pct_from_ratio,
    extract_jwt_sub as _extract_jwt_sub,
    earnings_estimate_avg as _earnings_estimate_avg,
    earnings_history_stats as _earnings_history_stats_from_df,
    reaccion_a_resultados as _reaccion_a_resultados,
    score_contribution as _score_contribution,
)

_logger = logging.getLogger(__name__)

app = Flask(__name__)


class _JSONSinNaN(DefaultJSONProvider):
    """NaN e Infinity no son JSON válido, y el navegador no los perdona.

    Python los serializa sin rechistar —`json.dumps` los escribe tal cual y
    `json.load` los relee— así que desde el lado del servidor todo parece
    correcto. Pero `JSON.parse` del navegador falla con «Unexpected token 'N'»
    y axios entrega la respuesta sin parsear: la petición sale 200, llegan
    118 KB, y la página se queda a cero sin un solo error en consola.

    Le pasaba al Calendario de catalizadores el 22-sep-2026: la API devolvía
    128 eventos y la pantalla decía «Total eventos 0 · Generado Invalid Date»
    por tres NaN en `surprise_pct`, `eps_act` y `avg_surprise_pct`.

    Se convierten a null, que es lo que significan: no hay dato.
    """

    @staticmethod
    def default(o):
        if isinstance(o, float) and (math.isnan(o) or math.isinf(o)):
            return None
        return DefaultJSONProvider.default(o)

    def dumps(self, obj, **kwargs):
        kwargs.setdefault('allow_nan', False)
        return super().dumps(_sin_nan(obj), **kwargs)


def _sin_nan(o):
    """Recorre la respuesta cambiando NaN/Infinity por None."""
    if isinstance(o, float):
        return None if (math.isnan(o) or math.isinf(o)) else o
    if isinstance(o, dict):
        return {k: _sin_nan(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_sin_nan(v) for v in o]
    return o


app.json = _JSONSinNaN(app)

_RUNTIME = load_runtime_config()
_IS_PRODUCTION = _RUNTIME.is_production
_DEFAULT_HOURLY_LIMIT = _RUNTIME.default_hourly_limit
_DEFAULT_DAILY_LIMIT = _RUNTIME.default_daily_limit
_RATE_LIMIT_STORAGE_URI = _RUNTIME.rate_limit_storage_uri
_AUTH_BYPASS_ENABLED = _RUNTIME.auth_bypass_enabled
_REQUIRE_SUPABASE_AUTH = _RUNTIME.require_supabase_auth
_PUBLIC_PATHS = set(_RUNTIME.public_paths)
_ALLOWED_EMAILS = _RUNTIME.allowed_emails

limiter = Limiter(
    app=app,
    key_func=get_remote_address,
    default_limits=[f"{_DEFAULT_DAILY_LIMIT} per day", f"{_DEFAULT_HOURLY_LIMIT} per hour"],
    storage_uri=_RATE_LIMIT_STORAGE_URI,
)

_CORS_ORIGINS = _RUNTIME.cors_origins
CORS(app, origins=_CORS_ORIGINS, supports_credentials=True)

if _RATE_LIMIT_STORAGE_URI == "memory://" and _IS_PRODUCTION:
    _logger.warning(
        "RATE_LIMIT_STORAGE_URI usa memory:// en produccion; con multiples workers los limites no seran consistentes."
    )
if _AUTH_BYPASS_ENABLED:
    _logger.warning("AUTH_BYPASS activo; la API permitira acceso sin JWT.")
if _IS_PRODUCTION and not _ALLOWED_EMAILS:
    # No es fail-closed a propósito (ver build_allowed_emails): un self-signup
    # sin lista blanca deja entrar a cualquiera que se registre, así que si
    # ALLOWED_EMAILS se te olvida configurar en Railway, avisa aquí en vez de
    # descubrirlo por un usuario no autorizado con acceso a todo.
    _logger.warning("ALLOWED_EMAILS no configurado en producción; el self-signup, si está "
                    "activo en Supabase, dará acceso a CUALQUIER email que se registre.")


# ─────────────────────────────────────────────────────────────────────────────
# JWT AUTH (Supabase — JWKS, works with ECC P-256 and legacy HS256)
# ─────────────────────────────────────────────────────────────────────────────

SUPABASE_URL = _RUNTIME.supabase_url
_jwks_client = _RUNTIME.jwks_client
_SUPABASE_JWT_SECRET = os.environ.get('SUPABASE_JWT_SECRET', '')

@app.before_request
def _check_auth():
    """Verify Supabase JWT — tries JWKS (ES256) first, falls back to JWT secret (HS256).
    Local bypass requires AUTH_BYPASS=true; production fails closed by default.
    """
    if request.path in _PUBLIC_PATHS or request.method == "OPTIONS":
        return
    if _AUTH_BYPASS_ENABLED:
        return
    if not _jwks_client and not _SUPABASE_JWT_SECRET:
        if _REQUIRE_SUPABASE_AUTH:
            _logger.error("Auth requerida pero SUPABASE_URL/SUPABASE_JWT_SECRET no configurados.")
            return jsonify({'error': 'Auth misconfigured'}), 503
        return
    token = request.headers.get('Authorization', '').replace('Bearer ', '').strip()
    if not token:
        return jsonify({'error': 'Unauthorized'}), 401
    verified = False
    payload = None
    if _jwks_client:
        try:
            signing_key = _jwks_client.get_signing_key_from_jwt(token)
            payload = pyjwt.decode(token, signing_key.key,
                         algorithms=['ES256', 'RS256'],
                         options={"verify_aud": False})
            verified = True
        except Exception as e:
            print(f"[AUTH] JWKS verify failed: {e} | header: {token.split('.')[0] if '.' in token else '?'}", flush=True)
    if not verified and _SUPABASE_JWT_SECRET:
        try:
            payload = pyjwt.decode(token, _SUPABASE_JWT_SECRET,
                         algorithms=['HS256'],
                         options={"verify_aud": False})
            verified = True
        except Exception as e:
            print(f"[AUTH] HS256 verify failed: {e}", flush=True)
    if not verified:
        return jsonify({'error': 'Invalid token'}), 401
    # Token válido = firmado por Supabase, no dice QUIÉN puede entrar. Con
    # self-signup abierto en Supabase Auth, cualquiera que se registre saca un
    # JWT igual de válido que uno autorizado — la lista blanca es lo que
    # distingue "es de verdad un usuario de Supabase" de "es uno de LOS
    # NUESTROS". Vacía (sin configurar) no restringe, ver build_allowed_emails.
    if _ALLOWED_EMAILS:
        email = str((payload or {}).get('email', '')).strip().lower()
        if email not in _ALLOWED_EMAILS:
            _logger.warning("Acceso denegado: %s no está en ALLOWED_EMAILS", email or '(sin email en el token)')
            return jsonify({'error': 'not_authorized',
                           'message': 'Tu cuenta no tiene acceso a esta app. Contacta con el administrador.'}), 403

# ─────────────────────────────────────────────────────────────────────────────
# CARGA DE CACHE AL ARRANCAR
# ─────────────────────────────────────────────────────────────────────────────

def _load_csv(path, index_col='ticker'):
    return load_csv_file(path, index_col=index_col, logger=_logger)


def _load_json(path):
    return load_json_file(path, logger=_logger)


_DATASETS = load_static_datasets(logger=_logger)
DOCS = _DATASETS.docs
DF_5D = _DATASETS.df_5d
DF_ML = _DATASETS.df_ml
DF_FUND_US = _DATASETS.df_fund_us
DF_FUND_EU = _DATASETS.df_fund_eu
DF_FUND = _DATASETS.df_fund
DF_SCORES = _DATASETS.df_scores
DF_INSIDERS = _DATASETS.df_insiders
DF_REVERSION = _DATASETS.df_reversion
DF_OPTIONS = _DATASETS.df_options
DF_PRICES = _DATASETS.df_prices
DF_POSITIONS = _DATASETS.df_positions
DF_INDUSTRIES = _DATASETS.df_industries
TICKER_CACHE = _DATASETS.ticker_cache

print(build_dataset_summary(_DATASETS))


# ─────────────────────────────────────────────────────────────────────────────
# UTILIDADES
# ─────────────────────────────────────────────────────────────────────────────

# _sf imported from ticker_api_helpers.sf


def _validate_ticker(ticker):
    return bool(re.match(r'^[A-Z0-9.\-]{1,10}$', ticker.upper())) if ticker else False


def _get_tier(score):
    if score is None:  return None, None
    if score >= 80:    return "🔥", "LEGENDARY"
    if score >= 70:    return "💎", "ELITE"
    if score >= 60:    return "✅", "EXCELLENT"
    if score >= 50:    return "📊", "GOOD"
    if score >= 40:    return "⚡", "AVERAGE"
    return "⚠️", "WEAK"


def _row(df, ticker):
    """Devuelve la fila de un df para el ticker, o None si no existe."""
    if df.empty or ticker not in df.index:
        return None
    return df.loc[ticker]


def _calc_base(vcp, ml, fund):
    """Calcula contribuciones y base score. None donde no hay datos reales."""
    vcp_c  = round(vcp  * 0.40, 1) if vcp  is not None else None
    ml_c   = round(ml   * 0.30, 1) if ml   is not None else None
    fund_c = round(fund * 0.30, 1) if fund is not None else None
    available = [c for c in [vcp_c, ml_c, fund_c] if c is not None]
    base = round(sum(available), 1) if available else None
    return base, vcp_c, ml_c, fund_c


_MOTIVOS_NO_EVALUADO = (
    'too many requests', 'rate limit', '429', 'insufficient data', 'error:',
)


def _no_evaluado(motivo: str) -> bool:
    """¿El motivo de un filtro dice que no se pudo evaluar, en vez de un veredicto?

    Mismo criterio que usa super_score_integrator para no penalizar: yfinance
    rate-limitea de dos formas, con excepción ("Too Many Requests") y devolviendo
    historial vacío ("Insufficient data"). Ninguna de las dos es un resultado.
    """
    m = str(motivo or '').lower()
    return any(p in m for p in _MOTIVOS_NO_EVALUADO)


def _notna_str(row, key, fallback=''):
    """Lee un campo string de un pandas Series; devuelve fallback si NaN."""
    val = row.get(key, fallback)
    try:
        if pd.isna(val):
            return fallback
    except (TypeError, ValueError):
        pass
    return str(val) if val is not None else fallback


# ─────────────────────────────────────────────────────────────────────────────
# ANÁLISIS DESDE CACHE (rápido, funciona en Railway)
# ─────────────────────────────────────────────────────────────────────────────

def _parse_health_earnings(rfund):
    """Parse health_details and earnings_details JSON strings from fundamental_scores row."""
    result = {
        "current_ratio": None, "operating_margin_pct": None,
        "debt_to_equity_fund": None, "profit_margin_pct": None,
        "fcf_per_share": None,
    }
    if rfund is None:
        return result
    import ast as _ast
    try:
        hd = rfund.get('health_details')
        if hd is not None and not (isinstance(hd, float) and pd.isna(hd)):
            if isinstance(hd, str):
                try:
                    hd_dict = json.loads(hd)
                except (ValueError, KeyError):
                    try:
                        hd_dict = _ast.literal_eval(hd)
                    except Exception:
                        hd_dict = {}
            elif isinstance(hd, dict):
                hd_dict = hd
            else:
                hd_dict = {}
            result["current_ratio"]        = _sf(hd_dict.get('current_ratio'))
            result["operating_margin_pct"] = _sf(hd_dict.get('operating_margin_pct'))
            result["debt_to_equity_fund"]  = _sf(hd_dict.get('debt_to_equity'))
    except Exception:
        pass
    try:
        ed = rfund.get('earnings_details')
        if ed is not None and not (isinstance(ed, float) and pd.isna(ed)):
            if isinstance(ed, str):
                try:
                    ed_dict = json.loads(ed)
                except (ValueError, KeyError):
                    try:
                        ed_dict = _ast.literal_eval(ed)
                    except Exception:
                        ed_dict = {}
            elif isinstance(ed, dict):
                ed_dict = ed
            else:
                ed_dict = {}
            result["profit_margin_pct"] = _sf(ed_dict.get('profit_margin_pct'))
    except Exception:
        pass
    result["fcf_per_share"] = _sf(rfund.get('fcf_per_share'))
    return result


def _live_earnings_days(ticker: str) -> tuple[int | None, str | None]:
    """Fetch next earnings date live from yfinance. Returns (days_to_earnings, earnings_date_str).
    Used to override stale CSV values — Railway deploy snapshots go out of date fast."""
    try:
        import yfinance as _yf
        cal = _yf.Ticker(ticker).calendar
        if not cal:
            return None, None
        ed_list = cal.get('Earnings Date')
        if not ed_list:
            return None, None
        import datetime as _dt
        today = _dt.date.today()
        dates = [d for d in ed_list if isinstance(d, _dt.date) and d >= today]
        if not dates:
            return None, None
        nxt = min(dates)
        days = (nxt - today).days
        return days, nxt.strftime('%Y-%m-%d')
    except Exception:
        return None, None


def _analyze_from_cache(ticker):
    """Construye la respuesta completa usando los CSVs del pipeline diario.
    Principio: null donde no hay dato, nunca valores inventados."""
    r5d     = _row(DF_5D, ticker)
    rml     = _row(DF_ML, ticker)
    rfund   = _row(DF_FUND, ticker)
    # super_scores_ultimate.csv es un fósil: nadie lo escribe desde que el
    # pipeline se partió en VALUE/MOMENTUM y su contenido es del 19-feb-2026.
    # Se queda como respaldo de IDENTIDAD (nombre de la empresa, sector), que no
    # caduca, pero no de nada medido: un score, un ranking sectorial o un
    # interés corto de hace siete meses no son el dato de hoy, y al servirlos
    # junto a un precio actual nada delataba la diferencia.
    rident  = _row(DF_SCORES, ticker)
    rscores = None
    rprice  = _row(DF_PRICES, ticker)
    tc      = TICKER_CACHE.get(ticker, {})

    # ── VCP score ──────────────────────────────────────────────────────────
    vcp_score = _sf(r5d.get('vcp_score') if r5d is not None else None)
    if vcp_score is None and rscores is not None:
        vcp_score = _sf(rscores.get('vcp_score'))

    # ── ML score ──────────────────────────────────────────────────────────
    ml_score = _sf(r5d.get('ml_score') if r5d is not None else None)
    if ml_score is None and rml is not None:
        ml_score = _sf(rml.get('ml_score'))
    if ml_score is None and rscores is not None:
        ml_score = _sf(rscores.get('ml_score'))

    # ── Fundamental score ─────────────────────────────────────────────────
    fund_score = _sf(r5d.get('fundamental_score') if r5d is not None else None)
    if fund_score is None and rfund is not None:
        fund_score = _sf(rfund.get('fundamental_score'))
    if fund_score is None and rscores is not None:
        fund_score = _sf(rscores.get('fundamental_score'))

    # ── Final score (del pipeline — dato genuino) ─────────────────────────
    final_score = None
    if r5d is not None:
        _fs = r5d.get('super_score_5d')
        if _fs is None or (isinstance(_fs, float) and pd.isna(_fs)):
            _fs = r5d.get('super_score_ultimate')
        final_score = _sf(_fs)
    if final_score is None and rscores is not None:
        final_score = _sf(rscores.get('super_score_ultimate'))
    # Si tampoco hay CSV score, calcular desde componentes disponibles
    if final_score is None:
        available = []
        if vcp_score is not None:  available.append(vcp_score * 0.40)
        if ml_score  is not None:  available.append(ml_score  * 0.30)
        if fund_score is not None: available.append(fund_score * 0.30)
        final_score = round(sum(available), 1) if available else None

    tier_emoji, tier_label = _get_tier(final_score)

    # ── Campos 5D ─────────────────────────────────────────────────────────
    if r5d is not None:
        insiders_score  = _sf(r5d.get('insiders_score'), 0.0)
        inst_score      = _sf(r5d.get('institutional_score'), 0.0)
        num_whales      = _sf(r5d.get('num_whales'), 0)
        top_whales      = _notna_str(r5d, 'top_whales')
        sector_name     = _notna_str(r5d, 'sector_name', tc.get('sector', 'Unknown'))
        sector_score    = _sf(r5d.get('sector_score'))
        sector_momentum = _notna_str(r5d, 'sector_momentum', 'stable')
        tier_boost      = _sf(r5d.get('tier_boost'), 0)
        price_target    = _sf(r5d.get('price_target'))
        upside_pct      = _sf(r5d.get('upside_percent'))
        entry_score     = _sf(r5d.get('entry_score'))
        pe_ratio        = _sf(r5d.get('pe_ratio'))
        peg_ratio       = _sf(r5d.get('peg_ratio'))
        fcf_yield       = _sf(r5d.get('fcf_yield'))
        roe             = _sf(r5d.get('roe'))
        rev_growth      = _sf(r5d.get('revenue_growth'))
        next_earnings   = _notna_str(r5d, 'next_earnings') or None
        days_to_earn    = _sf(r5d.get('days_to_earnings'))
        _cp_r5d = _sf(r5d.get('current_price'))
        current_price   = _cp_r5d if _cp_r5d is not None else _sf(tc.get('current_price'))
        company_name    = (_notna_str(r5d, 'company_name')
                          if 'company_name' in r5d.index
                          else tc.get('company_name', ticker))
        if not company_name:
            company_name = tc.get('company_name', ticker)
    else:
        insiders_score = 0.0; inst_score = 0.0; num_whales = 0; top_whales = ''
        tier_boost = 0; price_target = None; upside_pct = None; entry_score = None
        pe_ratio = None; peg_ratio = None; fcf_yield = None; roe = None; rev_growth = None
        next_earnings = None; days_to_earn = None
        current_price = _sf(tc.get('current_price'))
        company_name  = tc.get('company_name', ticker)
        sector_score  = None; sector_momentum = 'stable'
        sector_name   = tc.get('sector', 'Unknown')
        if rident is not None:
            company_name = _notna_str(rident, 'company_name', company_name) or company_name
            sector_name  = _notna_str(rident, 'sector', sector_name) or sector_name

    # ── Filtros técnicos desde super_scores_ultimate ───────────────────────
    #
    # Estos filtros dependen de yfinance y cuando les rate-limitea no dan un
    # resultado: dan un error. El CSV de producción tenía los 82 tickers con
    # ad_signal=UNKNOWN, ad_score=50.0 y el motivo literal "Error: Too Many
    # Requests. Rate limited." — y la app lo servía como el análisis de hoy.
    #
    # Un 50.0 es el centinela de dato ausente (regla del proyecto: nunca
    # puntuar con él), y un ma_filter_pass=False junto a un rate-limit no
    # significa que la tendencia sea bajista, significa que no se evaluó — la
    # misma regla que ya aplica super_score_integrator al no penalizar. Sin
    # dato se devuelve None y la interfaz no enseña la métrica.
    ma_passes = None; ma_score = None; ma_checks = None; ma_reason = ''
    ad_signal = None; ad_score = None; ad_reason = ''
    if rscores is not None:
        ma_reason = _notna_str(rscores, 'ma_filter_reason')
        if not _no_evaluado(ma_reason):
            _ma_pass = rscores.get('ma_filter_pass')
            ma_passes = bool(_ma_pass) if _ma_pass is not None and not (isinstance(_ma_pass, float) and pd.isna(_ma_pass)) else None
            ma_score  = _sf(rscores.get('ma_filter_score'))
        else:
            ma_reason = ''

        ad_reason = _notna_str(rscores, 'ad_reason')
        _ads = rscores.get('ad_signal')
        _ad_sig = str(_ads) if _ads is not None and not (isinstance(_ads, float) and pd.isna(_ads)) else None
        if not _no_evaluado(ad_reason) and _ad_sig not in (None, 'UNKNOWN'):
            ad_signal = _ad_sig
            ad_score  = _sf(rscores.get('ad_score'))
        else:
            ad_reason = ''

    # ── RS Line (Minervini) ────────────────────────────────────────────────
    rs_line_score = rs_line_percentile = None
    rs_line_at_high = None   # bool or None
    rs_line_trend = None     # str: 'up'/'flat'/'down' or None

    # Try rfund first (fundamental_scores.csv), then rscores (super_scores_ultimate.csv)
    for _src in [rfund, rscores]:
        if _src is None:
            continue
        if rs_line_score is None:
            rs_line_score = _sf(_src.get('rs_line_score'))
        if rs_line_percentile is None:
            rs_line_percentile = _sf(_src.get('rs_line_percentile'))
        if rs_line_at_high is None:
            _raw = _src.get('rs_line_at_new_high')
            if _raw is not None and not (isinstance(_raw, float) and pd.isna(_raw)):
                rs_line_at_high = bool(_raw)
        if rs_line_trend is None:
            _rt = _src.get('rs_line_trend')
            if _rt is not None and not (isinstance(_rt, float) and pd.isna(_rt)):
                rs_line_trend = str(_rt)

    # ── CANSLIM "A" — EPS/Revenue Acceleration ────────────────────────────
    eps_growth_yoy = rev_growth_yoy = None
    eps_accelerating = rev_accelerating = None
    eps_accel_quarters = rev_accel_quarters = None

    for _src in [rfund, rscores]:
        if _src is None:
            continue
        if eps_growth_yoy is None:
            eps_growth_yoy = _sf(_src.get('eps_growth_yoy'))
        if rev_growth_yoy is None:
            rev_growth_yoy = _sf(_src.get('rev_growth_yoy'))
        if eps_accel_quarters is None:
            eps_accel_quarters = _sf(_src.get('eps_accel_quarters'))
        if rev_accel_quarters is None:
            rev_accel_quarters = _sf(_src.get('rev_accel_quarters'))
        if eps_accelerating is None:
            _raw = _src.get('eps_accelerating')
            if _raw is not None and not (isinstance(_raw, float) and pd.isna(_raw)):
                eps_accelerating = bool(_raw)
        if rev_accelerating is None:
            _raw = _src.get('rev_accelerating')
            if _raw is not None and not (isinstance(_raw, float) and pd.isna(_raw)):
                rev_accelerating = bool(_raw)

    # ── Industry Group Ranking ─────────────────────────────────────────────
    industry_group_rank = industry_group_total = industry_group_percentile = None
    industry_group_label = None
    if rscores is not None:
        industry_group_rank        = _sf(rscores.get('industry_group_rank'))
        industry_group_total       = _sf(rscores.get('industry_group_total'))
        industry_group_percentile  = _sf(rscores.get('industry_group_percentile'))
        _lbl = rscores.get('industry_group_label')
        if _lbl is not None and not (isinstance(_lbl, float) and pd.isna(_lbl)):
            industry_group_label = str(_lbl)

    # ── Short Interest + 52w Proximity ────────────────────────────────────
    short_pct_float = short_ratio = proximity_52w = None
    short_squeeze = None  # bool
    for _src in [rfund, rscores]:
        if _src is None:
            continue
        if short_pct_float is None:
            short_pct_float = _sf(_src.get('short_percent_float'))
        if short_ratio is None:
            short_ratio = _sf(_src.get('short_ratio'))
        if proximity_52w is None:
            proximity_52w = _sf(_src.get('proximity_to_52w_high'))
        if short_squeeze is None:
            _raw = _src.get('short_squeeze_potential')
            if _raw is not None and not (isinstance(_raw, float) and pd.isna(_raw)):
                short_squeeze = bool(_raw)

    # ── Trend Template ─────────────────────────────────────────────────────
    trend_template_score = None
    trend_template_pass  = None  # bool
    for _src in [rfund, rscores]:
        if _src is None:
            continue
        if trend_template_score is None:
            trend_template_score = _sf(_src.get('trend_template_score'))
        if trend_template_pass is None:
            _raw = _src.get('trend_template_pass')
            if _raw is not None and not (isinstance(_raw, float) and pd.isna(_raw)):
                trend_template_pass = bool(_raw)

    # ── Target Prices (analyst + DCF + P/E) ───────────────────────────────
    tp_analyst = tp_analyst_high = tp_analyst_low = None
    tp_analyst_upside = tp_analyst_count = tp_analyst_rec = None
    tp_dcf = tp_dcf_upside = tp_pe = tp_pe_upside = None
    for _src in [rfund, rscores]:
        if _src is None:
            continue
        if tp_analyst is None:      tp_analyst       = _sf(_src.get('target_price_analyst'))
        if tp_analyst_high is None: tp_analyst_high  = _sf(_src.get('target_price_analyst_high'))
        if tp_analyst_low is None:  tp_analyst_low   = _sf(_src.get('target_price_analyst_low'))
        if tp_analyst_upside is None: tp_analyst_upside = _sf(_src.get('analyst_upside_pct'))
        if tp_analyst_rec is None:
            _raw = _src.get('analyst_recommendation')
            if _raw is not None and not (isinstance(_raw, float) and pd.isna(_raw)):
                tp_analyst_rec = str(_raw)
        if tp_analyst_count is None:
            _raw = _src.get('analyst_count')
            if _raw is not None and not (isinstance(_raw, float) and pd.isna(_raw)):
                try:
                    tp_analyst_count = int(_raw)
                except (ValueError, TypeError):
                    pass
        if tp_dcf is None:          tp_dcf           = _sf(_src.get('target_price_dcf'))
        if tp_dcf_upside is None:   tp_dcf_upside    = _sf(_src.get('target_price_dcf_upside_pct'))
        if tp_pe is None:           tp_pe            = _sf(_src.get('target_price_pe'))
        if tp_pe_upside is None:    tp_pe_upside     = _sf(_src.get('target_price_pe_upside_pct'))

    # ── ML detalles ────────────────────────────────────────────────────────
    ml_quality = ml_momentum = ml_trend = ml_volume = None
    if rml is not None:
        ml_quality  = _notna_str(rml, 'quality') or None
        ml_momentum = _sf(rml.get('momentum_score'))
        ml_trend    = _sf(rml.get('trend_score'))
        ml_volume   = _sf(rml.get('volume_score'))

    # ── Insiders ───────────────────────────────────────────────────────────
    insider_data = _row(DF_INSIDERS, ticker)
    insider_info = None
    if insider_data is not None:
        insider_info = {
            "purchase_count":   int(_sf(insider_data.get('purchase_count'), 0)),
            "unique_insiders":  int(_sf(insider_data.get('unique_insiders'), 0)),
            "days_span":        int(_sf(insider_data.get('days_span'), 0)),
            "last_purchase":    _notna_str(insider_data, 'last_purchase'),
            "confidence_score": _sf(insider_data.get('confidence_score')),
        }

    # ── Mean Reversion ─────────────────────────────────────────────────────
    mr_data = _row(DF_REVERSION, ticker)
    mean_reversion = None
    if mr_data is not None:
        mean_reversion = {
            "strategy":      _notna_str(mr_data, 'strategy'),
            "quality":       _notna_str(mr_data, 'quality'),
            "reversion_score": _sf(mr_data.get('reversion_score')),
            "entry_zone":    _notna_str(mr_data, 'entry_zone'),
            "target":        _sf(mr_data.get('target')),
            "stop_loss":     _sf(mr_data.get('stop_loss')),
            "rsi":           _sf(mr_data.get('rsi')),
            "drawdown_pct":  _sf(mr_data.get('drawdown_pct')),
        }

    # ── Options flow ───────────────────────────────────────────────────────
    opt_data = _row(DF_OPTIONS, ticker)
    options_flow = None
    if opt_data is not None:
        options_flow = {
            "sentiment":       _notna_str(opt_data, 'sentiment'),
            "flow_score":      _sf(opt_data.get('flow_score')),
            "quality":         _notna_str(opt_data, 'quality'),
            "put_call_ratio":  _sf(opt_data.get('put_call_ratio')),
            "total_premium":   _sf(opt_data.get('total_premium')),
            "sentiment_emoji": _notna_str(opt_data, 'sentiment_emoji'),
            "unusual_calls":   int(_sf(opt_data.get('unusual_calls'), 0)),
            "unusual_puts":    int(_sf(opt_data.get('unusual_puts'), 0)),
        }

    # ── Entry/exit ─────────────────────────────────────────────────────────
    entry_price = stop_loss = target_price = risk_reward = None
    if rprice is not None:
        entry_price  = _sf(rprice.get('entry_price'))
        stop_loss    = _sf(rprice.get('stop_loss'))
        # La columna del CSV se llama exit_price, no target_price. Pedir un
        # nombre que no existe devuelve None sin quejarse, así que el
        # "Objetivo" de la escalera de entrada/salida ha estado vacío para
        # todos los tickers desde siempre.
        target_price = _sf(rprice.get('exit_price'))
        risk_reward  = _sf(rprice.get('risk_reward'))

    # ── Breakdown scores ───────────────────────────────────────────────────
    base, vcp_c, ml_c, fund_c = _calc_base(vcp_score, ml_score, fund_score)
    penalty = round(base - final_score, 1) if (base is not None and final_score is not None and base > final_score) else 0

    # ── Thesis ─────────────────────────────────────────────────────────────
    thesis = _build_thesis({
        'vcp_score': vcp_score or 0, 'insiders_score': insiders_score,
        'institutional_score': inst_score, 'num_whales': int(num_whales or 0),
        'top_whales': top_whales, 'sector_name': sector_name,
        'sector_momentum': sector_momentum, 'sector_score': sector_score or 0,
        'fundamental_score': fund_score or 0, 'super_score_5d': final_score or 0,
        'super_score_ultimate': final_score or 0, 'tier': tier_label,
        'price_target': price_target, 'upside_percent': upside_pct,
        'fcf_yield': fcf_yield, 'roe': roe, 'revenue_growth': rev_growth,
        'timing_convergence': False, 'vcp_repeater': False,
    })

    result = {
        "source": "pipeline_cache",
        "ticker": ticker,
        "company_name": company_name,
        "current_price": current_price,
        "analysis_time": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        "elapsed_seconds": 0.1,

        "final_score": final_score,
        "base_score": base,
        "penalty": penalty,
        "tier_emoji": tier_emoji,
        "tier_label": tier_label,

        "vcp_score": round(vcp_score, 1) if vcp_score is not None else None,
        "ml_score":  round(ml_score,  1) if ml_score  is not None else None,
        "fund_score": round(fund_score, 1) if fund_score is not None else None,
        "vcp_contribution":  vcp_c,
        "ml_contribution":   ml_c,
        "fund_contribution": fund_c,

        "price_target": price_target,
        "upside_percent": upside_pct,
        "entry_price": entry_price,
        "stop_loss": stop_loss,
        "target_price": target_price,
        "risk_reward": risk_reward,

        "insiders_score": insiders_score,
        "institutional_score": inst_score,
        "num_whales": int(num_whales or 0),
        "top_whales": top_whales,
        "tier_boost": tier_boost,

        "sector_name": sector_name,
        "sector_score": sector_score,
        "sector_momentum": sector_momentum,
        "sector_error": None,

        "ma_passes": ma_passes,
        "ma_score": ma_score,
        "ma_checks": ma_checks,
        "ma_reason": ma_reason,
        "ma_error": None,

        "ad_signal": ad_signal,
        "ad_score": ad_score,
        "ad_reason": ad_reason,
        "ad_error": None,

        "rs_line_score":       round(rs_line_score, 1) if rs_line_score is not None else None,
        "rs_line_percentile":  round(rs_line_percentile, 1) if rs_line_percentile is not None else None,
        "rs_line_at_high":     rs_line_at_high,
        "rs_line_trend":       rs_line_trend,

        "eps_growth_yoy":      round(eps_growth_yoy, 1) if eps_growth_yoy is not None else None,
        "eps_accelerating":    eps_accelerating,
        "eps_accel_quarters":  int(eps_accel_quarters) if eps_accel_quarters is not None else None,
        "rev_growth_yoy":      round(rev_growth_yoy, 1) if rev_growth_yoy is not None else None,
        "rev_accelerating":    rev_accelerating,

        "industry_group_rank":       int(industry_group_rank) if industry_group_rank is not None else None,
        "industry_group_total":      int(industry_group_total) if industry_group_total is not None else None,
        "industry_group_percentile": round(industry_group_percentile, 1) if industry_group_percentile is not None else None,
        "industry_group_label":      industry_group_label,

        "short_percent_float":     round(short_pct_float, 1) if short_pct_float is not None else None,
        "short_ratio":             round(short_ratio, 1) if short_ratio is not None else None,
        "short_squeeze_potential": short_squeeze,
        "proximity_to_52w_high":   round(proximity_52w, 1) if proximity_52w is not None else None,

        "trend_template_score": int(trend_template_score) if trend_template_score is not None else None,
        "trend_template_pass":  trend_template_pass,

        "target_price_analyst":        round(tp_analyst, 2) if tp_analyst is not None else None,
        "target_price_analyst_high":   round(tp_analyst_high, 2) if tp_analyst_high is not None else None,
        "target_price_analyst_low":    round(tp_analyst_low, 2) if tp_analyst_low is not None else None,
        "analyst_upside_pct":          round(tp_analyst_upside, 1) if tp_analyst_upside is not None else None,
        "analyst_recommendation":      tp_analyst_rec,
        "analyst_count":               tp_analyst_count,
        "target_price_dcf":            round(tp_dcf, 2) if tp_dcf is not None else None,
        "target_price_dcf_upside_pct": round(tp_dcf_upside, 1) if tp_dcf_upside is not None else None,
        "target_price_pe":             round(tp_pe, 2) if tp_pe is not None else None,
        "target_price_pe_upside_pct":  round(tp_pe_upside, 1) if tp_pe_upside is not None else None,

        "ml_quality": ml_quality,
        "ml_momentum": ml_momentum,
        "ml_trend": ml_trend,
        "ml_volume": ml_volume,
        "ml_error": None,

        "entry_score": entry_score,
        "forward_pe": pe_ratio,
        "peg_ratio": peg_ratio,
        "fcf_yield": fcf_yield,
        "roe": roe,
        "revenue_growth": rev_growth,
        "dividend_yield": _sf(r5d.get('dividend_yield_pct')) if r5d is not None else None,
        "payout_ratio": _sf(r5d.get('payout_ratio_pct')) if r5d is not None else None,
        "buyback_active": bool(r5d.get('buyback_active')) if r5d is not None and pd.notna(r5d.get('buyback_active')) else None,
        "shares_change": _sf(r5d.get('shares_change_pct')) if r5d is not None else None,
        "interest_coverage": _sf(r5d.get('interest_coverage')) if r5d is not None else _sf(rfund.get('interest_coverage')) if rfund is not None else None,
        "risk_reward": _sf(r5d.get('risk_reward')) if r5d is not None else None,
        "analyst_revision": _sf(r5d.get('analyst_revision_momentum')) if r5d is not None else None,
        "fund_error": None,

        # ── Piotroski F-Score + Magic Formula (from fundamental_scores.csv) ───
        "piotroski_score": _sf(rfund.get('piotroski_score')) if rfund is not None else None,
        "piotroski_label": rfund.get('piotroski_label') if rfund is not None else None,
        "ebit_ev_yield":   _sf(rfund.get('ebit_ev_yield')) if rfund is not None else None,
        "roic_greenblatt": _sf(rfund.get('roic_greenblatt')) if rfund is not None else None,

        # ── Health & earnings details from fundamental_scores.csv ──────────
        **_parse_health_earnings(rfund),

        "next_earnings": next_earnings,
        "days_to_earnings": days_to_earn,
        "earnings_warning": bool(rfund.get('earnings_warning')) if rfund is not None and pd.notna(rfund.get('earnings_warning')) else None,
        "earnings_catalyst": bool(rfund.get('earnings_catalyst')) if rfund is not None and pd.notna(rfund.get('earnings_catalyst')) else None,

        "insider_recurring": insider_info,
        "mean_reversion": mean_reversion,
        "options_flow": options_flow,

        "vcp_ready": False,
        "vcp_contractions": 0,
        "vcp_breakout_potential": None,
        "vcp_stage": None,
        "vcp_reason": None,
        "vcp_error": None,

        "thesis": thesis,
    }

    # Override earnings fields with live yfinance data — the CSV is a daily snapshot
    # that goes stale: earnings that already happened still show days_to_earnings=1
    live_days, live_date = _live_earnings_days(ticker)
    if live_days is not None:
        result["days_to_earnings"] = live_days
        result["next_earnings"]    = live_date
        result["earnings_warning"] = live_days <= 7
        result["earnings_catalyst"] = 7 < live_days <= 21

    return result


# ─────────────────────────────────────────────────────────────────────────────
# ANÁLISIS LIVE (yfinance — funciona en local, puede fallar en Railway)
# ─────────────────────────────────────────────────────────────────────────────

# _sfl imported from ticker_api_helpers.sfl


def _run_vcp(ticker):
    try:
        from vcp_scanner_usa import CalibratedVCPScanner
        result = CalibratedVCPScanner().process_single_ticker(ticker)
        if result is None:
            return None, {}, "No cumple criterios VCP mínimos"
        return (_sfl(result.vcp_score), {
            "ready_to_buy":      bool(getattr(result, 'ready_to_buy', False)),
            "contractions":      len(getattr(result, 'contractions', []) or []),
            "breakout_potential": _sfl(getattr(result, 'breakout_potential', None)),
            "stage":             getattr(result, 'stage_analysis', None),
            "reason":            getattr(result, 'reason', None),
        }, None)
    except Exception as e:
        return None, {}, str(e)


def _run_ml(ticker):
    try:
        from ml_scoring import MLScorer
        result = MLScorer().score_ticker(ticker)
        if result is None:
            return None, {}, "Datos insuficientes (< 50 días)"
        return (_sfl(result.get('ml_score')), {
            "quality":        result.get('quality'),
            "momentum_score": _sfl(result.get('momentum_score')),
            "trend_score":    _sfl(result.get('trend_score')),
            "volume_score":   _sfl(result.get('volume_score')),
        }, None)
    except Exception as e:
        return None, {}, str(e)


def _run_fundamentals(ticker):
    try:
        from fundamental_analyzer import FundamentalAnalyzer
        fa = FundamentalAnalyzer()
        fund_score  = _sfl(fa.get_fundamental_score(ticker))
        fund_data   = fa.get_fundamental_data(ticker)
        entry_score = _sfl(fa.calculate_entry_score(ticker))
        pt = None
        try:
            pt = fa.calculate_custom_price_target(ticker)
        except Exception:
            pass
        details = {}
        if fund_data:
            val_d  = fund_data.get('valuation', {})
            prof   = fund_data.get('profitability', {})
            growth = fund_data.get('growth', {})
            cf     = fund_data.get('cashflow', {})
            health = fund_data.get('financial_health', {})
            details = {
                "forward_pe":      _sfl(val_d.get('forward_pe')),
                "peg_ratio":       _sfl(val_d.get('peg_ratio')),
                "roe":             _sfl(prof.get('roe')),
                "revenue_growth":  _sfl(growth.get('revenue_growth')),
                "fcf_yield":       _sfl(cf.get('fcf_yield')),
                "debt_to_equity":  _sfl(health.get('debt_to_equity')),
                "profit_margin":   _sfl(prof.get('profit_margin')),
                "current_price":   _sfl(fund_data.get('current_price')),
            }
        pt_det = {}
        if pt:
            pt_det = {
                "custom_target":   _sfl(pt.get('custom_target')),
                "upside_percent":  _sfl(pt.get('upside_percent')),
            }
        return fund_score, details, entry_score, pt_det, None
    except Exception as e:
        return None, {}, None, {}, str(e)


def _run_ma(ticker):
    try:
        from moving_average_filter import MovingAverageFilter
        return MovingAverageFilter().check_stock(ticker), None
    except Exception as e:
        return {'passes': None, 'score': None, 'checks_passed': None, 'reason': str(e)}, str(e)


def _run_ad(ticker):
    try:
        from accumulation_distribution_filter import AccumulationDistributionFilter
        return AccumulationDistributionFilter().analyze_stock(ticker), None
    except Exception as e:
        return {'signal': None, 'score': None, 'reason': str(e)}, str(e)


def _run_sector(ticker):
    try:
        from sector_enhancement import SectorEnhancement
        se = SectorEnhancement()
        sc  = _sfl(se.calculate_sector_score(ticker))
        mom = se.get_sector_momentum(ticker)
        name = 'Unknown'
        try:
            import yfinance as yf
            name = yf.Ticker(ticker).info.get('sector', 'Unknown') or 'Unknown'
        except Exception:
            pass
        return sc, mom, name, None
    except Exception as e:
        return None, None, 'Unknown', str(e)


def _precios_entrada_salida(ticker):
    """Entrada/stop/objetivo del CSV diario de entradas y salidas."""
    fila = _row(DF_PRICES, ticker)
    if fila is None:
        return {"entry_price": None, "stop_loss": None, "target_price": None, "risk_reward": None}
    return {
        "entry_price":  _sf(fila.get('entry_price')),
        "stop_loss":    _sf(fila.get('stop_loss')),
        "target_price": _sf(fila.get('exit_price')),
        "risk_reward":  _sf(fila.get('risk_reward')),
    }


def _calc_live_score(vcp, ml, fund, ma, ad):
    """Calcula base/penalty/final desde scores live. None si no hay datos.

    Los pesos se reparten entre los componentes que SÍ existen. Antes se
    sumaban los disponibles sin más, así que a un ticker sin VCP se le comía
    el 40% del peso en silencio: puntuaba sobre 60 y se presentaba sobre 100.
    AVGO, con fundamental 64.1 y ML 50.6, salía con una base de 34.4.
    """
    pesos = [(vcp, 0.40), (ml, 0.30), (fund, 0.30)]
    presentes = [(v, w) for v, w in pesos if v is not None]
    if not presentes:
        return None, None, None
    peso_total = sum(w for _, w in presentes)
    base = sum(v * w for v, w in presentes) / peso_total

    pen = 0.0
    # Un filtro de media móvil que no llegó a evaluarse (rate-limit de
    # yfinance, historial vacío) NO es una tendencia bajista. Es la regla del
    # proyecto y la que ya aplica super_score_integrator; aquí faltaba, y un
    # -20 por un "Too Many Requests" hundía el score de cualquier ticker que
    # tocara el rate-limit. AVGO: 34.4 de base menos 25 de castigo = 9.4.
    ma_passes = ma.get('passes')
    if not _no_evaluado(ma.get('reason')):
        if ma_passes is False:
            pen += 20
        elif ma_passes is True and (_sfl(ma.get('score'), 100) or 100) < 80:
            pen += 5

    if not _no_evaluado(ad.get('reason')):
        sig = ad.get('signal')
        if sig == 'STRONG_DISTRIBUTION': pen += 15
        elif sig == 'DISTRIBUTION':      pen += 10
        ad_sc = _sfl(ad.get('score'))
        if ad_sc is not None and ad_sc < 50:
            pen += 5

    return round(base, 1), round(pen, 1), round(max(0, min(100, base - pen)), 1)


def _analyze_live(ticker):
    """Análisis completo con yfinance. Puede ser lento y fallar en Railway."""
    t0 = time.time()

    company_name = ticker; current_price = None
    try:
        import yfinance as yf
        info = yf.Ticker(ticker).info
        company_name  = info.get('longName') or info.get('shortName') or ticker
        current_price = _sfl(info.get('currentPrice') or info.get('regularMarketPrice'))
    except Exception:
        pass

    vcp_score,  vcp_det,  vcp_err  = _run_vcp(ticker);           time.sleep(0.3)
    ml_score,   ml_det,   ml_err   = _run_ml(ticker);            time.sleep(0.3)
    fund_score, fund_det, entry_score, pt_det, fund_err = _run_fundamentals(ticker)
    if current_price is None:
        current_price = fund_det.get('current_price')
    time.sleep(0.3)
    ma_result, ma_err = _run_ma(ticker);                          time.sleep(0.3)
    ad_result, ad_err = _run_ad(ticker);                          time.sleep(0.3)
    sector_score, sector_mom, sector_name, sector_err = _run_sector(ticker)

    base, penalty, final = _calc_live_score(vcp_score, ml_score, fund_score, ma_result, ad_result)
    tier_emoji, tier_label = _get_tier(final)
    vcp_c, ml_c, fund_c = (
        round(vcp_score  * 0.40, 1) if vcp_score  is not None else None,
        round(ml_score   * 0.30, 1) if ml_score   is not None else None,
        round(fund_score * 0.30, 1) if fund_score is not None else None,
    )

    # Insiders / mean reversion / options desde cache aunque sea live
    insider_data = _row(DF_INSIDERS, ticker)
    insider_info = None
    if insider_data is not None:
        insider_info = {
            "purchase_count":   int(_sf(insider_data.get('purchase_count'), 0)),
            "unique_insiders":  int(_sf(insider_data.get('unique_insiders'), 0)),
            "days_span":        int(_sf(insider_data.get('days_span'), 0)),
            "last_purchase":    _notna_str(insider_data, 'last_purchase'),
            "confidence_score": _sf(insider_data.get('confidence_score')),
        }

    mr_data = _row(DF_REVERSION, ticker)
    mean_reversion = None
    if mr_data is not None:
        mean_reversion = {
            "strategy":        _notna_str(mr_data, 'strategy'),
            "quality":         _notna_str(mr_data, 'quality'),
            "reversion_score": _sf(mr_data.get('reversion_score')),
            "entry_zone":      _notna_str(mr_data, 'entry_zone'),
            "target":          _sf(mr_data.get('target')),
            "rsi":             _sf(mr_data.get('rsi')),
        }

    opt_data = _row(DF_OPTIONS, ticker)
    options_flow = None
    if opt_data is not None:
        options_flow = {
            "sentiment":       _notna_str(opt_data, 'sentiment'),
            "flow_score":      _sf(opt_data.get('flow_score')),
            "quality":         _notna_str(opt_data, 'quality'),
            "sentiment_emoji": _notna_str(opt_data, 'sentiment_emoji'),
            "unusual_calls":   int(_sf(opt_data.get('unusual_calls'), 0)),
            "unusual_puts":    int(_sf(opt_data.get('unusual_puts'), 0)),
        }

    thesis = _build_thesis({
        'vcp_score': vcp_score or 0, 'insiders_score': 0,
        'sector_name': sector_name, 'sector_momentum': sector_mom or 'stable',
        'sector_score': sector_score or 0, 'fundamental_score': fund_score or 0,
        'super_score_5d': final or 0, 'tier': tier_label,
        'price_target': pt_det.get('custom_target'),
        'upside_percent': pt_det.get('upside_percent'),
        'fcf_yield': fund_det.get('fcf_yield'),
        'roe': fund_det.get('roe'),
        'revenue_growth': fund_det.get('revenue_growth'),
        'num_whales': 0, 'timing_convergence': False, 'vcp_repeater': False,
    })

    return {
        "source": "live_yfinance",
        "ticker": ticker,
        "company_name": company_name,
        "current_price": current_price,
        "analysis_time": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        "elapsed_seconds": round(time.time() - t0, 1),

        "final_score": final,
        "base_score": base,
        "penalty": penalty,
        "tier_emoji": tier_emoji,
        "tier_label": tier_label,

        "vcp_score":  round(vcp_score,  1) if vcp_score  is not None else None,
        "ml_score":   round(ml_score,   1) if ml_score   is not None else None,
        "fund_score": round(fund_score, 1) if fund_score is not None else None,
        "vcp_contribution":  vcp_c,
        "ml_contribution":   ml_c,
        "fund_contribution": fund_c,

        "price_target": pt_det.get('custom_target'),
        "upside_percent": pt_det.get('upside_percent'),
        # Entrada/stop/objetivo salen de super_opportunities_with_prices.csv.
        # Iban fijos a None aquí, así que un ticker que pasara por el camino en
        # vivo perdía una escalera de precios que sí existe.
        #
        # El comentario anterior decía que ese fichero «SÍ se recalcula a
        # diario», y era medio cierto: se recalculaban los PRECIOS, pero leía
        # de `super_scores_ultimate.csv`, un fósil de feb-2026. Así que servía
        # entradas y objetivos de hoy sobre fundamentales de siete meses atrás
        # — y parecía al día precisamente porque el precio lo estaba. Arreglado
        # en add_entry_exit_to_opportunities.py: fuente viva + guardián de
        # antigüedad. Si un ticker no está, esto devuelve None, que es lo
        # correcto: mejor sin escalera que con una que engaña.
        **_precios_entrada_salida(ticker),

        "insiders_score": 0, "institutional_score": 0,
        "num_whales": 0, "top_whales": "", "tier_boost": 0,

        "sector_name": sector_name,
        "sector_score": sector_score,
        "sector_momentum": sector_mom,
        "sector_error": sector_err,

        "ma_passes": ma_result.get('passes'),
        "ma_score":  _sf(ma_result.get('score')),
        "ma_checks": ma_result.get('checks_passed'),
        "ma_reason": ma_result.get('reason', ''),
        "ma_error":  ma_err,

        "ad_signal": ad_result.get('signal'),
        "ad_score":  _sf(ad_result.get('score')),
        "ad_reason": ad_result.get('reason', ''),
        "ad_error":  ad_err,

        "ml_quality":   ml_det.get('quality'),
        "ml_momentum":  ml_det.get('momentum_score'),
        "ml_trend":     ml_det.get('trend_score'),
        "ml_volume":    ml_det.get('volume_score'),
        "ml_error":     ml_err,

        "entry_score":     entry_score,
        "forward_pe":      fund_det.get('forward_pe'),
        "peg_ratio":       fund_det.get('peg_ratio'),
        "fcf_yield":       fund_det.get('fcf_yield'),
        "roe":             fund_det.get('roe'),
        "revenue_growth":  fund_det.get('revenue_growth'),
        "debt_to_equity":  fund_det.get('debt_to_equity'),
        "fund_error":      fund_err,

        "next_earnings": None, "days_to_earnings": None,

        "insider_recurring": insider_info,
        "mean_reversion":    mean_reversion,
        "options_flow":      options_flow,

        "vcp_ready":             vcp_det.get('ready_to_buy', False),
        "vcp_contractions":      vcp_det.get('contractions', 0),
        "vcp_breakout_potential": vcp_det.get('breakout_potential'),
        "vcp_stage":             vcp_det.get('stage'),
        "vcp_reason":            vcp_det.get('reason'),
        "vcp_error":             vcp_err,

        "thesis": thesis,
    }


# ─────────────────────────────────────────────────────────────────────────────
# THESIS
# ─────────────────────────────────────────────────────────────────────────────

def _build_thesis(opp):
    try:
        from investment_thesis_generator import InvestmentThesisGenerator
        return InvestmentThesisGenerator.generate_thesis(opp)
    except Exception as e:
        return f"(Error generando tesis: {e})"


# ─────────────────────────────────────────────────────────────────────────────
# ENDPOINTS
# ─────────────────────────────────────────────────────────────────────────────

@app.route('/')
def index():
    cached = list(DF_5D.index) if not DF_5D.empty else []
    return f"""
    <h2>Ticker Analyzer API</h2>
    <p><code>GET /api/analyze/&lt;ticker&gt;</code> — análisis completo</p>
    <p><code>GET /api/health</code> — estado</p>
    <p><code>GET /api/tickers</code> — tickers en cache ({len(cached)})</p>
    <p>Ejemplo: <a href="/api/analyze/AAPL">/api/analyze/AAPL</a></p>
    """


@app.route('/api/health')
def health():
    cached = list(DF_5D.index) if not DF_5D.empty else []
    return jsonify({
        "status": "ok",
        "timestamp": datetime.now().isoformat(),
        "cached_tickers": len(cached),
        "modules": {
            "5d_scores":     not DF_5D.empty,
            "ml_scores":     not DF_ML.empty,
            "fundamental":   not DF_FUND.empty,
            "super_scores":  not DF_SCORES.empty,
            "insiders":      not DF_INSIDERS.empty,
            "mean_reversion": not DF_REVERSION.empty,
            "options_flow":  not DF_OPTIONS.empty,
        }
    })


@app.route('/api/tickers')
def tickers():
    cached = sorted(DF_5D.index.tolist()) if not DF_5D.empty else []
    return jsonify({"tickers": cached, "count": len(cached)})


@app.route('/api/analyze/<ticker>')
@limiter.limit("20 per minute")
def analyze(ticker):
    ticker = ticker.upper().strip()
    if not _validate_ticker(ticker):
        return jsonify({"error": f"Ticker inválido: '{ticker}'"}), 400

    try:
        # DF_SCORES (super_scores_ultimate.csv) NO cuenta como cache.
        #
        # Nadie escribe ese fichero desde que el pipeline se partió en
        # VALUE/MOMENTUM: save_results solo se llama con 'value_opportunities'
        # y 'momentum_opportunities'. Es un fósil del 19-feb-2026 con 82
        # tickers, de los cuales 75 no están en ninguna otra fuente — AVGO,
        # ACN, ADBE, ANET... Al contar como cache, buscarlos devolvía los
        # scores de febrero en vez de recalcular: AVGO salía con un final
        # score de 26.8 que llevaba dentro los 35 puntos de penalización del
        # régimen CORRECTION de entonces. El precio sí era el de hoy, así que
        # nada delataba que el resto fuese de hace siete meses.
        #
        # Sigue sirviendo de respaldo para nombre y sector (eso no caduca),
        # pero un ticker que solo esté ahí va al análisis en vivo.
        in_cache = (
            (not DF_5D.empty and ticker in DF_5D.index) or
            (not DF_ML.empty and ticker in DF_ML.index) or
            (ticker in TICKER_CACHE)
        )

        if in_cache:
            result = _analyze_from_cache(ticker)
        else:
            result = _analyze_live(ticker)
            if not result.get('current_price') and result.get('ml_error'):
                result['warning'] = (
                    'Ticker no está en el cache del pipeline diario. '
                    'El análisis live puede ser incompleto en entornos cloud.'
                )

        result = _merge_analysis_with_search_enrichment(result, ticker)
        thesis_text = str(result.get('thesis') or '').strip()
        if (not thesis_text) or thesis_text.startswith('(Error generando tesis'):
            result['thesis'] = _build_thesis({
                'vcp_score': _sf(result.get('vcp_score'), 0) or 0,
                'insiders_score': _sf(result.get('insiders_score'), 0) or 0,
                'institutional_score': _sf(result.get('institutional_score'), 0) or 0,
                'num_whales': _safe_int(result.get('num_whales'), 0) or 0,
                'top_whales': result.get('top_whales') or '',
                'sector_name': result.get('sector_name') or 'Unknown',
                'sector_momentum': result.get('sector_momentum') or 'stable',
                'sector_score': _sf(result.get('sector_score'), 0) or 0,
                'fundamental_score': _sf(result.get('fund_score'), 0) or 0,
                'super_score_5d': _sf(result.get('final_score'), 0) or 0,
                'super_score_ultimate': _sf(result.get('final_score'), 0) or 0,
                'tier': result.get('tier_label') or 'NEUTRAL',
                'price_target': result.get('price_target') or result.get('target_price_analyst'),
                'upside_percent': result.get('upside_percent') or result.get('analyst_upside_pct'),
                'fcf_yield': result.get('fcf_yield'),
                'roe': result.get('roe'),
                'revenue_growth': result.get('revenue_growth'),
                'timing_convergence': False,
                'vcp_repeater': False,
            })

        return jsonify(result)

    except Exception as e:
        _logger.exception("Error procesando %s: %s", ticker, e)
        return jsonify({
            "error": "Internal server error",
            "ticker": ticker,
        }), 500


# ─────────────────────────────────────────────────────────────────────────────
# DASHBOARD DATA ENDPOINTS (for React frontend)
# ─────────────────────────────────────────────────────────────────────────────

def _csv_to_json_response(csv_candidates):
    """Smart fallback: try CSV files in order, return first with data."""
    for csv_path, label in csv_candidates:
        p = Path(csv_path)
        if p.exists():
            try:
                df = pd.read_csv(p)
                if len(df) > 0:
                    # Use pandas to_json to safely convert NaN → null (valid JSON)
                    # df.to_dict() with Python's json module would emit NaN literals (invalid JSON)
                    records = json.loads(df.to_json(orient='records'))
                    return jsonify({
                        "data": records,
                        "count": len(df),
                        "source": label,
                    })
            except Exception:
                continue
    return jsonify({"data": [], "count": 0, "source": "none"})


@app.route('/api/value-opportunities')
def value_opportunities():
    # SIN el CSV sin filtrar en la cascada.
    #
    # El gate de calidad es fail-CLOSED: si Claude no verifica un pick, no se
    # publica. Esta cascada era fail-OPEN: si no se publicó ninguno, servía el
    # universo entero — y el sin-filtrar ni siquiera tiene columna
    # ai_verified, así que nada de lo que hay ahí ha pasado por el gate.
    #
    # El 11-sep-2026 se agotó el presupuesto de Claude, el filtrado quedó en 0
    # filas y la app enseñó tres días 54 ideas sin verificar con el mismo
    # aspecto que las buenas. El aviso de Telegram decía "0 filas" mientras la
    # pantalla decía otra cosa. Criterio del usuario: 0 señales antes que
    # señales falsas.
    #
    # `conviction` sí se queda: es un subconjunto MÁS estricto del filtrado,
    # no menos.
    return _csv_to_json_response([
        (DOCS / 'value_conviction.csv', 'conviction'),
        (DOCS / 'value_opportunities_filtered.csv', 'ai_filtered'),
    ])


@app.route('/api/eu-value-opportunities')
def eu_value_opportunities():
    # Solo lo verificado. A diferencia de US, aquí conviction NO es un
    # subconjunto del filtrado: se calcula desde el escáner sin filtrar, así
    # que serví nombres que el gate había descartado (NESN, SIKA...) y escondía
    # verificados que no llegaban al grado (ASML, AZN...). Ver value_opportunities().
    return _csv_to_json_response([
        (DOCS / 'european_value_opportunities_filtered.csv', 'ai_filtered'),
    ])


@app.route('/api/global-value')
def global_value_opportunities():
    return _csv_to_json_response([
        (DOCS / 'global_value_opportunities.csv', 'global_scanner'),
    ])


@app.route('/api/momentum-opportunities')
def momentum_opportunities():
    # Ver value_opportunities(): fuera el sin-filtrar de la cascada.
    return _csv_to_json_response([
        (DOCS / 'momentum_opportunities_filtered.csv', 'ai_filtered'),
    ])


@app.route('/api/sector-rotation')
def sector_rotation():
    data = _load_json(DOCS / 'sector_rotation' / 'latest_scan.json')
    return jsonify(data if data else {"results": [], "alerts": [], "opportunities": []})


@app.route('/api/options-flow')
def options_flow():
    data = _load_json(DOCS / 'options_flow.json')
    if data:
        return jsonify(data)
    # Fallback to CSV
    return _csv_to_json_response([
        (DOCS / 'options_flow.csv', 'csv'),
    ])


@app.route('/api/leaps')
def leaps_opportunities():
    """Ranking precalculado de oportunidades LEAPS deep-ITM (scan diario)."""
    data = _load_json(DOCS / 'leaps_opportunities.json')
    if not data:
        return jsonify({"error": "No LEAPS data available", "opportunities": []}), 404
    return jsonify(data)


@app.route('/api/leaps/<ticker>')
# Llama a Claude sin condición en cada request (add_ai_narrative). Con varios
# usuarios el límite genérico (100/hora, para toda la API) no protege el
# gasto real — alguien mirando tickers uno tras otro puede disparar decenas
# de llamadas pagadas sin darse cuenta. 20/hora cubre una sesión de consulta
# normal y acota el peor caso por usuario.
@limiter.limit("20 per hour")
def leaps_ticker(ticker: str):
    """Análisis LEAPS deep-ITM en vivo para un ticker concreto (on-demand).

    Calcula la cadena de opciones largas, el mejor contrato deep-ITM y la
    narrativa AI. Lento (~3-6s) porque consulta yfinance en directo.
    """
    ticker = ticker.upper().strip()[:10]
    try:
        import leaps_analyzer as _la
        signals = _la.load_app_signals()
        sig = signals.get(ticker, {})
        rate = _la.get_risk_free_rate()
        opp = _la.analyze_ticker_leaps(ticker, sig, rate)
        if not opp:
            return jsonify({
                "error": f"{ticker} no tiene LEAPS deep-ITM líquidos que cumplan los criterios "
                         f"(delta {_la.DELTA_MIN}-{_la.DELTA_MAX}, vencimiento >{_la.MIN_DTE}d, "
                         f"carry <{_la.MAX_CARRY_PCT}%/año)."
            }), 404
        _la.completar_entrada(opp)
        if request.args.get('ai', '1') != '0':
            _la.add_ai_narrative(opp)
        opp['risk_free_rate_pct'] = round(rate * 100, 2)
        opp['generated_at'] = datetime.now().isoformat()
        return jsonify(opp)
    except Exception as e:
        return jsonify({"error": f"Error analizando LEAPS de {ticker}: {e}"}), 500


@app.route('/api/micro-cap')
def micro_cap():
    return _csv_to_json_response([
        (DOCS / 'micro_cap_opportunities.csv', 'csv'),
    ])


@app.route('/api/shorts')
def shorts():
    data = _load_json(DOCS / 'short_opportunities.json')
    if data:
        # Annotate whether AI filter has run
        filtered = _load_json(DOCS / 'short_opportunities_filtered.json')
        data['ai_filtered_available'] = bool(filtered and filtered.get('data'))
        data['confirmed_count'] = filtered.get('confirmed_shorts', 0) if filtered else 0
        return jsonify(data)
    return _csv_to_json_response([
        (DOCS / 'short_opportunities.csv', 'csv'),
    ])


@app.route('/api/catalysts')
def catalysts():
    """Unified catalyst calendar: earnings, macro, FDA, opex, dividends."""
    from datetime import datetime as dt2
    data = _load_json(DOCS / 'catalysts.json')
    if not data:
        return jsonify({'events': [], 'total_events': 0, 'by_category': {}}), 200
    today = dt2.now().strftime('%Y-%m-%d')
    # Filter only future/today events and recalculate days_away
    filtered = []
    for e in data.get('events', []):
        edate = e.get('date', '')
        if edate >= today:
            e['days_away'] = (dt2.strptime(edate, '%Y-%m-%d') - dt2.now()).days
            filtered.append(e)
    data['events'] = filtered
    data['total_events'] = len(filtered)
    return jsonify(data)


@app.route('/api/portfolio-news')
def portfolio_news():
    # Por usuario y con JWT: el JSON estático de docs/ publicaba los tickers
    # de la cartera real (hasta el 29-oct-2026)
    return jsonify(_get_user_artifact_for_request('portfolio_news') or {
        'items': [], 'count': 0, 'alta_count': 0, 'media_count': 0,
        'tickers': [], 'scan_date': None, 'scan_time': None,
    })


@app.route('/api/portfolio-watch', methods=['GET'])
def portfolio_watch_get():
    cfg = _load_json(DOCS / 'portfolio_watch.json')
    return jsonify(cfg or {'tickers': []})


@app.route('/api/portfolio-watch', methods=['POST'])
@limiter.limit("10 per minute")
def portfolio_watch_post():
    """Update the portfolio watch list. Body: {"tickers": [{"ticker":"UNH","notes":"..."}]}"""
    try:
        body = request.get_json(force=True)
        tickers = body.get('tickers', [])
        # Sanitize
        clean = []
        for t in tickers:
            if isinstance(t, dict) and t.get('ticker'):
                clean.append({'ticker': t['ticker'].upper()[:10], 'notes': str(t.get('notes',''))[:80]})
            elif isinstance(t, str):
                clean.append({'ticker': t.upper()[:10], 'notes': ''})
        cfg = {
            'description': 'Tickers de cartera a monitorizar para noticias y alertas Telegram.',
            'tickers': clean,
            'updated': datetime.now().strftime('%Y-%m-%d'),
        }
        with open(DOCS / 'portfolio_watch.json', 'w') as f:
            json.dump(cfg, f, indent=2)
        return jsonify({'ok': True, 'count': len(clean)})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 400


@app.route('/api/mean-reversion')
def mean_reversion():
    data = _load_json(DOCS / 'mean_reversion_opportunities.json')
    if data:
        return jsonify(data)
    return _csv_to_json_response([
        (DOCS / 'mean_reversion_opportunities.csv', 'csv'),
    ])


@app.route('/api/bounce-broad')
def bounce_broad():
    """Bounce setups corto plazo (1-5d) sobre S&P 500 excluyendo universo curado."""
    data = _load_json(DOCS / 'bounce_setups_broad.json')
    if data:
        return jsonify(data)
    return _csv_to_json_response([
        (DOCS / 'bounce_setups_broad.csv', 'csv'),
    ])


@app.route('/api/unusual-flow')
def unusual_flow():
    """Flujo inusual de opciones, tal como lo consume la página Options flow.

    El frontend lo pide con fetchStaticOrApi('unusual_flow.json',
    '/api/unusual-flow'): primero el JSON estático de Pages y, si no hay
    VITE_CSV_BASE, este endpoint. No existía, así que el segundo camino daba
    404 y la página se quedaba en "No se puede conectar con la API" — solo se
    notaba fuera de producción, que es justo donde se prueba.

    OJO: no vale redirigir a /api/options-flow. Son datasets distintos; aquel
    devuelve {flows, sentiment_breakdown, total_premium} y la página espera
    {results, unusual_count, bullish_count, ...}.
    """
    data = _load_json(DOCS / 'unusual_flow.json')
    if data:
        return jsonify(data)
    return jsonify({'results': [], 'unusual_count': 0,
                    'bullish_count': 0, 'bearish_count': 0}), 200


@app.route('/api/bounce-catalyst-flags')
def bounce_catalyst_flags():
    """Tickers con catalizador negativo grave detectado por bounce_alerts.py.

    bounce_alerts.py calcula esto para decidir si avisa por Telegram; sin
    este endpoint la app seguía enseñando el mismo setup sin el aviso que sí
    llegó por Telegram — ver bounce_catalyst_check.py.
    """
    data = _load_json(DOCS / 'bounce_catalyst_flags.json')
    return jsonify(data or {'generated_at': None, 'flags': {}})


def _get_user_artifact_for_request(kind: str) -> dict | None:
    """Si el request trae JWT válido y hay artefacto fresco en Supabase para ese
    user, devuelve su payload. Si no, None (caller cae a JSON estático).
    """
    token = request.headers.get('Authorization', '').replace('Bearer ', '').strip()
    if not token:
        return None
    user_id = _extract_jwt_sub(token)
    if not user_id:
        return None
    try:
        from portfolio_artifacts import read_artifact
        art = read_artifact(user_id, kind)
        if art and isinstance(art.get('payload'), dict):
            payload = dict(art['payload'])
            payload['_source'] = art.get('source', 'pipeline')
            payload['_updated_at'] = art.get('updated_at')
            return payload
    except Exception:
        return None
    return None


@app.route('/api/portfolio-strategies')
def portfolio_strategies():
    """Plan de trading IA por posición. Prefiere Supabase per-user, fallback al JSON estático."""
    user_payload = _get_user_artifact_for_request('portfolio_strategies')
    if user_payload:
        return jsonify(user_payload)
    data = _load_json(DOCS / 'portfolio_strategies.json')
    if data:
        return jsonify(data)
    return jsonify({'count': 0, 'strategies': {}})


@app.route('/api/portfolio-strategies/<ticker>')
def portfolio_strategy_one(ticker: str):
    ticker = (ticker or '').upper().strip()
    user_payload = _get_user_artifact_for_request('portfolio_strategies')
    data = user_payload or _load_json(DOCS / 'portfolio_strategies.json') or {}
    strategies = data.get('strategies') or {}
    s = strategies.get(ticker)
    if not s:
        return jsonify({'error': 'Not found'}), 404
    return jsonify(s)


@app.route('/api/earnings-options')
def earnings_options():
    """Snapshot de opciones pre-earnings (straddle, skew, beat history)."""
    user_payload = _get_user_artifact_for_request('earnings_options')
    if user_payload:
        return jsonify(user_payload)
    return jsonify({'count': 0, 'snapshots': {}})


@app.route('/api/portfolio/refresh', methods=['POST'])
@limiter.limit("3 per minute")
def portfolio_refresh():
    """
    Recompute on-demand de los artefactos del usuario que llama.
    Auth requerida (JWT). Tarda 30-90s. Idempotente.

    Genera para el caller:
      - portfolio_strategies (vía Groq, ~10-30s)
      - earnings_theses     (vía Groq, ~5-20s)
      - earnings_options    (sin LLM, yfinance only, ~5-15s)

    Devuelve un resumen con conteo + updated_at por artefacto.
    """
    token = request.headers.get('Authorization', '').replace('Bearer ', '').strip()
    if not token:
        return jsonify({'error': 'Auth required'}), 401
    user_id = _extract_jwt_sub(token)
    if not user_id:
        return jsonify({'error': 'Invalid token'}), 401

    try:
        from portfolio_artifacts import list_user_positions
        positions = list_user_positions(user_id)
    except Exception as exc:
        _logger.exception('list_user_positions failed')
        return jsonify({'error': f'Cannot load positions: {exc}'}), 500

    if not positions:
        return jsonify({
            'user_id': user_id,
            'count_positions': 0,
            'message': 'No positions to refresh',
        }), 200

    started = time.time()
    summary: dict[str, dict] = {}

    # 1) Portfolio strategies (Groq)
    try:
        from strategy_agent import generate_strategies
        strat_out = generate_strategies(
            user_id=user_id,
            positions_override=positions,
            source='on_demand',
        )
        summary['portfolio_strategies'] = {
            'count': strat_out.get('count', 0),
            'generated_at': strat_out.get('generated_at'),
        }
    except Exception as exc:
        _logger.exception('strategy_agent failed')
        summary['portfolio_strategies'] = {'error': str(exc)[:200]}

    # 2) Earnings theses (Groq, solo si hay earnings ≤14d)
    try:
        from earnings_thesis_generator import main as run_theses
        run_theses(user_id=user_id, positions_override=positions, source='on_demand')
        summary['earnings_theses'] = {'status': 'ok'}
    except Exception as exc:
        _logger.exception('earnings_thesis_generator failed')
        summary['earnings_theses'] = {'error': str(exc)[:200]}

    # 3) Earnings options snapshot (no LLM, yfinance only)
    try:
        from earnings_options_snapshot import main as run_options
        run_options(user_id=user_id, positions_override=positions, source='on_demand')
        summary['earnings_options'] = {'status': 'ok'}
    except Exception as exc:
        _logger.exception('earnings_options_snapshot failed')
        summary['earnings_options'] = {'error': str(exc)[:200]}

    elapsed = round(time.time() - started, 1)
    return jsonify({
        'user_id': user_id,
        'count_positions': len(positions),
        'elapsed_seconds': elapsed,
        'summary': summary,
    }), 200


@app.route('/api/recurring-insiders')
def recurring_insiders():
    import json as _json
    if not DF_INSIDERS.empty:
        df = DF_INSIDERS.reset_index() if DF_INSIDERS.index.name == 'ticker' else DF_INSIDERS
        records = _json.loads(df.to_json(orient='records'))
        return jsonify({'data': records, 'count': len(records)})
    return jsonify({'data': [], 'count': 0})


@app.route('/api/position-sizing')
def position_sizing():
    if not DF_POSITIONS.empty:
        import json as _json
        df = DF_POSITIONS.reset_index() if DF_POSITIONS.index.name == 'ticker' else DF_POSITIONS
        records = _json.loads(df.to_json(orient='records'))
        return jsonify({'data': records, 'count': len(df)})
    return jsonify({'data': [], 'count': 0})


@app.route('/api/industry-groups')
def industry_groups():
    if not DF_INDUSTRIES.empty:
        import json as _json
        records = _json.loads(DF_INDUSTRIES.to_json(orient='records'))
        return jsonify({'data': records, 'count': len(records)})
    return jsonify({'data': [], 'count': 0})


@app.route('/api/correlation-matrix')
def correlation_matrix():
    """Compute 60-day return correlation matrix for top VALUE picks."""
    import yfinance as yf2
    import pandas as pd2
    from datetime import datetime as dt2, timedelta as td2

    # Load top value picks (conviction + unfiltered fallback)
    tickers = []
    for fname in ('value_conviction.csv', 'value_opportunities.csv'):
        p = DOCS / fname
        if p.exists():
            try:
                df = pd2.read_csv(p)
                if 'ticker' in df.columns and 'value_score' in df.columns:
                    top = df.nlargest(15, 'value_score')['ticker'].tolist()
                    tickers = [str(t) for t in top if str(t).strip()]
                    break
            except Exception:
                pass

    if len(tickers) < 3:
        return jsonify({'error': 'Not enough tickers for correlation', 'matrix': [], 'tickers': []}), 200

    tickers = tickers[:15]
    start = (dt2.now() - td2(days=90)).strftime('%Y-%m-%d')
    try:
        raw = yf2.download(tickers, start=start, progress=False, auto_adjust=True)
        # Flatten MultiIndex if needed
        if isinstance(raw.columns, pd2.MultiIndex):
            close = raw['Close'] if 'Close' in raw.columns.get_level_values(0) else raw.iloc[:, 0]
        else:
            close = raw[['Close']] if 'Close' in raw.columns else raw

        # Daily returns
        returns = close.pct_change().dropna()
        # Drop columns with too many NaN
        valid = [c for c in returns.columns if returns[c].notna().sum() >= 30]
        returns = returns[valid]

        corr = returns.corr().round(3)
        matrix = []
        for row_t in corr.index:
            matrix.append({col_t: corr.at[row_t, col_t] for col_t in corr.columns})

        return jsonify({
            'tickers': list(corr.index),
            'matrix': matrix,
            'days': len(returns),
            'as_of': dt2.now().strftime('%Y-%m-%d'),
        })
    except Exception as e:
        return jsonify({'error': str(e), 'matrix': [], 'tickers': []}), 200


@app.route('/api/hedge-funds')
def hedge_funds():
    """13F consensus picks from top value/quality funds (Buffett, Ackman, Klarman…)."""
    data = _load_json(DOCS / 'hedge_fund_summary.json')
    if data:
        return jsonify(data)
    return jsonify({'top_consensus': [], 'funds_scraped': [], 'holdings_count': 0})


@app.route('/api/portfolio-tracker/signals')
def portfolio_signals():
    """Individual signal rows for the portfolio tracker."""
    csv_path = DOCS / 'portfolio_tracker' / 'recommendations.csv'
    if csv_path.exists():
        df = _load_csv(csv_path)
        if not df.empty:
            import json as _json
            df2 = df.reset_index() if df.index.name == 'ticker' else df
            records = _json.loads(df2.to_json(orient='records'))
            return jsonify({'data': records, 'count': len(records)})
    return jsonify({'data': [], 'count': 0})


@app.route('/api/download/<dataset>')
def download_csv(dataset: str):
    """Serve a CSV file for download by dataset name."""
    ALLOWED: dict[str, str] = {
        'value-us':         'value_opportunities.csv',
        'value-eu':         'european_value_opportunities.csv',
        'value-global':     'global_value_opportunities.csv',
        'value-us-full':    'value_conviction.csv',
        'value-eu-full':    'european_value_conviction.csv',
        'mean-reversion':   'mean_reversion_opportunities.csv',
        'bounce-broad':     'bounce_setups_broad.csv',
        'insiders':         'recurring_insiders.csv',
        'insiders-eu':      'eu_recurring_insiders.csv',
        'options-flow':     'options_flow.csv',
        'momentum':         'momentum_opportunities.csv',
        'fundamental':      'fundamental_scores.csv',
        'fundamental-eu':   'european_fundamental_scores.csv',
    }
    filename = ALLOWED.get(dataset)
    if not filename:
        return jsonify({'error': 'Dataset not found'}), 404
    filepath = DOCS / filename
    if not filepath.exists():
        return jsonify({'error': 'File not available yet'}), 404
    from flask import send_file
    return send_file(str(filepath), mimetype='text/csv',
                     as_attachment=True, download_name=filename)


@app.route('/api/portfolio-tracker')
def portfolio_tracker():
    data = _load_json(DOCS / 'portfolio_tracker' / 'summary.json')
    return jsonify(data if data else {"error": "No portfolio data available"})


@app.route('/api/portfolio-tracker/calibration')
def portfolio_calibration():
    data = _load_json(DOCS / 'portfolio_tracker' / 'calibration.json')
    return jsonify(data if data else {"error": "No calibration data yet"})


@app.route('/api/portfolio-tracker/timeseries')
def portfolio_timeseries():
    """Temporal breakdown of signals: by week, month, quarter, weekday."""
    import json as _json
    csv_path = DOCS / 'portfolio_tracker' / 'recommendations.csv'
    if not csv_path.exists():
        return jsonify({'error': 'No data yet'}), 404

    df = _load_csv(csv_path)
    if df.empty:
        return jsonify({'error': 'Empty data'}), 404

    completed = df[df['status'] == 'COMPLETED'].copy()
    if completed.empty:
        return jsonify({'error': 'No completed signals yet'}), 404

    completed['signal_date'] = pd.to_datetime(completed['signal_date'], errors='coerce')
    completed = completed.dropna(subset=['signal_date'])
    completed['week']    = completed['signal_date'].dt.to_period('W').apply(lambda p: str(p.start_time.date()))
    completed['month']   = completed['signal_date'].dt.to_period('M').apply(lambda p: str(p.start_time.date()))
    completed['quarter'] = completed['signal_date'].dt.to_period('Q').apply(lambda p: f"Q{p.quarter} {p.year}")
    completed['weekday'] = completed['signal_date'].dt.day_name()

    # Los horizontes vienen de horizontes.py, no escritos a mano aquí: esta app
    # no va del corto plazo y un win rate a 14 días sobre una tesis VALUE mide
    # ruido. Ver el módulo para la tabla de edge por plazo.
    from horizontes import (PRINCIPAL, SECUNDARIO, CORTO_PRINCIPAL, CORTO_SECUNDARIO,
                            es_corto_plazo, horizontes_de)

    def _serie(grp, horizonte: str):
        """(win rate %, retorno medio, serie de aciertos) a un horizonte."""
        ret = pd.to_numeric(grp.get(f'return_{horizonte}'), errors='coerce').dropna() \
            if f'return_{horizonte}' in grp.columns else pd.Series(dtype=float)
        win = grp[f'win_{horizonte}'].map({'True': True, 'False': False, True: True, False: False}).dropna() \
            if f'win_{horizonte}' in grp.columns else pd.Series(dtype=float)
        return (
            round(float(win.mean() * 100), 1) if len(win) else None,
            round(float(ret.mean()), 2) if len(ret) else None,
            win,
        )

    def _serie_contrato(grp, horizonte: str):
        """Lo mismo que `_serie`, pero para LEAPS y sobre el CONTRATO, no la acción.

        `return_{h}`/`win_{h}` miden si la EMPRESA subió — la tesis subyacente.
        Con apalancamiento ~2,5x eso no dice si la posición real (la call)
        ganó dinero, que es lo que esta ficha pregunta con solo poner
        "LEAPS" de título. `portfolio_tracker.py` ya hace esta misma
        distinción en su resumen ('subyacente' vs 'contrato'); aquí faltaba.

        Sin columna `win_*` propia para el contrato: el signo del retorno
        define la victoria, igual que en `_stats_contrato`.
        """
        col = f'option_return_{horizonte}'
        ret = pd.to_numeric(grp.get(col), errors='coerce').dropna() if col in grp.columns else pd.Series(dtype=float)
        win = (ret > 0)
        return (
            round(float(win.mean() * 100), 1) if len(win) else None,
            round(float(ret.mean()), 2) if len(ret) else None,
            win,
        )

    def _agg(group_col: str, label_col: str | None = None) -> list[dict]:
        lc = label_col or group_col
        out = []
        for key, grp in completed.groupby(lc):
            wr_p, ret_p, _ = _serie(grp, PRINCIPAL)
            wr_s, ret_s, _ = _serie(grp, SECUNDARIO)
            strat_counts = grp['strategy'].value_counts().to_dict()
            out.append({
                'label':          str(key),
                'signals':        int(len(grp)),
                'horizonte':      PRINCIPAL,
                'horizonte_2':    SECUNDARIO,
                'win_rate':       wr_p,
                'win_rate_2':     wr_s,
                'avg_return':     ret_p,
                'avg_return_2':   ret_s,
                'value_us':       int(strat_counts.get('VALUE', 0)),
                'value_eu':       int(strat_counts.get('EU_VALUE', 0)),
                'momentum':       int(strat_counts.get('MOMENTUM', 0)),
            })
        return out

    # weekday order
    weekday_order = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
    by_weekday = sorted(_agg('weekday'), key=lambda x: weekday_order.index(x['label']) if x['label'] in weekday_order else 99)

    # strategy overall comparison
    strat_rows = []
    for strat, grp in completed.groupby('strategy'):
        # Un rebote técnico se resuelve en semanas: medirlo a 90 días mezcla el
        # rebote con lo que viniera después. Cada estrategia lleva su plazo.
        h_p, h_s = horizontes_de(strat)
        # LEAPS es la excepción: lo que hay que responder no es "¿subió la
        # empresa?" sino "¿ganó dinero la posición?", y con apalancamiento
        # ~2,5x una cosa no se deduce de la otra. `return_90d`/`win_90d` son
        # del SUBYACENTE; el contrato tiene su propio `option_return_90d`.
        # Detectado el 24-sep-2026 auditando esta página: hoy la ficha de
        # LEAPS sale en blanco (ninguna señal lleva 90 días todavía) y por
        # eso no se había notado, pero en cuanto las primeras señales
        # (20-ago-2026) lleguen a esa edad, habría publicado el retorno de
        # la ACCIÓN bajo el título «LEAPS» sin decirlo.
        basis = 'contrato' if str(strat).upper() == 'LEAPS' else 'subyacente'
        serie = _serie_contrato if basis == 'contrato' else _serie
        wr_p, ret_p, win_p = serie(grp, h_p)
        wr_s, ret_s, win_s = serie(grp, h_s)
        lo_p, hi_p = _wilson_pct(win_p)
        lo_s, hi_s = _wilson_pct(win_s)
        strat_rows.append({
            'strategy':       str(strat),
            'signals':        int(len(grp)),
            'corto_plazo':    es_corto_plazo(strat),
            'horizonte':      h_p,
            'horizonte_2':    h_s,
            'win_rate':       wr_p,
            'win_rate_2':     wr_s,
            # Sin el intervalo, un 100% con 18 señales y un 42% con 801 se ven
            # igual de sólidos en pantalla, y el primero es ruido. Es la misma
            # corrección que ya lleva portfolio_tracker en su resumen.
            'ci_low':         lo_p,  'ci_high':   hi_p,
            'ci_low_2':       lo_s,  'ci_high_2': hi_s,
            'muestra':        int(len(win_p)),
            'muestra_2':      int(len(win_s)),
            'avg_return':     ret_p,
            'avg_return_2':   ret_s,
            'avg_drawdown':   round(float(pd.to_numeric(grp['max_drawdown_30d'], errors='coerce').dropna().mean()), 2),
            # 'subyacente' (por defecto) o 'contrato': qué mide win_rate/avg_return.
            # Solo LEAPS es 'contrato' hoy; el frontend lo usa para explicarlo.
            'basis':          basis,
        })

    return jsonify({
        'by_week':     sorted(_agg('week'),    key=lambda x: x['label']),
        'by_month':    sorted(_agg('month'),   key=lambda x: x['label']),
        'by_quarter':  sorted(_agg('quarter'), key=lambda x: x['label']),
        'by_weekday':  by_weekday,
        'by_strategy': strat_rows,
        'total_completed': int(len(completed)),
        'date_range': {
            'from': str(completed['signal_date'].min().date()),
            'to':   str(completed['signal_date'].max().date()),
        },
    })



def _wilson_pct(wins) -> tuple[float | None, float | None]:
    """Intervalo de Wilson al 95% de una serie booleana, en porcentaje.

    Wilson y no la normal: con n pequeño o proporciones cerca de 0 y 1 la
    aproximación normal se sale del [0,100] y da intervalos sin sentido, que
    es justo el caso que hay que comunicar bien aquí (Momentum: 100% con 18
    señales).
    """
    serie = wins.dropna() if hasattr(wins, 'dropna') else wins
    n = int(len(serie))
    if n == 0:
        return None, None
    exitos = int(serie.sum())
    z = 1.96
    p = exitos / n
    denom = 1 + z * z / n
    centro = (p + z * z / (2 * n)) / denom
    margen = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / denom
    return round(max(0.0, centro - margen) * 100, 1), round(min(1.0, centro + margen) * 100, 1)


@app.route('/api/market-regime')
def market_regime():
    us = _load_json(DOCS / 'market_regime.json')
    eu = _load_json(DOCS / 'european_market_regime.json')
    return jsonify({"us": us, "eu": eu})


# Cerebro endpoints registered via blueprint — see ticker_api_blueprints/cerebro.py
from ticker_api_blueprints.cerebro import cerebro_bp, register_cerebro_routes
register_cerebro_routes(DOCS)
app.register_blueprint(cerebro_bp)


# ── Chart analysis endpoints ───────────────────────────────────────────────────

@app.route('/api/technical-signals/raw')
def technical_signals_raw():
    """Legacy JSON format from technical_filter.py (MA + ATR + Volume)."""
    return jsonify(_load_json(DOCS / 'technical_signals.json'))


@app.route('/api/technical-signals/<ticker>')
def technical_signals_ticker(ticker):
    data = _load_json(DOCS / 'technical_signals.json')
    sig = data.get('signals', {}).get(ticker.upper())
    if not sig:
        return jsonify({'error': f'{ticker} not found'}), 404
    return jsonify(sig)


@app.route('/api/chart-signals')
def chart_signals_endpoint():
    """Claude Vision chart analysis signals from chart_analyzer.py."""
    return jsonify(_load_json(DOCS / 'chart_signals.json'))


@app.route('/api/chart-signals/<ticker>')
def chart_signals_ticker(ticker):
    data = _load_json(DOCS / 'chart_signals.json')
    sig = data.get('signals', {}).get(ticker.upper())
    if not sig:
        return jsonify({'error': f'{ticker} not found'}), 404
    return jsonify(sig)


@app.route('/api/chart-signals/<ticker>/analyze')
def chart_analyze_on_demand(ticker):
    """On-demand chart analysis for a single ticker (synchronous, slower)."""
    ticker = ticker.upper().strip()
    try:
        from chart_analyzer import generate_chart_bytes, analyze_single
        img = generate_chart_bytes(ticker)
        if not img:
            return jsonify({'error': 'chart generation failed'}), 500
        result = analyze_single(ticker, img)
        return jsonify(result)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/pattern-signals')
def pattern_signals_endpoint():
    """VCP + TA-Lib candlestick pattern signals from pattern_detector.py."""
    return jsonify(_load_json(DOCS / 'pattern_signals.json'))


@app.route('/api/pattern-signals/<ticker>')
def pattern_signals_ticker(ticker):
    data = _load_json(DOCS / 'pattern_signals.json')
    sig = data.get('signals', {}).get(ticker.upper())
    if not sig:
        return jsonify({'error': f'{ticker} not found'}), 404
    return jsonify(sig)


@app.route('/api/market-breadth')
def market_breadth():
    """Market breadth from fundamental_scores: % in uptrend, % with positive upside, etc."""
    def compute(df):
        total = len(df)
        if total == 0:
            return {'total': 0}
        result = {'total': total}
        if 'trend_template_pass' in df.columns:
            n = int(df['trend_template_pass'].sum())
            result['trend_pass'] = n
            result['trend_pass_pct'] = round(n / total * 100, 1)
        if 'rs_line_at_new_high' in df.columns:
            n = int(df['rs_line_at_new_high'].sum())
            result['rs_at_high'] = n
            result['rs_at_high_pct'] = round(n / total * 100, 1)
        if 'analyst_upside_pct' in df.columns:
            n = int((df['analyst_upside_pct'].dropna() > 0).sum())
            result['positive_upside'] = n
            result['positive_upside_pct'] = round(n / total * 100, 1)
        if 'earnings_warning' in df.columns:
            result['earnings_warnings'] = int(df['earnings_warning'].sum())
        return result

    us, eu = {}, {}
    try:
        us = compute(_load_csv(DOCS / 'fundamental_scores.csv'))
    except Exception:
        pass
    try:
        eu = compute(_load_csv(DOCS / 'european_fundamental_scores.csv'))
    except Exception:
        pass
    return jsonify({'us': us, 'eu': eu})


@app.route('/api/factor-status')
def factor_status():
    """
    Factor Status Dashboard — aggregates factor performance from daily CSVs.
    Returns current state of VALUE, QUALITY, MOMENTUM, INSIDER, SMART MONEY factors.
    Based on Fama-French + AQR framework + Piotroski + Greenblatt.
    """
    import json as _json
    from datetime import datetime as _dt
    import numpy as _np

    result = {
        'generated_at': _dt.utcnow().isoformat() + 'Z',
        'factors': {},
        'combined_score': 0,
        'factor_alignment': '',
        'recommendation': '',
    }

    scores = []

    # ── FACTOR 1: VALUE ──────────────────────────────────────────────────────
    try:
        vdf = _load_csv(DOCS / 'value_opportunities.csv')
        if not vdf.empty:
            n = len(vdf)
            avg_score = float(vdf['value_score'].mean()) if 'value_score' in vdf.columns else 0
            avg_fcf   = float(vdf['fcf_yield_pct'].dropna().mean()) if 'fcf_yield_pct' in vdf.columns else None
            avg_upside= float(vdf['analyst_upside_pct'].dropna().mean()) if 'analyst_upside_pct' in vdf.columns else None
            grade_a   = int((vdf['conviction_grade'] == 'A').sum()) if 'conviction_grade' in vdf.columns else 0
            grade_b   = int((vdf['conviction_grade'] == 'B').sum()) if 'conviction_grade' in vdf.columns else 0

            # Signal: more grade-A picks + good upside = value is finding opportunities
            val_signal = (grade_a * 10 + grade_b * 5) / max(n, 1) * 100
            val_score  = min(100, val_signal + (avg_upside or 0) * 0.5)

            if avg_upside is not None and avg_upside >= 25 and grade_a >= 3:
                status = 'ATTRACTIVE'
            elif avg_upside is not None and avg_upside >= 15:
                status = 'NEUTRAL'
            else:
                status = 'EXPENSIVE'

            result['factors']['value'] = {
                'status': status,
                'score': round(val_score),
                'opportunities': n,
                'grade_a': grade_a,
                'grade_b': grade_b,
                'avg_upside_pct': round(avg_upside, 1) if avg_upside is not None else None,
                'avg_fcf_yield': round(avg_fcf, 1) if avg_fcf is not None else None,
                'interpretation': (
                    'El universo VALUE presenta múltiples picks de alta convicción con upside atractivo.'
                    if status == 'ATTRACTIVE' else
                    'Oportunidades VALUE moderadas. Ser selectivo.' if status == 'NEUTRAL' else
                    'Mercado caro según analistas. Pocos picks con margen de seguridad.'
                ),
                'academic_edge': '+4–6% anual sobre el mercado (Fama-French, décadas de datos)',
            }
            scores.append(val_score)
    except Exception as e:
        result['factors']['value'] = {'status': 'N/A', 'score': 0, 'error': str(e)}

    # ── FACTOR 2: QUALITY (Piotroski F-Score) ──────────────────────────────
    try:
        fdf = _load_csv(DOCS / 'fundamental_scores.csv')
        if not fdf.empty and 'piotroski_score' in fdf.columns:
            ps = fdf['piotroski_score'].dropna()
            if len(ps) > 0:
                avg_f    = float(ps.mean())
                pct_strong = float((ps >= 8).sum() / len(ps) * 100)
                pct_weak   = float((ps <= 2).sum() / len(ps) * 100)
                avg_roic = float(fdf['roic_greenblatt'].dropna().mean()) if 'roic_greenblatt' in fdf.columns else None

                qual_score = min(100, avg_f / 9 * 60 + pct_strong * 0.8 - pct_weak * 1.2)

                if avg_f >= 7 and pct_strong >= 20:
                    status = 'STRONG'
                elif avg_f >= 5:
                    status = 'MIXED'
                else:
                    status = 'WEAK'

                result['factors']['quality'] = {
                    'status': status,
                    'score': round(qual_score),
                    'avg_piotroski': round(avg_f, 1),
                    'pct_strong': round(pct_strong, 1),
                    'pct_weak': round(pct_weak, 1),
                    'avg_roic_pct': round(avg_roic, 1) if avg_roic is not None else None,
                    'interpretation': (
                        f'Universo de alta calidad: {pct_strong:.0f}% de empresas con F-Score ≥8. Señal de compra.'
                        if status == 'STRONG' else
                        f'Calidad mixta en el universo. F-Score medio {avg_f:.1f}/9. Ser selectivo.'
                        if status == 'MIXED' else
                        f'Alto % de value traps ({pct_weak:.0f}% con F≤2). Máxima cautela.'
                    ),
                    'academic_edge': '+13.4% anual F≥8 vs mercado (Equities Lab, 20 años)',
                }
                scores.append(qual_score)
    except Exception as e:
        result['factors']['quality'] = {'status': 'N/A', 'score': 0, 'error': str(e)}

    # ── FACTOR 3: MOMENTUM ──────────────────────────────────────────────────
    try:
        mdf = _load_csv(DOCS / 'momentum_opportunities.csv')
        regime_us = _load_json(DOCS / 'market_regime.json') or {}
        n_mom = len(mdf) if not mdf.empty else 0
        regime_name = regime_us.get('market_regime', regime_us.get('regime', 'UNKNOWN'))
        avg_mom = float(mdf['momentum_score'].mean()) if not mdf.empty and 'momentum_score' in mdf.columns else 0

        if n_mom >= 10 and 'UP' in str(regime_name).upper():
            status = 'BULL'
            mom_score = min(100, 50 + n_mom * 2 + avg_mom * 0.3)
        elif n_mom >= 3:
            status = 'MIXED'
            mom_score = min(80, 30 + n_mom * 3)
        else:
            status = 'BEAR'
            mom_score = max(0, n_mom * 5)

        result['factors']['momentum'] = {
            'status': status,
            'score': round(mom_score),
            'opportunities': n_mom,
            'avg_score': round(avg_mom, 1),
            'market_regime': regime_name,
            'interpretation': (
                f'Momentum fuerte: {n_mom} setups VCP activos. Régimen {regime_name}.'
                if status == 'BULL' else
                f'Momentum mixto: {n_mom} setups. Mercado en transición.'
                if status == 'MIXED' else
                f'Sin setups momentum válidos. Mercado sin tendencia o en corrección.'
            ),
            'academic_edge': '+4–8% anual (presente en 40+ mercados, Jegadeesh & Titman)',
        }
        scores.append(mom_score)
    except Exception as e:
        result['factors']['momentum'] = {'status': 'N/A', 'score': 0, 'error': str(e)}

    # ── FACTOR 4: INSIDER / SMART MONEY ────────────────────────────────────
    try:
        idf = _load_csv(DOCS / 'recurring_insiders.csv')
        n_ins = len(idf) if not idf.empty else 0
        cluster = 0
        if not idf.empty and 'unique_insiders' in idf.columns:
            cluster = int((idf['unique_insiders'] >= 2).sum())
        high_conf = 0
        if not idf.empty and 'confidence_score' in idf.columns:
            high_conf = int((idf['confidence_score'] >= 70).sum())

        if n_ins >= 5 and cluster >= 2:
            status = 'BULLISH'
            ins_score = min(100, 50 + n_ins * 3 + cluster * 5)
        elif n_ins >= 2:
            status = 'NEUTRAL'
            ins_score = min(70, 30 + n_ins * 5)
        else:
            status = 'QUIET'
            ins_score = 20

        result['factors']['insider'] = {
            'status': status,
            'score': round(ins_score),
            'active_signals': n_ins,
            'cluster_buying': cluster,
            'high_confidence': high_conf,
            'interpretation': (
                f'Señal de insiders potente: {cluster} cluster buys (múltiples directivos). Alta información material.'
                if status == 'BULLISH' else
                f'{n_ins} insiders activos. Señal moderada — monitorear si escala.'
                if status == 'NEUTRAL' else
                'Sin actividad insider significativa. Esperar señales antes de actuar.'
            ),
            'academic_edge': '+6–10.2% anual con cluster buying (Lakonishok & Lee, revisión 2022)',
        }
        scores.append(ins_score)
    except Exception as e:
        result['factors']['insider'] = {'status': 'N/A', 'score': 0, 'error': str(e)}

    # ── FACTOR 5: SMART MONEY (Hedge Fund 13F) ──────────────────────────────
    try:
        hf_data = _load_json(DOCS / 'hedge_fund_summary.json') or {}
        consensus = hf_data.get('top_consensus', [])
        n_hf    = len(consensus)
        multi   = sum(1 for r in consensus if r.get('funds_count', 0) >= 2)
        top3    = sum(1 for r in consensus if r.get('funds_count', 0) >= 3)
        funds_n = len(hf_data.get('funds_scraped', []))

        if multi >= 10:
            status = 'STRONG'
            sm_score = min(100, 50 + multi * 2 + top3 * 3)
        elif multi >= 4:
            status = 'MODERATE'
            sm_score = min(70, 30 + multi * 4)
        else:
            status = 'SPARSE'
            sm_score = 20

        result['factors']['smart_money'] = {
            'status': status,
            'score': round(sm_score),
            'total_positions': n_hf,
            'consensus_2plus': multi,
            'consensus_3plus': top3,
            'funds_tracked': funds_n,
            'as_of': hf_data.get('generated_at', ''),
            'interpretation': (
                f'Alto consenso entre mega-gestores: {multi} tickers con 2+ fondos coincidiendo.'
                if status == 'STRONG' else
                f'Consenso moderado: {multi} tickers compartidos entre varios fondos.'
                if status == 'MODERATE' else
                'Posiciones de hedge funds dispersas. Sin fuerte convergencia de ideas.'
            ),
            'academic_edge': 'Fondos 13F con alpha histórico positivo neto de fees (AQR, 2021)',
        }
        scores.append(sm_score)
    except Exception as e:
        result['factors']['smart_money'] = {'status': 'N/A', 'score': 0, 'error': str(e)}

    # ── COMBINED SCORE + RECOMMENDATION ─────────────────────────────────────
    if scores:
        combined = round(sum(scores) / len(scores))
        result['combined_score'] = combined

        green  = sum(1 for f in result['factors'].values() if f.get('status') in ('ATTRACTIVE', 'STRONG', 'BULL', 'BULLISH'))
        yellow = sum(1 for f in result['factors'].values() if f.get('status') in ('NEUTRAL', 'MIXED', 'MODERATE'))
        red    = sum(1 for f in result['factors'].values() if f.get('status') in ('EXPENSIVE', 'WEAK', 'BEAR', 'QUIET', 'SPARSE'))

        if green >= 4:
            result['factor_alignment'] = 'FULL_ALIGNMENT'
            result['recommendation'] = f'Alineación de factores excepcional ({green}/5 verdes). Condiciones ideales para entradas VALUE concentradas. Size up.'
        elif green >= 3:
            result['factor_alignment'] = 'GOOD'
            result['recommendation'] = f'{green}/5 factores favorables. Entorno constructivo — construir posiciones gradualmente.'
        elif green >= 2:
            result['factor_alignment'] = 'MIXED'
            result['recommendation'] = f'Señales mixtas ({green} verde, {yellow} neutro, {red} rojo). Entradas selectivas con position sizing conservador.'
        elif red >= 3:
            result['factor_alignment'] = 'HOSTILE'
            result['recommendation'] = f'{red}/5 factores adversos. Capital preservation mode — reducir exposición y esperar mejor setup.'
        else:
            result['factor_alignment'] = 'CAUTIOUS'
            result['recommendation'] = 'Entorno incierto. Mantener posiciones existentes pero no escalar.'

        # AQR insight: Value-Momentum correlation
        v_score = result['factors'].get('value', {}).get('score', 50)
        m_score = result['factors'].get('momentum', {}).get('score', 50)
        if abs(v_score - m_score) <= 20:
            result['value_momentum_correlation'] = 'LOW'
            result['value_momentum_note'] = 'Value y Momentum alineados — combinación óptima según AQR (máximo Sharpe ratio histórico).'
        elif v_score > m_score + 20:
            result['value_momentum_correlation'] = 'DIVERGENT_VALUE_LEADS'
            result['value_momentum_note'] = 'Value supera a Momentum — típico en mercados de recuperación. Históricamente precede rebote del factor Momentum.'
        else:
            result['value_momentum_correlation'] = 'DIVERGENT_MOMENTUM_LEADS'
            result['value_momentum_note'] = 'Momentum supera a Value — mercado en tendencia. Añadir filtro momentum a picks VALUE.'

    return jsonify(result)


# AI narrative insights endpoints — see ticker_api_blueprints/insights.py
from ticker_api_blueprints.insights import insights_bp, register_insight_routes
register_insight_routes(DOCS)
app.register_blueprint(insights_bp)


# /api/analyze-ai/<ticker> se retiró el 14-sep-2026 junto con la página de
# búsqueda: era su único consumidor. Llamaba a Claude en CADA petición sin pasar
# por el contador del presupuesto que sí se commitea, así que gastaba sin
# contarse ni limitarse. Esta app es una lista de ideas ya filtradas, no un
# buscador al que preguntarle por cualquier acción.


@app.route('/api/macro-radar')
def macro_radar():
    data = _load_json(DOCS / 'macro_radar.json')
    if not data:
        return jsonify({"error": "No macro radar data available"}), 404
    return jsonify(data)


@app.route('/api/macro-stress')
def macro_stress():
    data = _load_json(DOCS / 'macro_stress.json')
    if not data:
        return jsonify({"error": "No macro stress data available"}), 404
    return jsonify(data)


@app.route('/api/macro-stress/<market>')
def macro_stress_market(market):
    data = _load_json(DOCS / 'macro_stress.json')
    if not data:
        return jsonify({"error": "No macro stress data available"}), 404
    entry = (data.get('markets') or {}).get(market)
    if not entry:
        return jsonify({"error": f"Unknown market: {market}"}), 404
    return jsonify({
        "generated_at": data.get("generated_at"),
        "market_id": market,
        **entry,
    })


@app.route('/api/analyst-revisions')
def analyst_revisions():
    """Latest analyst revision deltas for all tracked tickers."""
    df = _load_csv(DOCS / 'analyst_revisions.csv')
    if df is None:
        return jsonify({"revisions": [], "as_of": None}), 200
    df = df.reset_index() if 'ticker' not in df.columns else df
    rows = df.replace({pd.NA: None}).where(pd.notna(df), None).to_dict(orient='records')
    for r in rows:
        for k, v in list(r.items()):
            if isinstance(v, float) and pd.isna(v):
                r[k] = None
    history_file = DOCS / 'analyst_revisions_history.json'
    as_of = None
    if history_file.exists():
        try:
            as_of = datetime.fromtimestamp(history_file.stat().st_mtime).isoformat()
        except Exception:
            as_of = None
    return jsonify({"revisions": rows, "as_of": as_of, "total": len(rows)})


@app.route('/api/analyst-revisions/<ticker>')
def analyst_revisions_ticker(ticker):
    """Full history + latest deltas for one ticker."""
    ticker_u = ticker.upper()
    history_file = DOCS / 'analyst_revisions_history.json'
    history = _load_json(history_file) or {}
    snaps = history.get(ticker_u, [])
    df = _load_csv(DOCS / 'analyst_revisions.csv')
    latest = None
    if df is not None:
        df = df.reset_index() if 'ticker' not in df.columns else df
        match = df[df['ticker'] == ticker_u]
        if not match.empty:
            latest = match.iloc[0].where(pd.notna(match.iloc[0]), None).to_dict()
    return jsonify({
        "ticker": ticker_u,
        "history": snaps,
        "latest": latest,
    })


@app.route('/api/entry-verdicts')
def entry_verdicts():
    """Entry verdict (ENTRY/WAIT/AVOID) for every ticker in active opportunity lists."""
    df = _load_csv(DOCS / 'entry_verdicts.csv')
    if df is None:
        return jsonify({"verdicts": [], "as_of": None, "total": 0}), 200
    df = df.reset_index() if 'ticker' not in df.columns else df
    rows = df.where(pd.notna(df), None).to_dict(orient='records')
    for r in rows:
        for k, v in list(r.items()):
            if isinstance(v, float) and pd.isna(v):
                r[k] = None
    src = DOCS / 'entry_verdicts.csv'
    as_of = None
    if src.exists():
        try:
            as_of = datetime.fromtimestamp(src.stat().st_mtime).isoformat()
        except Exception:
            as_of = None
    return jsonify({"verdicts": rows, "as_of": as_of, "total": len(rows)})


@app.route('/api/entry-verdicts/<ticker>')
def entry_verdict_ticker(ticker):
    """Entry verdict for a single ticker."""
    ticker_u = ticker.upper()
    df = _load_csv(DOCS / 'entry_verdicts.csv')
    if df is None:
        return jsonify({"ticker": ticker_u, "verdict": None}), 200
    df = df.reset_index() if 'ticker' not in df.columns else df
    match = df[df['ticker'] == ticker_u]
    if match.empty:
        return jsonify({"ticker": ticker_u, "verdict": None}), 200
    row = match.iloc[0].where(pd.notna(match.iloc[0]), None).to_dict()
    return jsonify({"ticker": ticker_u, **row})


@app.route('/api/macro-countries')
def macro_countries():
    data = _load_json(DOCS / 'macro_country_analysis.json')
    if not data:
        return jsonify({"error": "No macro country data available"}), 404
    return jsonify(data)


@app.route('/api/macro-radar/history')
def macro_radar_history():
    """Return 60-day time series of composite_score + regime for charting."""
    import glob as glob_mod
    history_dir = DOCS / 'history'
    pattern = str(history_dir / '*' / 'macro_radar.json')
    files = sorted(glob_mod.glob(pattern))  # sorted by date (dirname)
    points = []
    for fpath in files[-60:]:  # last 60 days max
        d = _load_json(fpath)
        if d and 'composite_score' in d:
            points.append({
                'date': d.get('date', ''),
                'composite_score': d.get('composite_score'),
                'composite_pct': d.get('composite_pct'),
                'regime': d.get('regime', {}).get('name', ''),
                'regime_color': d.get('regime', {}).get('color', ''),
            })
    # Also include today's (not yet in history)
    today = _load_json(DOCS / 'macro_radar.json')
    if today and 'composite_score' in today:
        today_date = today.get('date', '')
        if not any(p['date'] == today_date for p in points):
            points.append({
                'date': today_date,
                'composite_score': today.get('composite_score'),
                'composite_pct': today.get('composite_pct'),
                'regime': today.get('regime', {}).get('name', ''),
                'regime_color': today.get('regime', {}).get('color', ''),
            })
    return jsonify({'history': sorted(points, key=lambda x: x['date'])})


@app.route('/api/economic-calendar')
def economic_calendar_api():
    """Return upcoming macro events (Fed, CPI, NFP) from economic_calendar.json."""
    from datetime import datetime as dt2
    data = _load_json(DOCS / 'economic_calendar.json')
    if not data:
        return jsonify({'events': []}), 200
    today = dt2.now().strftime('%Y-%m-%d')
    upcoming = [e for e in data.get('events', []) if e.get('date', '') >= today]
    return jsonify({'events': upcoming, 'total': len(upcoming)})


@app.route('/api/score-history/<ticker>', methods=['GET'])
def score_history(ticker):
    """Return VALUE score history for a ticker across all daily snapshots."""
    ticker = ticker.upper().strip()
    history_dir = DOCS / 'history'
    results = []
    if history_dir.exists():
        for date_dir in sorted(history_dir.iterdir()):
            if not date_dir.is_dir():
                continue
            csv_path = date_dir / 'value_opportunities.csv'
            if not csv_path.exists():
                continue
            try:
                df_h = pd.read_csv(csv_path, usecols=lambda c: c in {'ticker', 'value_score', 'conviction_grade'})
                row = df_h[df_h['ticker'] == ticker]
                if not row.empty:
                    r = row.iloc[0]
                    results.append({
                        'date': date_dir.name,
                        'score': round(float(r['value_score']), 1),
                        'grade': str(r.get('conviction_grade', '') or '') or None,
                    })
            except Exception:
                pass
    return jsonify({'ticker': ticker, 'history': results, 'points': len(results)})


@app.route('/api/contrarian-picks')
def contrarian_picks():
    """Return contrarian discovery picks from contrarian_picks.json."""
    data = _load_json(DOCS / 'contrarian_picks.json')
    if not data:
        return jsonify({"error": "No contrarian data. Run contrarian_discovery.py"}), 404
    return jsonify(data)


@app.route('/api/score-alerts')
def score_alerts():
    """Return score drift alerts from score_alerts.json."""
    data = _load_json(DOCS / 'score_alerts.json')
    if not data:
        return jsonify({"error": "No score alerts. Run score_drift_detector.py"}), 404
    return jsonify(data)


@app.route('/api/dividend-traps')
def dividend_traps():
    """Return dividend trap analysis from dividend_traps.json."""
    data = _load_json(DOCS / 'dividend_traps.json')
    if not data:
        return jsonify({"error": "No dividend trap data. Run dividend_trap_scanner.py"}), 404
    return jsonify(data)


_div_calendar_cache: dict = {'date': '', 'data': None}

@app.route('/api/dividend-calendar')
def dividend_calendar():
    """Upcoming ex-dividend dates for quality stocks — dividend timing tool."""
    from datetime import datetime as dt2, timedelta
    import yfinance as yf
    import concurrent.futures

    today = dt2.now()
    today_str = today.strftime('%Y-%m-%d')

    # Return cache if same day
    if _div_calendar_cache['date'] == today_str and _div_calendar_cache['data']:
        return jsonify(_div_calendar_cache['data'])

    # ONLY AI-filtered VALUE opportunities (quality confirmed by IA)
    candidates: dict = {}  # ticker -> {company, sector, div_yield, fund_score, value_score, ...}

    for csv_name, source_label in [
        ('value_opportunities_filtered.csv', 'value_filtered'),
        ('european_value_opportunities_filtered.csv', 'value_filtered'),
    ]:
        df = _load_csv(DOCS / csv_name)
        if df is not None and not df.empty:
            for t in df.index:
                dy = _sf(df.loc[t].get('dividend_yield_pct'))
                if dy and dy > 0:
                    candidates[t] = {
                        'company': _notna_str(df.loc[t], 'company_name', t),
                        'sector': _notna_str(df.loc[t], 'sector', ''),
                        'dividend_yield': dy,
                        'fundamental_score': _sf(df.loc[t].get('fundamental_score')),
                        'value_score': _sf(df.loc[t].get('value_score')),
                        'conviction_grade': _notna_str(df.loc[t], 'conviction_grade', ''),
                        'ai_verdict': _notna_str(df.loc[t], 'ai_verdict', ''),
                        'ai_confidence': _notna_str(df.loc[t], 'ai_confidence', ''),
                        'source': source_label,
                    }

    if not candidates:
        _div_calendar_cache['date'] = today_str
        _div_calendar_cache['data'] = {'events': [], 'total': 0, 'as_of': today_str}
        return jsonify(_div_calendar_cache['data'])

    # Fetch ex-dividend dates from yfinance (parallel, max 60 tickers)
    tickers_to_check = list(candidates.keys())[:60]
    events = []

    def _get_exdiv(ticker):
        try:
            t_obj = yf.Ticker(ticker)
            cal = t_obj.calendar
            if not cal:
                return None
            exdiv = cal.get('Ex-Dividend Date')
            div_date = cal.get('Dividend Date')
            if not exdiv:
                return None
            # Convert to string
            exdiv_str = str(exdiv)
            if exdiv_str < today_str:
                return None  # past date
            # Check if within 45 days
            from datetime import date
            if hasattr(exdiv, 'year'):
                days_to = (exdiv - today.date()).days
            else:
                days_to = (dt2.strptime(exdiv_str, '%Y-%m-%d').date() - today.date()).days
            if days_to > 45 or days_to < 0:
                return None
            info = t_obj.info
            # lastDividendValue viene en libras aunque el precio cotice en
            # peniques (GBp) — mismo ×100 de subunidad de currency_normalizer.
            info, _fx_meta_div = normalize_info(info, ticker)
            last_div_value = info.get('lastDividendValue')
            price = info.get('currentPrice') or info.get('previousClose')
            return {
                'ticker': ticker,
                'ex_dividend_date': exdiv_str,
                'payment_date': str(div_date) if div_date else None,
                'days_to_exdiv': days_to,
                'dividend_per_share': round(last_div_value, 4) if last_div_value else None,
                'current_price': round(price, 2) if price else None,
                'capture_yield_pct': round((last_div_value / price) * 100, 2) if last_div_value and price and price > 0 else None,
            }
        except Exception:
            return None

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
        futures = {executor.submit(_get_exdiv, t): t for t in tickers_to_check}
        for future in concurrent.futures.as_completed(futures):
            ticker = futures[future]
            result = future.result()
            if result:
                c = candidates[ticker]
                result.update({
                    'company': c['company'],
                    'sector': c['sector'],
                    'dividend_yield_annual': c['dividend_yield'],
                    'fundamental_score': c['fundamental_score'],
                    'value_score': c['value_score'],
                    'conviction_grade': c['conviction_grade'],
                    'ai_verdict': c.get('ai_verdict', ''),
                    'ai_confidence': c.get('ai_confidence', ''),
                    'source': c['source'],
                })
                events.append(result)

    events.sort(key=lambda x: x['days_to_exdiv'])

    result_data = {
        'events': events,
        'total': len(events),
        'tickers_scanned': len(tickers_to_check),
        'as_of': today_str,
    }
    _div_calendar_cache['date'] = today_str
    _div_calendar_cache['data'] = result_data
    return jsonify(result_data)


_PORTFOLIO_EARNINGS_CACHE: dict = {}
_PORTFOLIO_EARNINGS_TTL_S = 6 * 3600
_EARNINGS_SIGNAL_CACHE: dict = {}
_EARNINGS_SIGNAL_TTL_S = 12 * 3600
_SEARCH_ENRICH_CACHE: dict = {}
_SEARCH_ENRICH_TTL_S = 6 * 3600


# _clamp, _truthy, _safe_int, _first_value, _pct_from_ratio, _extract_jwt_sub
# imported from ticker_api_helpers


def _fetch_portfolio_tickers(user_id: str) -> list[str]:
    supabase_url = (os.environ.get('SUPABASE_URL') or SUPABASE_URL or '').rstrip('/')
    service_key = os.environ.get('SUPABASE_SERVICE_ROLE_KEY', '')
    if not supabase_url or not service_key or not user_id:
        return []
    import requests as _rq
    url = f"{supabase_url}/rest/v1/personal_portfolio_positions?select=ticker&user_id=eq.{user_id}"
    try:
        r = _rq.get(url, headers={
            'apikey': service_key,
            **bearer(service_key),
            'Content-Type': 'application/json',
        }, timeout=8)
        if r.status_code != 200:
            return []
        rows = r.json()
        seen: set[str] = set()
        out: list[str] = []
        for row in rows:
            t = (row.get('ticker') or '').strip().upper()
            if t and t not in seen:
                seen.add(t)
                out.append(t)
        return out
    except Exception:
        return []


def _live_fetch_earnings_for_tickers(tickers: list[str]) -> list[dict]:
    if not tickers:
        return []
    from datetime import datetime as _dt, date as _date
    import yfinance as _yf
    today = _dt.now().date()
    out: list[dict] = []
    for t in tickers:
        try:
            cal = _yf.Ticker(t).calendar
            edate = None
            if isinstance(cal, dict):
                raw = cal.get('Earnings Date')
                if isinstance(raw, list) and raw:
                    futures = [d for d in raw if isinstance(d, _date) and d >= today]
                    edate = min(futures) if futures else None
            if not edate:
                continue
            info = {}
            try:
                info = _yf.Ticker(t).info or {}
            except Exception:
                info = {}
            days = (edate - today).days
            out.append({
                'ticker': t,
                'company': str(info.get('longName') or info.get('shortName') or t),
                'sector': str(info.get('sector') or ''),
                'earnings_date': edate.strftime('%Y-%m-%d'),
                'days_to_earnings': float(days),
                'earnings_warning': bool(days <= 7),
                'earnings_catalyst': False,
                'fundamental_score': None,
                'current_price': _sf(info.get('currentPrice') or info.get('previousClose')),
                'analyst_upside_pct': None,
                'portfolio_only_fetch': True,
            })
        except Exception:
            continue
    return out


def _load_earnings_theses_index() -> dict[str, dict]:
    data = _get_user_artifact_for_request('earnings_theses')
    if not isinstance(data, dict):
        return {}
    theses = data.get('theses') or {}
    return theses if isinstance(theses, dict) else {}


def _earnings_history_stats(tk) -> tuple[float | None, float | None, int]:
    try:
        hist = tk.earnings_history
    except Exception:
        hist = None
    return _earnings_history_stats_from_df(hist)


# _earnings_estimate_avg, _score_contribution, _earnings_history_stats_from_df imported from ticker_api_helpers


def _reaccion_historica(tk) -> dict | None:
    try:
        return _reaccion_a_resultados(
            tk.get_earnings_dates(limit=20).index,
            tk.history(period='5y', auto_adjust=False))
    except Exception:
        return None


def _build_earnings_expectation_snapshot(ticker: str, base_row: dict | None = None, thesis: dict | None = None) -> dict:
    cache_key = ticker.upper().strip()
    now_ts = time.time()
    cache_entry = _EARNINGS_SIGNAL_CACHE.get(cache_key)
    if cache_entry and (now_ts - cache_entry['ts'] < _EARNINGS_SIGNAL_TTL_S):
        return dict(cache_entry['data'])

    import yfinance as _yf

    tk = _yf.Ticker(cache_key)
    try:
        info = tk.info or {}
    except Exception:
        info = {}

    # GBp (peniques) vs GBP — mismo bug ya arreglado en earnings_thesis_generator.py
    # y en _build_search_live_snapshot. thesis['expected_eps'] ya viene normalizado
    # si procede de earnings_thesis_generator.py; el resto de fuentes de aquí no.
    info, _fx_meta = normalize_info(info, cache_key)

    base_row = base_row or {}
    thesis = thesis or {}

    consensus_eps = _sf(thesis.get('expected_eps')) or _sf(info.get('epsForward') or info.get('forwardEps'))
    consensus_revenue_millions = _sf(thesis.get('expected_revenue_millions'))
    implied_move_pct = _sf(thesis.get('implied_move_pct'))

    try:
        eps_est = _earnings_estimate_avg(getattr(tk, 'earnings_estimate', None))
        if eps_est is not None:
            # tk.earnings_estimate es una llamada de yfinance aparte de `info`,
            # normalize_info() no la toca.
            consensus_eps = eps_est * _fx_meta.get('fx_to_price', 1.0)
    except Exception:
        pass

    try:
        rev_est = _earnings_estimate_avg(getattr(tk, 'revenue_estimate', None))
        if rev_est is not None:
            consensus_revenue_millions = round(rev_est / 1_000_000.0, 1)
    except Exception:
        pass

    beat_rate, avg_surprise_pct, history_quarters = _earnings_history_stats(tk)
    if beat_rate is None:
        beat_rate = _sf(thesis.get('beat_rate_last_4q'))

    analyst_count = _sf(base_row.get('analyst_count')) or _sf(info.get('numberOfAnalystOpinions'))
    analyst_revision_momentum = _sf(base_row.get('analyst_revision_momentum'))
    earnings_quality_score = _sf(base_row.get('earnings_quality_score'))
    eps_growth_yoy = _sf(base_row.get('eps_growth_yoy'))
    analyst_recommendation = str(base_row.get('analyst_recommendation') or info.get('recommendationKey') or '').strip().lower() or None
    eps_accelerating = _truthy(base_row.get('eps_accelerating'))

    raw_probability = 50.0
    drivers: list[dict] = []
    signal_count = 0

    if beat_rate is not None:
        signal_count += 1
        delta = (beat_rate - 0.5) * 26.0
        raw_probability += delta
        _score_contribution(delta, f"Historial beat 4Q: {beat_rate * 100:.0f}%", drivers)

    if avg_surprise_pct is not None:
        signal_count += 1
        delta = _clamp(avg_surprise_pct * 1.15, -10.0, 10.0) or 0.0
        raw_probability += delta
        _score_contribution(delta, f"Surprise medio 4Q: {avg_surprise_pct:+.1f}%", drivers)

    if analyst_revision_momentum is not None:
        signal_count += 1
        delta = _clamp(analyst_revision_momentum / 4.0, -10.0, 10.0) or 0.0
        raw_probability += delta
        _score_contribution(delta, f"Revisiones analistas: {analyst_revision_momentum:+.1f}", drivers)

    if earnings_quality_score is not None:
        signal_count += 1
        delta = _clamp((earnings_quality_score - 50.0) * 0.16, -8.0, 8.0) or 0.0
        raw_probability += delta
        _score_contribution(delta, f"Calidad earnings: {earnings_quality_score:.0f}/100", drivers)

    if eps_growth_yoy is not None:
        signal_count += 1
        delta = _clamp(eps_growth_yoy / 10.0, -7.0, 7.0) or 0.0
        raw_probability += delta
        _score_contribution(delta, f"Crecimiento EPS YoY: {eps_growth_yoy:+.1f}%", drivers)

    if eps_accelerating:
        signal_count += 1
        raw_probability += 4.0
        _score_contribution(4.0, "EPS acelerando", drivers)

    if analyst_recommendation:
        signal_count += 1
        rec_map = {
            'strong_buy': 6.0,
            'buy': 3.0,
            'hold': -1.0,
            'underperform': -4.0,
            'sell': -6.0,
        }
        rec_weight = 1.0 if (analyst_count or 0) >= 8 else 0.6
        delta = rec_map.get(analyst_recommendation, 0.0) * rec_weight
        raw_probability += delta
        _score_contribution(delta, f"Consenso analistas: {analyst_recommendation}", drivers)

    confidence = 20
    if consensus_eps is not None:
        confidence += 20
    if consensus_revenue_millions is not None:
        confidence += 10
    if history_quarters >= 3:
        confidence += 20
    if analyst_revision_momentum is not None:
        confidence += 12
    if analyst_count is not None:
        confidence += 8 if analyst_count >= 5 else 4
    if earnings_quality_score is not None:
        confidence += 10
    if eps_growth_yoy is not None:
        confidence += 5
    if analyst_recommendation:
        confidence += 5
    confidence = int(_clamp(float(confidence), 20.0, 95.0) or 20.0)

    shrink = 0.35 + (confidence / 100.0) * 0.65
    beat_probability = 50.0 + (raw_probability - 50.0) * shrink
    beat_probability = int(round(_clamp(beat_probability, 18.0, 82.0) or 50.0))

    drivers.sort(key=lambda item: abs(item['impact']), reverse=True)

    result = {
        'consensus_eps': consensus_eps,
        'consensus_revenue_millions': consensus_revenue_millions,
        'beat_rate_last_4q': beat_rate,
        'avg_surprise_pct_last_4q': avg_surprise_pct,
        'history_quarters': history_quarters or None,
        'beat_probability': beat_probability,
        'beat_confidence': confidence,
        'beat_drivers': [item['signal'] for item in drivers[:3]],
        'analyst_count': int(analyst_count) if analyst_count is not None else None,
        'analyst_recommendation': analyst_recommendation,
        'analyst_revision_momentum': analyst_revision_momentum,
        'earnings_quality_score': earnings_quality_score,
        'eps_growth_yoy': eps_growth_yoy,
        'eps_accelerating': eps_accelerating or None,
        'implied_move_pct': implied_move_pct,
        'earnings_reaction': _reaccion_historica(tk),
    }
    _EARNINGS_SIGNAL_CACHE[cache_key] = {'ts': now_ts, 'data': result}
    return dict(result)


def _load_tikr_earnings_index() -> dict[str, dict]:
    data = _load_json(DOCS / 'tikr_earnings_data.json')
    if not isinstance(data, dict):
        return {}
    rows = data.get('data') or {}
    return rows if isinstance(rows, dict) else {}


def _get_next_earnings_from_calendar(tk):
    from datetime import date as _date

    today = datetime.now().date()
    try:
        cal = tk.calendar
    except Exception:
        cal = None

    if isinstance(cal, dict):
        raw = cal.get('Earnings Date')
        if isinstance(raw, (list, tuple)):
            dates = []
            for item in raw:
                try:
                    d = item.date() if hasattr(item, 'date') else item
                    if isinstance(d, _date) and d >= today:
                        dates.append(d)
                except Exception:
                    continue
            if dates:
                return min(dates)
        elif raw is not None:
            try:
                d = raw.date() if hasattr(raw, 'date') else raw
                if isinstance(d, _date) and d >= today:
                    return d
            except Exception:
                pass

    try:
        edf = tk.earnings_dates
        if edf is not None and not edf.empty:
            idx = edf.index
            for val in idx:
                try:
                    d = val.date() if hasattr(val, 'date') else val
                    if isinstance(d, _date) and d >= today:
                        return d
                except Exception:
                    continue
    except Exception:
        pass
    return None


def _compute_fund_score_from_snapshot(snapshot: dict) -> float | None:
    sub_scores: list[float] = []

    forward_pe = _sf(snapshot.get('forward_pe'))
    if forward_pe is not None:
        if forward_pe <= 12:
            sub_scores.append(85.0)
        elif forward_pe <= 18:
            sub_scores.append(72.0)
        elif forward_pe <= 25:
            sub_scores.append(55.0)
        elif forward_pe <= 35:
            sub_scores.append(40.0)
        else:
            sub_scores.append(25.0)

    peg_ratio = _sf(snapshot.get('peg_ratio'))
    if peg_ratio is not None:
        if peg_ratio <= 1:
            sub_scores.append(82.0)
        elif peg_ratio <= 1.5:
            sub_scores.append(68.0)
        elif peg_ratio <= 2:
            sub_scores.append(52.0)
        else:
            sub_scores.append(35.0)

    fcf_yield = _sf(snapshot.get('fcf_yield'))
    if fcf_yield is not None:
        if fcf_yield >= 8:
            sub_scores.append(86.0)
        elif fcf_yield >= 5:
            sub_scores.append(72.0)
        elif fcf_yield >= 2:
            sub_scores.append(55.0)
        elif fcf_yield > 0:
            sub_scores.append(42.0)
        else:
            sub_scores.append(20.0)

    roe = _sf(snapshot.get('roe'))
    if roe is not None:
        if roe >= 0.20:
            sub_scores.append(84.0)
        elif roe >= 0.15:
            sub_scores.append(72.0)
        elif roe >= 0.08:
            sub_scores.append(58.0)
        elif roe > 0:
            sub_scores.append(45.0)
        else:
            sub_scores.append(20.0)

    revenue_growth = _sf(snapshot.get('revenue_growth'))
    if revenue_growth is not None:
        if revenue_growth >= 0.15:
            sub_scores.append(82.0)
        elif revenue_growth >= 0.08:
            sub_scores.append(70.0)
        elif revenue_growth >= 0.03:
            sub_scores.append(58.0)
        elif revenue_growth >= 0:
            sub_scores.append(45.0)
        else:
            sub_scores.append(25.0)

    debt = _sf(snapshot.get('debt_to_equity')) or _sf(snapshot.get('debt_to_equity_fund'))
    if debt is not None:
        if debt <= 0.5:
            sub_scores.append(80.0)
        elif debt <= 1.0:
            sub_scores.append(65.0)
        elif debt <= 2.0:
            sub_scores.append(48.0)
        else:
            sub_scores.append(28.0)

    current_ratio = _sf(snapshot.get('current_ratio'))
    if current_ratio is not None:
        if current_ratio >= 1.5:
            sub_scores.append(76.0)
        elif current_ratio >= 1.1:
            sub_scores.append(60.0)
        else:
            sub_scores.append(35.0)

    if not sub_scores:
        return None
    return round(sum(sub_scores) / len(sub_scores), 1)


def _build_search_live_snapshot(ticker: str) -> dict:
    cache_key = ticker.upper().strip()
    now_ts = time.time()
    cache_entry = _SEARCH_ENRICH_CACHE.get(cache_key)
    if cache_entry and (now_ts - cache_entry['ts'] < _SEARCH_ENRICH_TTL_S):
        return dict(cache_entry['data'])

    import yfinance as _yf

    snapshot = {'ticker': cache_key}
    try:
        tk = _yf.Ticker(cache_key)
    except Exception:
        _SEARCH_ENRICH_CACHE[cache_key] = {'ts': now_ts, 'data': snapshot}
        return snapshot

    info = {}
    try:
        info = tk.info or {}
    except Exception:
        info = {}

    # Buscador de tickers: precio y EPS pueden venir en escalas distintas
    # (GBp vs GBP) — ver currency_normalizer.py y el mismo bug ya arreglado
    # en earnings_thesis_generator.py.
    info, _fx_meta = normalize_info(info, cache_key)
    if not _fx_meta.get('fx_reliable', True):
        info = dict(info)
        info['freeCashflow'] = None

    fast_info = {}
    try:
        fast_info = dict(getattr(tk, 'fast_info', {}) or {})
    except Exception:
        fast_info = {}

    current_price = _first_value(
        _sf(info.get('currentPrice')),
        _sf(info.get('regularMarketPrice')),
        _sf(fast_info.get('lastPrice')),
        _sf(info.get('previousClose')),
        _sf(fast_info.get('previousClose')),
    )
    target_price = _sf(info.get('targetMeanPrice'))
    if current_price is not None and target_price is not None and current_price > 0:
        analyst_upside_pct = round((target_price - current_price) / current_price * 100.0, 1)
    else:
        analyst_upside_pct = None

    next_earnings = _get_next_earnings_from_calendar(tk)
    days_to_earnings = (next_earnings - datetime.now().date()).days if next_earnings else None

    snapshot.update({
        'company_name': _first_value(info.get('longName'), info.get('shortName'), cache_key),
        'current_price': current_price,
        'sector_name': _first_value(info.get('sector'), info.get('industry')),
        'target_price_analyst': target_price,
        'target_price_analyst_high': _sf(info.get('targetHighPrice')),
        'target_price_analyst_low': _sf(info.get('targetLowPrice')),
        'analyst_upside_pct': analyst_upside_pct,
        'analyst_recommendation': _first_value(info.get('recommendationKey')),
        'analyst_count': _safe_int(info.get('numberOfAnalystOpinions')),
        'forward_pe': _sf(info.get('forwardPE')),
        'peg_ratio': _sf(info.get('pegRatio')),
        'roe': _sf(info.get('returnOnEquity')),
        'roic_greenblatt': None,
        'ebit_ev_yield': None,
        'revenue_growth': _sf(info.get('revenueGrowth')),
        'rev_growth_yoy': _pct_from_ratio(_first_value(info.get('revenueGrowth'), info.get('revenueQuarterlyGrowth'))),
        'eps_growth_yoy': _pct_from_ratio(_first_value(info.get('earningsQuarterlyGrowth'), info.get('earningsGrowth'))),
        'eps_accelerating': None,
        'profit_margin_pct': _pct_from_ratio(info.get('profitMargins')),
        'operating_margin_pct': _pct_from_ratio(info.get('operatingMargins')),
        'current_ratio': _sf(info.get('currentRatio')),
        'debt_to_equity': _sf(info.get('debtToEquity')),
        'interest_coverage': None,
        'dividend_yield': _pct_from_ratio(info.get('dividendYield')),
        'payout_ratio': _pct_from_ratio(info.get('payoutRatio')),
        'fcf_per_share': None,
        'fcf_yield': None,
        'next_earnings': next_earnings.isoformat() if next_earnings else None,
        'days_to_earnings': days_to_earnings,
        'earnings_warning': bool(days_to_earnings is not None and days_to_earnings <= 7),
        'earnings_catalyst': bool(days_to_earnings is not None and 7 < days_to_earnings <= 21),
        'proximity_to_52w_high': None,
        'trend_template_score': None,
    })

    high_52 = _sf(_first_value(info.get('fiftyTwoWeekHigh'), fast_info.get('yearHigh')))
    if current_price is not None and high_52 is not None and high_52 > 0:
        snapshot['proximity_to_52w_high'] = round((current_price / high_52 - 1.0) * 100.0, 1)

    shares_outstanding = _sf(info.get('sharesOutstanding'))
    free_cash_flow = _sf(info.get('freeCashflow'))
    if shares_outstanding and shares_outstanding > 0 and free_cash_flow is not None:
        fcf_per_share = free_cash_flow / shares_outstanding
        snapshot['fcf_per_share'] = round(fcf_per_share, 2)
        if current_price and current_price > 0:
            snapshot['fcf_yield'] = round(fcf_per_share / current_price * 100.0, 1)

    try:
        eps_est = _earnings_estimate_avg(getattr(tk, 'earnings_estimate', None))
        if eps_est is not None:
            # tk.earnings_estimate es una llamada de yfinance aparte de `info`,
            # normalize_info() no la toca — mismo ×100 de subunidad manual que
            # earnings_thesis_generator.py.
            snapshot['consensus_eps'] = round(eps_est * _fx_meta.get('fx_to_price', 1.0), 2)
    except Exception:
        pass

    try:
        rev_est = _earnings_estimate_avg(getattr(tk, 'revenue_estimate', None))
        if rev_est is not None:
            snapshot['consensus_revenue_millions'] = round(rev_est / 1_000_000.0, 1)
    except Exception:
        pass

    try:
        snapshot.update(_build_earnings_expectation_snapshot(cache_key, snapshot, None))
    except Exception:
        pass

    _SEARCH_ENRICH_CACHE[cache_key] = {'ts': now_ts, 'data': snapshot}
    return dict(snapshot)


def _tikr_pe_ntm(ticker: str, row: dict) -> float | None:
    try:
        from owner_earnings import pe_ntm_de_ticker
        return _sf(pe_ntm_de_ticker(ticker, row))
    except Exception:
        return None


def _tikr_factores_de_divisa(ticker: str, row: dict) -> tuple:
    """(factor del BPA, factor de los ingresos) de las cuentas de TIKR al precio.

    (1.0, 1.0) si cuentas y precio van en la misma divisa; (None, None) si van en
    distintas y no hay conversión fiable, o si no se puede saber.
    """
    try:
        from owner_earnings import conversion_de_ticker, divisas_distintas
        if not divisas_distintas(ticker):
            return 1.0, 1.0
        conversion = conversion_de_ticker(ticker, row)
    except Exception:
        return None, None
    if not conversion:
        return None, None
    return conversion['factor'], conversion['fx']


def _build_tikr_search_snapshot(ticker: str) -> dict:
    row = _load_tikr_earnings_index().get(ticker.upper().strip())
    if not isinstance(row, dict):
        return {}

    price = row.get('price') or {}
    ntm = row.get('ntm') or {}
    multiples = row.get('multiples') or {}
    analyst_estimates = row.get('analyst_estimates') or {}
    forward = analyst_estimates.get('forward') or {}
    recent = analyst_estimates.get('recent') or {}
    current_year = str(analyst_estimates.get('current_year') or '')
    current_forward = forward.get(current_year) if current_year in forward else None
    revision_flag = analyst_estimates.get('revision_flag')
    earnings_summary = row.get('earnings_summary') or {}

    latest_recent_year = None
    if recent:
        try:
            latest_recent_year = str(max(int(k) for k in recent.keys()))
        except Exception:
            latest_recent_year = sorted(recent.keys())[-1]

    prev_recent = recent.get(latest_recent_year) if latest_recent_year else None
    eps_growth_yoy = None
    rev_growth_yoy = None
    if isinstance(current_forward, dict) and isinstance(prev_recent, dict):
        prev_eps = _sf(prev_recent.get('eps_norm') or prev_recent.get('eps_gaap'))
        next_eps = _sf(current_forward.get('eps_norm') or current_forward.get('eps_gaap'))
        prev_rev = _sf(prev_recent.get('revenue'))
        next_rev = _sf(current_forward.get('revenue'))
        if prev_eps not in (None, 0) and next_eps is not None:
            eps_growth_yoy = round((next_eps - prev_eps) / abs(prev_eps) * 100.0, 1)
        if prev_rev not in (None, 0) and next_rev is not None:
            rev_growth_yoy = round((next_rev - prev_rev) / abs(prev_rev) * 100.0, 1)

    # El precio es el del ADR (USD) y el BPA y los ingresos de TIKR van en la
    # divisa de la empresa y por acción ordinaria. Se pasan a la divisa y a la
    # base del precio; si no se puede con fiabilidad, no se enseñan (los múltiplos
    # y la rentabilidad por FCF son cocientes y no dependen de esto).
    factor_eps, factor_ingresos = _tikr_factores_de_divisa(ticker, row)
    consensus_eps = _sf(ntm.get('ntm_eps_consensus')) or _sf(ntm.get('ntm_eps'))
    consensus_rev = _sf(current_forward.get('revenue')) if isinstance(current_forward, dict) else None
    consensus_eps = round(consensus_eps * factor_eps, 2) if consensus_eps is not None and factor_eps else None
    consensus_rev = round(consensus_rev * factor_ingresos, 1) if consensus_rev is not None and factor_ingresos else None

    out = {
        'company_name': row.get('company_name'),
        'current_price': _sf(price.get('c')) or _sf(multiples.get('price')),
        'forward_pe': _tikr_pe_ntm(ticker, row),
        'fcf_yield': _sf(multiples.get('ntm_fcf_yield_pct')),
        'consensus_eps': consensus_eps,
        'consensus_revenue_millions': consensus_rev,
        'analyst_count': _safe_int(current_forward.get('n_analysts')) if isinstance(current_forward, dict) else None,
        'analyst_revision': None,
        'tikr_latest_earnings_date': earnings_summary.get('latest_earnings_date'),
        'tikr_latest_earnings_headline': earnings_summary.get('latest_earnings_headline'),
        'eps_growth_yoy': eps_growth_yoy,
        'rev_growth_yoy': rev_growth_yoy,
    }

    if revision_flag:
        rev = str(revision_flag).strip().lower()
        out['analyst_revision'] = 10.0 if rev in {'positive', 'up', 'raising'} else -10.0 if rev in {'negative', 'down', 'cut'} else 0.0

    return out


def _merge_analysis_with_search_enrichment(result: dict, ticker: str) -> dict:
    merged = dict(result)
    live_snapshot = _build_search_live_snapshot(ticker)
    tikr_snapshot = _build_tikr_search_snapshot(ticker)

    fields = [
        'company_name', 'current_price', 'sector_name',
        'target_price_analyst', 'target_price_analyst_high', 'target_price_analyst_low',
        'analyst_upside_pct', 'analyst_recommendation', 'analyst_count',
        'forward_pe', 'peg_ratio', 'roe', 'roic_greenblatt', 'ebit_ev_yield',
        'revenue_growth', 'rev_growth_yoy', 'eps_growth_yoy', 'eps_accelerating',
        'profit_margin_pct', 'operating_margin_pct', 'current_ratio', 'debt_to_equity',
        'interest_coverage', 'dividend_yield', 'payout_ratio', 'fcf_per_share', 'fcf_yield',
        'next_earnings', 'days_to_earnings', 'earnings_warning', 'earnings_catalyst',
        'proximity_to_52w_high', 'trend_template_score', 'consensus_eps',
        'consensus_revenue_millions', 'beat_rate_last_4q', 'beat_probability',
        'beat_confidence', 'beat_drivers', 'implied_move_pct', 'earnings_reaction', 'analyst_revision',
        'tikr_latest_earnings_headline',
    ]
    for field in fields:
        current = merged.get(field)
        if current is None or current == '' or current == []:
            merged[field] = _first_value(tikr_snapshot.get(field), live_snapshot.get(field))

    if merged.get('fund_score') is None:
        fallback_score = _compute_fund_score_from_snapshot({
            **live_snapshot,
            **tikr_snapshot,
            **merged,
        })
        if fallback_score is not None:
            merged['fund_score'] = fallback_score
            merged['fund_error'] = None

    if merged.get('current_price') is None:
        merged['current_price'] = _first_value(live_snapshot.get('current_price'), tikr_snapshot.get('current_price'))

    final_score = _sf(merged.get('final_score'))
    vcp_score = _sf(merged.get('vcp_score'))
    ml_score = _sf(merged.get('ml_score'))
    fund_score = _sf(merged.get('fund_score'))
    if final_score is None or (final_score == 0 and fund_score is not None and (vcp_score is not None or ml_score is not None)):
        available = []
        if vcp_score is not None:
            available.append(vcp_score * 0.40)
        if ml_score is not None:
            available.append(ml_score * 0.30)
        if fund_score is not None:
            available.append(fund_score * 0.30)
        if available:
            merged['base_score'] = round(sum(available), 1)
            penalty = _sf(merged.get('penalty'), 0.0) or 0.0
            if len(available) < 2:
                penalty = min(penalty, 5.0)
            merged['penalty'] = round(penalty, 1)
            merged['final_score'] = round(max(0.0, min(100.0, merged['base_score'] - merged['penalty'])), 1)
            tier_emoji, tier_label = _get_tier(merged['final_score'])
            merged['tier_emoji'] = tier_emoji
            merged['tier_label'] = tier_label

    if merged.get('source') == 'live_yfinance' and (tikr_snapshot or live_snapshot):
        merged['source_detail'] = 'live_enriched'

    return merged


@app.route('/api/earnings-calendar')
def earnings_calendar():
    """Return upcoming earnings from fundamental_scores.csv, augmented with live fetch
    for portfolio tickers missing from the curated universe."""
    from datetime import datetime as dt2
    df = _load_csv(DOCS / 'fundamental_scores.csv')
    today_str = dt2.now().strftime('%Y-%m-%d')
    rows: list[dict] = []
    curated_tickers: set[str] = set()
    thesis_index = _load_earnings_theses_index()
    if df is not None:
        df = df.reset_index()
        for _, row in df.iterrows():
            edate = str(row.get('earnings_date', '') or '')
            t = str(row.get('ticker', '')).upper()
            if t:
                curated_tickers.add(t)
            if not edate or edate in ('nan', 'NaT', 'None', ''):
                continue
            if edate < today_str:
                continue
            rows.append({
                'ticker': t,
                'company': str(row.get('company_name', '')),
                'sector': str(row.get('sector', '')),
                'earnings_date': edate,
                'days_to_earnings': _sf(row.get('days_to_earnings')),
                'earnings_warning': bool(row.get('earnings_warning', False)),
                'earnings_catalyst': bool(row.get('earnings_catalyst', False)),
                'fundamental_score': _sf(row.get('fundamental_score')),
                'current_price': _sf(row.get('current_price')),
                'analyst_upside_pct': _sf(row.get('analyst_upside_pct')),
                'analyst_count': _sf(row.get('analyst_count')),
                'analyst_recommendation': str(row.get('analyst_recommendation') or '').strip().lower() or None,
                'analyst_revision_momentum': _sf(row.get('analyst_revision_momentum')),
                'earnings_quality_score': _sf(row.get('earnings_quality_score')),
                'eps_growth_yoy': _sf(row.get('eps_growth_yoy')),
                'eps_accelerating': _truthy(row.get('eps_accelerating')),
                'portfolio_only_fetch': False,
            })

    user_id: str | None = None
    token = request.headers.get('Authorization', '').replace('Bearer ', '').strip()
    if token:
        user_id = _extract_jwt_sub(token)

    portfolio_tickers: list[str] = []
    live_rows: list[dict] = []
    if user_id:
        portfolio_tickers = _fetch_portfolio_tickers(user_id)
        missing = [t for t in portfolio_tickers if t not in curated_tickers]
        if missing:
            cache_entry = _PORTFOLIO_EARNINGS_CACHE.get(user_id)
            now_ts = time.time()
            if cache_entry and (now_ts - cache_entry['ts'] < _PORTFOLIO_EARNINGS_TTL_S) and set(cache_entry['tickers']) == set(missing):
                live_rows = cache_entry['rows']
            else:
                live_rows = _live_fetch_earnings_for_tickers(missing)
                _PORTFOLIO_EARNINGS_CACHE[user_id] = {'ts': now_ts, 'tickers': missing, 'rows': live_rows}

    rows.extend(live_rows)

    portfolio_set = {t.upper() for t in portfolio_tickers}
    for r in rows:
        r['is_portfolio'] = r['ticker'].upper() in portfolio_set
        days_to = _sf(r.get('days_to_earnings'))
        should_enrich = bool(r['is_portfolio'] or r.get('portfolio_only_fetch') or (days_to is not None and days_to <= 21))
        if should_enrich:
            thesis = thesis_index.get(r['ticker']) or thesis_index.get(r['ticker'].upper())
            try:
                r.update(_build_earnings_expectation_snapshot(r['ticker'], r, thesis))
            except Exception:
                pass

    rows.sort(key=lambda x: x['earnings_date'])
    return jsonify({'earnings': rows, 'total': len(rows), 'as_of': today_str})


@app.route('/api/earnings-theses')
def earnings_theses_all():
    data = _get_user_artifact_for_request('earnings_theses')
    if not data:
        return jsonify({'generated_at': None, 'theses': {}, 'total': 0})
    return jsonify(data)


@app.route('/api/earnings-thesis/<ticker>')
def earnings_thesis_one(ticker):
    ticker = ticker.upper().strip()
    data = _get_user_artifact_for_request('earnings_theses')
    if not data:
        return jsonify({'error': 'not_found', 'ticker': ticker}), 404
    theses = data.get('theses') or {}
    thesis = theses.get(ticker) or theses.get(ticker.upper())
    if not thesis:
        return jsonify({'error': 'not_found', 'ticker': ticker}), 404
    return jsonify({
        'ticker': ticker,
        'generated_at': data.get('generated_at'),
        'thesis': thesis,
    })


@app.route('/api/smart-portfolio', methods=['GET'])
def smart_portfolio():
    """Return AI-built smart portfolio from smart_portfolio.json."""
    data = _load_json(DOCS / 'smart_portfolio.json')
    if not data:
        return jsonify({"error": "No portfolio data. Run portfolio_builder.py"}), 404
    return jsonify(data)


@app.route('/api/backtest')
def backtest():
    """Build live backtest stats from portfolio tracker recommendations.csv."""
    import csv as _csv, statistics as _stats

    csv_path = DOCS / 'portfolio_tracker' / 'recommendations.csv'
    if not csv_path.exists():
        return jsonify({"error": "No backtest data available"})

    rows = []
    with open(csv_path, newline='', encoding='utf-8') as f:
        for r in _csv.DictReader(f):
            rows.append(r)

    if not rows:
        return jsonify({"error": "No backtest data available"})

    def _f(v):
        try: return float(v) if v not in ('', None) else None
        except: return None

    def _stats_for(returns):
        if not returns:
            return {"count": 0, "win_rate": None, "avg_return": None,
                    "median_return": None, "best": None, "worst": None}
        wins = [x for x in returns if x > 0]
        return {
            "count": len(returns),
            "win_rate": round(len(wins) / len(returns) * 100, 1),
            "avg_return": round(sum(returns) / len(returns), 2),
            "median_return": round(_stats.median(returns), 2),
            "best": round(max(returns), 2),
            "worst": round(min(returns), 2),
        }

    # Todo esto se medía a 7 días. A ese plazo el sistema no tiene ventaja
    # ninguna (29% de aciertos sobre 1692 señales) porque a una semana de una
    # tesis VALUE todavía no ha pasado nada: no era un backtest malo, era la
    # pregunta equivocada. Ver horizontes.py.
    from horizontes import PRINCIPAL, etiqueta as _etiqueta_horizonte
    col_ret = f'return_{PRINCIPAL}'

    strat: dict[str, list[float]] = {}
    score_buckets: dict[str, list[float]] = {"≥70": [], "60-69": [], "50-59": [], "<50": []}
    trades = []

    for r in rows:
        ret   = _f(r.get(col_ret))
        score = _f(r.get('value_score'))
        st    = r.get('strategy', 'VALUE')
        if ret is None:
            continue
        strat.setdefault(st, []).append(ret)
        if score is not None:
            if score >= 70:   score_buckets["≥70"].append(ret)
            elif score >= 60: score_buckets["60-69"].append(ret)
            elif score >= 50: score_buckets["50-59"].append(ret)
            else:             score_buckets["<50"].append(ret)
        trades.append({
            "ticker":          r.get('ticker'),
            "company_name":    r.get('company_name'),
            "strategy":        st,
            "signal_date":     r.get('signal_date'),
            "signal_price":    _f(r.get('signal_price')),
            "value_score":     score,
            "sector":          r.get('sector'),
            "retorno":         ret,
            "acierto":         ret > 0,
            "max_drawdown_30d": _f(r.get('max_drawdown_30d')),
        })

    todos = [t["retorno"] for t in trades]
    # Conviction slice: only value_score ≥ 55 (matches frontend default filter)
    conviccion = [t["retorno"] for t in trades if t["value_score"] is not None and t["value_score"] >= 55]
    trades_ord = sorted(trades, key=lambda x: x["retorno"], reverse=True)

    # Date range
    dates = sorted(set(r.get('signal_date','') for r in rows if r.get('signal_date')))
    market_regime = rows[0].get('market_regime', '') if rows else ''

    result = {
        "type": "live_tracker",
        "date_range": {"from": dates[0] if dates else None, "to": dates[-1] if dates else None},
        "total_signals": len(rows),
        "signals_medidas": len(trades),
        "market_context": market_regime,
        "horizonte": PRINCIPAL,
        "horizonte_label": _etiqueta_horizonte(PRINCIPAL),
        "periods": {
            PRINCIPAL: {
                "overall": _stats_for(todos),
                "conviction": _stats_for(conviccion),
                "by_strategy": {s: _stats_for(rets) for s, rets in strat.items()},
                "by_score": {bucket: _stats_for(rets) for bucket, rets in score_buckets.items()},
            }
        },
        "top_performers": trades_ord[:10],
        "worst_performers": trades_ord[-10:][::-1],
        "trades": trades_ord,
    }
    return jsonify(result)


@app.route('/api/owner-earnings/<ticker>')
def owner_earnings_endpoint(ticker):
    """Owner Earnings valuation model — precio de compra para X% retorno anual."""
    ticker = ticker.upper().strip()
    try:
        target_return = float(request.args.get('target_return', 0.15))
        ev_fcf_target = request.args.get('ev_fcf_target')
        ev_fcf_target = float(ev_fcf_target) if ev_fcf_target else None

        from owner_earnings import calculate
        result = calculate(ticker, target_return=target_return, ev_fcf_target=ev_fcf_target)
        return jsonify(result)
    except Exception as e:
        return jsonify({"ticker": ticker, "error": str(e)}), 500


@app.route('/api/owner-earnings-batch')
def owner_earnings_batch():
    """Owner Earnings para todos los tickers VALUE del universo TIKR."""
    try:
        target_return = float(request.args.get('target_return', 0.15))
        from owner_earnings import batch_calculate
        results = batch_calculate(target_return=target_return)

        sorted_results = sorted(
            [v for v in results.values() if isinstance(v, dict) and v.get('buy_price')],
            key=lambda x: x.get('upside_pct') or -999,
            reverse=True
        )

        return jsonify({
            "target_return_pct": round(target_return * 100, 1),
            "total": len(sorted_results),
            "results": sorted_results
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/owner-earnings-ai')
def owner_earnings_ai():
    """Validador IA del batch de Owner Earnings (dict keyed por ticker)."""
    data = _load_json(DOCS / 'owner_earnings_ai_validated.json')
    if not data:
        return jsonify({"error": "No data available"}), 404
    return jsonify(data)


@app.route('/api/hedge-fund-holdings')
def hedge_fund_holdings_endpoint():
    """Posiciones 13F de los fondos famosos trackeados (hedge_fund_tracker.py)."""
    return _csv_to_json_response([
        (DOCS / 'hedge_fund_holdings.csv', 'hedge_fund_tracker'),
    ])


@app.route('/api/insider-index')
def insider_index_endpoint():
    """Índice de transacciones de insiders por ticker (build_insider_index.py)."""
    data = _load_json(DOCS / 'insider_index.json')
    if not data:
        return jsonify({"error": "No data available"}), 404
    return jsonify(data)


@app.route('/api/mean-reversion-recent')
def mean_reversion_recent_endpoint():
    """Estado de señales Oversold Bounce recientes ya fuera del escaneo del día
    (mean_reversion_recent.py) — para posiciones abiertas, no para entradas nuevas."""
    data = _load_json(DOCS / 'mean_reversion_recent.json')
    if not data:
        return jsonify({"error": "No data available"}), 404
    return jsonify(data)


@app.route('/api/theses/<ticker>')
def theses(ticker):
    ticker = ticker.upper().strip()
    data = _load_json(DOCS / 'theses.json')
    if not data:
        data = _load_json(DOCS / 'investment_theses.json')
    if not data:
        return jsonify({"ticker": ticker, "thesis": None})
    # Try ticker__value, then ticker__momentum, then plain ticker
    thesis = data.get(f'{ticker}__value') or data.get(f'{ticker}__momentum') or data.get(ticker)
    return jsonify({"ticker": ticker, "thesis": thesis})


@app.route('/api/search')
def search_tickers():
    """Autocomplete: busca tickers por nombre de empresa o símbolo.
    Falls back to yfinance search if no local results found."""
    q = request.args.get('q', '').strip().lower()
    if not q:
        return jsonify({"results": []})

    results = []
    seen = set()

    def add(ticker, company_name, sector=''):
        if ticker not in seen and len(results) < 20:
            results.append({
                "ticker": ticker,
                "company_name": company_name or ticker,
                "sector": sector or '',
            })
            seen.add(ticker)

    def matches(ticker, company_name):
        if not isinstance(ticker, str):
            return False
        return q in ticker.lower() or q in (company_name or '').lower()

    # 1. Pipeline tickers (DF_5D — más completo)
    if not DF_5D.empty:
        for t in DF_5D.index:
            company = _notna_str(DF_5D.loc[t], 'company_name')
            if matches(t, company):
                add(t, company, _notna_str(DF_5D.loc[t], 'sector', ''))

    # 2. Fundamental scores (incluye EU)
    if not DF_FUND.empty:
        for t in DF_FUND.index:
            if t in seen:
                continue
            company = _notna_str(DF_FUND.loc[t], 'company_name')
            if matches(t, company):
                sector = _notna_str(DF_FUND.loc[t], 'sector_name', '') or _notna_str(DF_FUND.loc[t], 'sector', '')
                add(t, company, sector)

    # 3. Super scores (cobertura amplia)
    if not DF_SCORES.empty:
        for t in DF_SCORES.index:
            if t in seen:
                continue
            company = _notna_str(DF_SCORES.loc[t], 'company_name')
            if matches(t, company):
                add(t, company, _notna_str(DF_SCORES.loc[t], 'sector', ''))

    # 4. Ticker cache (JSON — complementa los CSVs)
    for t, data in TICKER_CACHE.items():
        if t in seen:
            continue
        company = (data.get('company_name') or '').strip()
        if matches(t, company):
            add(t, company, data.get('sector', '') or '')

    # 5. yfinance fallback
    try:
        import yfinance as yf
        q_upper = q.upper()

        # Always try direct ticker lookup if query looks like a ticker (≤6 chars, no spaces)
        if ' ' not in q and len(q) <= 6 and q_upper not in seen:
            try:
                t_obj = yf.Ticker(q_upper)
                info = t_obj.info or {}
                name = info.get('longName') or info.get('shortName', '')
                price = info.get('currentPrice') or info.get('previousClose')
                if name and price and price > 0:
                    # Insert at top (exact ticker match)
                    results.insert(0, {
                        "ticker": q_upper,
                        "company_name": name,
                        "sector": info.get('sector', ''),
                    })
                    seen.add(q_upper)
            except Exception:
                pass

        # yfinance search for company name queries (3+ chars, few local results)
        if len(q) >= 3 and len(results) < 5:
            try:
                search_results = yf.Search(q)
                # Filtra ANTES de cortar a 5: si el instrumento sintético cae
                # entre los primeros, no debe robarle sitio a un resultado
                # real más abajo. quoteType distingue de forma fiable la
                # acción real de un wrapper — verificado en vivo: buscar
                # "microsoft" devolvía 'MSFTX-USD' (quoteType=CRYPTOCURRENCY,
                # un token cripto que sigue el precio, NO la acción) como
                # segundo resultado, justo debajo de MSFT.
                candidatos = [
                    item for item in (search_results.quotes or [])
                    if (item.get('quoteType') or '').upper() in {'EQUITY', 'ETF'}
                    and not (item.get('symbol') or '').upper().endswith('.F')
                ]
                for item in candidatos[:5]:
                    sym = (item.get('symbol') or '').upper()
                    name = item.get('longname') or item.get('shortname') or ''
                    if sym and sym not in seen:
                        add(sym, name, item.get('sector', ''))
            except Exception:
                pass
    except Exception:
        pass

    # Ordenar: exacto > nombre empieza por query > ticker empieza > contiene
    # Prioritize clean tickers (no dots = US primary) over foreign listings
    def sort_key(r):
        t = r['ticker'].lower()
        c = r['company_name'].lower()
        has_dot = '.' in r['ticker']  # foreign listing penalty
        if t == q:                     return (0, has_dot)
        if c.startswith(q):            return (1, has_dot)
        if t.startswith(q):            return (2, has_dot)
        if q in c:                     return (3, has_dot)
        return (4, has_dot)

    results.sort(key=sort_key)
    return jsonify({"results": results[:10]})


# ─────────────────────────────────────────────────────────────────────────────

@app.route('/api/analyze-personal-portfolio', methods=['POST'])
@limiter.limit("10 per minute")
def analyze_personal_portfolio():
    """Analyze user's personal portfolio positions with yfinance + AI."""
    import os as _os, json as _json, re as _re

    if request.content_length and request.content_length > 512_000:  # 512KB max
        return jsonify({'error': 'Request too large'}), 413
    data = request.get_json(force=True, silent=True) or {}
    positions = data.get('positions', [])
    if not positions:
        return jsonify({'error': 'No positions provided'}), 400

    groq_key = _os.environ.get('GROQ_API_KEY', '')
    if not groq_key:
        return jsonify({'error': 'GROQ_API_KEY not configured'}), 500

    import yfinance as _yf
    from datetime import timedelta as _td

    # El peso sale del mismo cálculo que la lista de Value (position_sizer), y el
    # objetivo es el nuestro. Antes: medio Kelly sobre todo el tracker, casi igual para
    # todas, un stop técnico de 2 ATR (el usuario vende a precio objetivo, no por
    # niveles) y un peso que inventaba la IA sin ver la lista.
    casa = _casa_para_cartera()

    enriched = []
    for pos in positions:
        ticker     = str(pos.get('ticker', '')).upper().strip()
        shares     = float(pos.get('shares', 0) or 0)
        avg_p      = float(pos.get('avg_price', 0) or 0)
        currency   = pos.get('currency', 'USD')
        asset_type = pos.get('asset_type', 'stock') or 'stock'
        if not ticker or shares <= 0:
            continue

        try:
            t_obj = _yf.Ticker(ticker)
            info  = t_obj.info
        except Exception:
            t_obj = None
            info  = {}

        # freeCashflow puede venir en financialCurrency mientras marketCap
        # cotiza en otra divisa (ADR, ver currency_normalizer.py) — sin esto
        # fcf_yield mezcla divisas para cualquier posición extranjera real.
        _fx_meta_pos = {}
        if info:
            info, _fx_meta_pos = normalize_info(info, ticker)
            if not _fx_meta_pos.get('fx_reliable', True):
                info = dict(info)
                info['freeCashflow'] = None

        cur_price = (info.get('currentPrice') or info.get('regularMarketPrice')
                     or info.get('previousClose') or avg_p or 0)

        # ── Asset-type specific calculations ────────────────────────
        extra: dict = {'asset_type': asset_type}

        if asset_type == 'option':
            # Options: market_value = contracts × 100 × current_premium
            # We use avg_price as entry premium; cur_price fetched from underlying
            option_strike = float(pos.get('option_strike') or 0)
            option_expiry = pos.get('option_expiry', '')
            option_type   = pos.get('option_type', 'call')
            intrinsic = 0.0
            if option_type == 'call' and cur_price > 0 and option_strike > 0:
                intrinsic = max(0.0, cur_price - option_strike)
            elif option_type == 'put' and option_strike > 0:
                intrinsic = max(0.0, option_strike - cur_price)
            itm = intrinsic > 0
            days_to_expiry = None
            if option_expiry:
                try:
                    from datetime import date as _date
                    exp_d = _date.fromisoformat(option_expiry)
                    days_to_expiry = (exp_d - _date.today()).days
                except Exception:
                    pass
            mkt_val = shares * 100 * avg_p  # current premium unknown; use cost as proxy
            cost    = shares * 100 * avg_p
            pl_pct  = 0.0  # can't compute without live premium
            extra.update({
                'option_type': option_type, 'option_strike': option_strike,
                'option_expiry': option_expiry, 'days_to_expiry': days_to_expiry,
                'intrinsic_value': round(intrinsic, 2), 'itm': itm,
            })

        elif asset_type in ('bond', 'preferred'):
            coupon_rate  = float(pos.get('coupon_rate') or 0)
            par_value    = float(pos.get('par_value') or 1000)
            maturity_date = pos.get('maturity_date', '')
            # For bonds: avg_price is % of par (e.g. 98.5); cur_price from yfinance (also % of par or dollar)
            # Normalize: if cur_price > 20, assume it's dollar price for bond ETFs
            bond_price = cur_price if cur_price > 0 else avg_p
            mkt_val = shares * bond_price if asset_type == 'preferred' else (shares * (bond_price / 100) if bond_price <= 200 else shares * bond_price)
            cost    = shares * avg_p if asset_type == 'preferred' else (shares * (avg_p / 100) if avg_p <= 200 else shares * avg_p)
            pl_pct  = ((bond_price - avg_p) / avg_p * 100) if avg_p else 0
            current_yield = (coupon_rate / bond_price * 100) if bond_price > 0 and coupon_rate > 0 else None
            ytm = None
            days_to_maturity = None
            if maturity_date and coupon_rate and asset_type == 'bond':
                try:
                    from datetime import date as _date
                    mat_d = _date.fromisoformat(maturity_date)
                    days_to_maturity = (mat_d - _date.today()).days
                    years = days_to_maturity / 365.25
                    if years > 0 and bond_price > 0:
                        face = par_value
                        price_dec = bond_price / 100 * face if bond_price <= 200 else bond_price
                        coupon_abs = face * coupon_rate / 100
                        ytm = round(((coupon_abs + (face - price_dec) / years) / ((face + price_dec) / 2)) * 100, 2)
                except Exception:
                    pass
            extra.update({
                'coupon_rate': coupon_rate, 'par_value': par_value, 'maturity_date': maturity_date,
                'current_yield': round(current_yield, 2) if current_yield else None,
                'ytm': ytm, 'days_to_maturity': days_to_maturity,
            })

        else:
            # Regular stock
            mkt_val = shares * cur_price
            cost    = shares * avg_p
            pl_pct  = ((cur_price - avg_p) / avg_p * 100) if avg_p else 0

        fcf_yield = None
        if asset_type == 'stock':
            try:
                fcf = info.get('freeCashflow')
                mc  = info.get('marketCap')
                if fcf and mc and mc > 0:
                    fcf_yield = fcf / mc * 100
            except Exception:
                pass

        es_fondo = str(info.get('quoteType') or '').upper() in ('ETF', 'MUTUALFUND')

        row = {
            'ticker': ticker, 'shares': shares, 'avg_price': avg_p,
            'current_price': cur_price, 'currency': currency,
            'market_value': mkt_val, 'cost_basis': cost, 'pl_pct': pl_pct,
            'pl_abs': mkt_val - cost,
            # longName primero: shortName trae basura de formato de bolsa en
            # tickers europeos (verificado: 'SAP SE                        I'
            # en vez de 'SAP SE') — ver fundamental_scorer.py.
            'company_name': str(info.get('longName') or info.get('shortName') or ticker).strip(),
            'sector': info.get('sector', ''),
            'forward_pe': info.get('forwardPE') if asset_type == 'stock' else None,
            'analyst_target': info.get('targetMeanPrice') if asset_type in ('stock', 'preferred') else None,
            'analyst_upside': (
                (info.get('targetMeanPrice') - cur_price) / cur_price * 100
                if info.get('targetMeanPrice') and cur_price and asset_type in ('stock', 'preferred') else None
            ),
            'fcf_yield': fcf_yield,
            'dividend_yield': info.get('dividendYield') if asset_type in ('stock', 'preferred') else None,
            'fifty_two_week_high': info.get('fiftyTwoWeekHigh'),
            'fifty_two_week_low': info.get('fiftyTwoWeekLow'),
            'es_fondo': es_fondo,
            'divisa_cotizacion': str(info.get('currency') or 'USD'),
        }
        row.update(extra)
        enriched.append(row)

    if not enriched:
        return jsonify({'error': 'No valid positions fetched'}), 400

    # El peso de cada posición, todo en dólares. Se sumaba cada valor en su divisa: un fondo
    # en euros pesaba como si fueran dólares (4-dic-2026). Londres cotiza en peniques.
    a_usd = {'USD': 1.0}
    for d in sorted({p['divisa_cotizacion'] for p in enriched} - {'USD'}):
        base, factor = ('GBP', 0.01) if d in ('GBp', 'GBX') else (d.upper(), 1.0)
        try:
            cambio = float(getattr(_yf.Ticker(f'{base}USD=X').fast_info, 'last_price', None) or 0)
            if cambio > 0:
                a_usd[d] = cambio * factor
        except Exception:
            pass
    sin_cambio = sorted(p['ticker'] for p in enriched if p['divisa_cotizacion'] not in a_usd)
    if sin_cambio:
        _logger.warning("Sin cambio a dólares para %s: su peso se calcula sin convertir", sin_cambio)
    for p in enriched:
        p['valor_usd'] = p['market_value'] * a_usd.get(p['divisa_cotizacion'], 1.0)
    total_value = sum(p['valor_usd'] for p in enriched) or 1
    for p in enriched:
        p['portfolio_pct'] = p['valor_usd'] / total_value * 100
    avisos_ciclo = _pesos_de_cartera(enriched, casa)

    macro_regime = 'DESCONOCIDO'
    try:
        mr = _load_json(DOCS / 'macro_radar.json')
        macro_regime = mr.get('regime', {}).get('name', 'DESCONOCIDO')
    except Exception:
        pass

    lines = []
    for p in enriched:
        atype = p.get('asset_type', 'stock')
        if atype == 'option':
            l = (f"- {p['ticker']} OPCIÓN {(p.get('option_type') or '').upper()} "
                 f"strike ${p.get('option_strike',0):.2f} exp {p.get('option_expiry','')} "
                 f"| {p.get('portfolio_pct',0):.1f}% cartera | P&L: {p['pl_pct']:+.1f}% "
                 f"| {'ITM' if p.get('itm') else 'OTM'} | {p.get('days_to_expiry','?')} días a exp")
        elif atype == 'bond':
            l = (f"- {p['ticker']} BONO {p.get('coupon_rate',0):.2f}% cupón "
                 f"| precio {p['current_price']:.2f}% | YTM {p.get('ytm','?')}% "
                 f"| {p.get('portfolio_pct',0):.1f}% cartera | P&L: {p['pl_pct']:+.1f}%")
            if p.get('days_to_maturity'): l += f" | {p['days_to_maturity']}d a vencimiento"
        elif atype == 'preferred':
            l = (f"- {p['ticker']} PREFERRED {p.get('coupon_rate',0):.2f}% div fijo "
                 f"| precio {p['current_price']:.2f} | yield {p.get('current_yield','?')}% "
                 f"| {p.get('portfolio_pct',0):.1f}% cartera | P&L: {p['pl_pct']:+.1f}%")
        else:
            l = (f"- {p['ticker']} ({p.get('company_name','')}): "
                 f"{p['portfolio_pct']:.1f}% cartera | precio actual {p['currency']}{p['current_price']:.2f} "
                 f"| P&L: {p['pl_pct']:+.1f}%")
            if p.get('forward_pe'):     l += f" | PE fwd: {p['forward_pe']:.1f}x"
            if p.get('objetivo_propio'):
                l += f" | NUESTRO objetivo: {p['currency']}{p['objetivo_propio']:.2f} ({p['upside_propio_pct']:+.1f}%)"
            if p.get('analyst_target'): l += f" | consenso: {p['currency']}{p['analyst_target']:.2f} ({p.get('analyst_upside',0):+.1f}%)"
            if p.get('fcf_yield'):      l += f" | FCF yield: {p['fcf_yield']:.1f}%"
            if p.get('sector'):         l += f" | Sector: {p['sector']}"
            l += f" | Value US: {p.get('value_grupo') or 'fuera de la lista'}"
            if p.get('es_fondo'):
                l += " | FONDO: es la base de la cartera, sin peso propio"
            elif p.get('peso_motivo'):
                l += f" | PESO (lo calcula la casa, no lo cambies): {p['peso_accion']} — {p['peso_motivo']}"
        lines.append(l)
    if avisos_ciclo:
        lines.append('MISMA APUESTA: ' + ' '.join(avisos_ciclo))

    tickers_list = ', '.join(p['ticker'] for p in enriched)
    prompt = f"""Eres un analista value/GARP al estilo Lynch-Graham. El usuario tiene esta cartera personal ({len(enriched)} posiciones, valor total ~${total_value:,.0f}):

{chr(10).join(lines)}

Régimen macro actual: {macro_regime}

Analiza la cartera y devuelve ÚNICAMENTE un JSON válido con esta estructura exacta (sin texto extra, sin markdown):
{{
  "portfolio_analysis": {{
    "summary": "evaluación global en 2-3 frases",
    "concentration_warning": "aviso si hay concentración excesiva en sector/posición, o null",
    "overall_recommendation": "qué hacer con la cartera en conjunto en 1-2 frases"
  }},
  "positions": [
    {{
      "ticker": "XXX",
      "action": "MANTENER",
      "conviction": "ALTA",
      "analysis": "2-3 frases sobre esta posición: tesis vigente o rota, valoración actual",
      "key_risk": "principal riesgo en 1 frase",
      "options_strategy": "COVERED_CALL",
      "options_rationale": "1-2 frases: por qué esta estrategia ahora, qué zonas de strike/expiry buscar y qué objetivo persigue"
    }}
  ]
}}

La cartera puede contener acciones, opciones, bonos y preferred stocks — adapta el análisis al tipo de instrumento.
Para opciones: evalúa si mantener hasta expiración, cerrar con beneficio/pérdida, o rodar a otro vencimiento.
Para bonos/preferred: evalúa yield vs alternativas, riesgo de crédito y si mantener o vender.
Valores posibles para action: MANTENER, AÑADIR, REDUCIR, VENDER
Valores posibles para conviction: ALTA, MEDIA, BAJA
Valores posibles para options_strategy: COVERED_CALL (vender call OTM para ingresos), PROTECTIVE_PUT (comprar put para proteger), COLLAR (vender call + comprar put), BUY_MORE (añadir sin opciones), CASH_SECURED_PUT (vender put para entrar más barato), TRAILING_STOP (stop dinámico sin opciones), HOLD (mantener sin acción adicional), SELL (cerrar posición)
Cubre estos tickers en orden: {tickers_list}
Sé honesto: si la tesis se ha roto, di VENDER. El peso de cada posición ya lo ha calculado la casa (PESO): no propongas otro; explícalo si hace falta, y si dice REDUCIR, tu action no puede ser AÑADIR.
El objetivo que manda es el NUESTRO (DCF, P/E y consenso); el del consenso es un dato más. No pongas stops: el inversor vende a precio objetivo, nunca por un nivel técnico.
Para options_strategy: sé específico — si recomiendas COVERED_CALL indica el rango de delta objetivo (~0.25-0.35 OTM), si es PROTECTIVE_PUT indica cuánto downside proteger.
Reglas del inversor, no negociables:
- Solo una posición en Prioridad de Value US admite AÑADIR, BUY_MORE o CASH_SECURED_PUT, y nunca si su PESO dice REDUCIR o MANTENER por estar en su techo.
- Si PESO dice VENDER, fue Prioridad y ya no lo es: esa es la venta del inversor, y tu action es VENDER.
- Lo demás se vende a precio objetivo por valoración, no a un porcentaje: no propongas COVERED_CALL con strikes por debajo de su target_price, porque le obligaría a vender antes de tiempo."""

    try:
        from groq_utils import claude_chat as _claude_chat, CLAUDE_SONNET
        ai_text = _claude_chat(
            messages=[{'role': 'user', 'content': prompt}],
            model=CLAUDE_SONNET,
            max_tokens=4096,
            temperature=0.25,
        )
        if ai_text:
            import re as _re
            _m = _re.search(r'\{[\s\S]*\}', ai_text)
            ai_result = _json.loads(_m.group(0)) if _m else _json.loads(ai_text)
        else:
            raise ValueError("empty")
    except Exception:
        try:
            from groq import Groq as _Groq
            from groq_utils import groq_chat as _groq_chat
            client = _Groq(api_key=groq_key)
            resp = _groq_chat(client, messages=[{'role': 'user', 'content': prompt}],
                              max_tokens=4096, temperature=0.25,
                              response_format={"type": "json_object"})
            ai_result = _json.loads(resp.choices[0].message.content.strip())
        except Exception:
            ai_result = None

    result_positions = []
    for p in enriched:
        row = {
            'ticker': p['ticker'],
            'company_name': p.get('company_name', p['ticker']),
            'sector': p.get('sector', ''),
            'shares': p['shares'],
            'avg_price': round(p['avg_price'], 4),
            'current_price': round(p['current_price'], 4),
            'currency': p['currency'],
            'market_value': round(p['market_value'], 2),
            'pl_pct': round(p['pl_pct'], 2),
            'pl_abs': round(p['pl_abs'], 2),
            'portfolio_pct': round(p['portfolio_pct'], 2),
            'asset_type': p.get('asset_type', 'stock'),
            # stock
            'forward_pe': p.get('forward_pe'),
            'analyst_target': p.get('analyst_target'),
            'analyst_upside': p.get('analyst_upside'),
            'fcf_yield': p.get('fcf_yield'),
            'dividend_yield': p.get('dividend_yield'),
            'fifty_two_week_high': p.get('fifty_two_week_high'),
            'fifty_two_week_low': p.get('fifty_two_week_low'),
            # option
            'option_type': p.get('option_type'),
            'option_strike': p.get('option_strike'),
            'option_expiry': p.get('option_expiry'),
            'days_to_expiry': p.get('days_to_expiry'),
            'intrinsic_value': p.get('intrinsic_value'),
            'itm': p.get('itm'),
            # bond/preferred
            'coupon_rate': p.get('coupon_rate'),
            'par_value': p.get('par_value'),
            'maturity_date': p.get('maturity_date'),
            'ytm': p.get('ytm'),
            'days_to_maturity': p.get('days_to_maturity'),
            'current_yield': p.get('current_yield'),
            'action': p.get('peso_accion') or 'MANTENER', 'conviction': 'MEDIA',
            'target_price': p.get('objetivo_propio') or p.get('analyst_target'),
            'recommended_weight_pct': p.get('peso_recomendado_pct'),
            'analysis': '', 'key_risk': '',
            'options_strategy': '', 'options_rationale': '',
            # Peso y valoración de la casa (position_sizer, Value US)
            'es_fondo': p.get('es_fondo', False),
            'value_grupo': p.get('value_grupo') or '',
            'objetivo_propio': p.get('objetivo_propio'),
            'upside_propio_pct': p.get('upside_propio_pct'),
            'volatility_pct': p.get('volatility_pct'),
            'peso_objetivo_pct': p.get('peso_objetivo_pct'),
            'peso_techo_pct': p.get('peso_techo_pct'),
            'peso_accion': p.get('peso_accion'),
            'peso_motivo': p.get('peso_motivo'),
            'ciclo': p.get('ciclo'),
        }
        if ai_result and 'positions' in ai_result:
            for ap in ai_result['positions']:
                if str(ap.get('ticker', '')).upper() == p['ticker']:
                    row.update({
                        'action': _accion_final(ap.get('action'), p),
                        'conviction': ap.get('conviction', 'MEDIA'),
                        'analysis': ap.get('analysis', ''),
                        'key_risk': ap.get('key_risk', ''),
                        'options_strategy': ap.get('options_strategy', ''),
                        'options_rationale': ap.get('options_rationale', ''),
                    })
                    _corregir_si_añade_sobreponderada(row, p)
                    break
        if p.get('peso_accion') == 'VENDER':
            # La venta de lo que fue Prioridad la decide la casa, no la IA.
            row.update(action='VENDER', options_strategy='SELL', options_rationale=p.get('peso_motivo', ''))
        result_positions.append(row)

    acciones = [r for r in result_positions if r['asset_type'] == 'stock' and not r['es_fondo']]
    return jsonify({
        'total_value': round(total_value, 2),
        'sin_cambio_de_divisa': sin_cambio,
        'peso_cartera': {
            'reducir': [r['ticker'] for r in acciones if r['peso_accion'] == 'REDUCIR'],
            'añadir': [r['ticker'] for r in acciones if r['peso_accion'] == 'AÑADIR'],
            'ciclos': avisos_ciclo,
            'en_prioridad_pct': round(sum(r['portfolio_pct'] for r in acciones if r['value_grupo'] == 'PRIORIDAD'), 1),
        },
        'portfolio_analysis': ai_result.get('portfolio_analysis', {}) if ai_result else {},
        'positions': result_positions,
    })


# ─────────────────────────────────────────────────────────────────────────────

def _casa_para_cartera() -> dict:
    """Lo que la casa sabe de cada ticker: grupo de Value US y nuestro objetivo.

    El objetivo es el triangulado (consenso, DCF y P/E), el mismo de la ficha y de
    las alertas de venta. Se guarda como precio, no como %, porque el precio de la
    cartera es el de ahora y el de la lista, el del último pipeline.
    """
    from upside_triangulation import add_upside_triangulation
    casa: dict = {}
    if not DF_FUND_US.empty:
        tri = add_upside_triangulation(DF_FUND_US.reset_index().copy())
        for _, r in tri.iterrows():
            up, precio = pd.to_numeric(r.get('upside_triangulated_pct'), errors='coerce'), pd.to_numeric(r.get('current_price'), errors='coerce')
            # Como el aviso de venta (portfolio_price_alerts): si consenso y modelos chocan
            # de lleno no hay objetivo, y la cartera no puede enseñar uno que el aviso niega.
            if str(r.get('upside_divergence') or '').upper() == 'ALTA':
                continue
            if up == up and precio == precio and precio > 0:
                casa[str(r['ticker']).upper()] = {'objetivo_propio': round(float(precio) * (1 + float(up) / 100), 2)}
    lista = _load_csv(DOCS / 'value_opportunities_filtered.csv')
    if not lista.empty and 'value_grupo' in lista.columns:
        for t, r in lista.iterrows():
            grupo = str(r.get('value_grupo') or '')
            casa.setdefault(t, {})['value_grupo'] = grupo if grupo in ('PRIORIDAD', 'OBSERVAR') else ''
    # Lo que fue Prioridad se vende cuando deja de serlo, no al objetivo (11-nov-2026).
    import position_sizer as ps
    for t, motivo in ps.motivos_de_venta(DOCS).items():
        if motivo:
            casa.setdefault(t, {})['motivo_venta'] = motivo
    return casa


def _pesos_de_cartera(enriched: list[dict], casa: dict) -> list[str]:
    """Añade a cada acción su peso de la casa. Devuelve los avisos de ciclo.

    Fondos, bonos y opciones no llevan peso propio. Sin un año de precios no se
    calcula: `peso_de_posicion` lo dice en vez de inventarlo.
    """
    import position_sizer as ps
    acciones = [p for p in enriched if p.get('asset_type', 'stock') == 'stock' and not p.get('es_fondo')]
    for p in enriched:
        datos = casa.get(p['ticker'], {})
        p['value_grupo'] = datos.get('value_grupo', '')
        obj = datos.get('objetivo_propio')
        if obj and p.get('current_price'):
            p['objetivo_propio'] = obj
            p['upside_propio_pct'] = round((obj / p['current_price'] - 1) * 100, 1)
    if not acciones:
        return []
    try:
        vol, corr = ps.riesgo(ps.precios_diarios([p['ticker'] for p in acciones]))
    except Exception as e:
        _logger.warning('Sin precios para el peso de la cartera: %s', e)
        vol, corr = pd.Series(dtype=float), pd.DataFrame()
    for p in acciones:
        v = vol.get(p['ticker'])
        s = ps.peso_de_posicion(p['portfolio_pct'], p['value_grupo'], None if v is None else float(v),
                                venta=casa.get(p['ticker'], {}).get('motivo_venta', ''))
        p.update(volatility_pct=None if v is None else round(float(v), 1), peso_objetivo_pct=s['objetivo'],
                 peso_techo_pct=s['techo'], peso_accion=s['accion'], peso_motivo=s['motivo'])
        # «Deberías tener»: subir al objetivo, bajar al techo, nada o quedarse donde está.
        p['peso_recomendado_pct'] = (s['objetivo'] if s['accion'] in ('AÑADIR', 'VENDER')
                                     else s['techo'] if s['accion'] == 'REDUCIR'
                                     else round(p['portfolio_pct'], 1))
    pesos = {p['ticker']: p['portfolio_pct'] for p in acciones}
    grupos = ps.ciclos(corr, list(pesos)) if not corr.empty else {}
    for p in acciones:
        otros = [t for t in grupos.get(p['ticker'], ()) if t != p['ticker']]
        p['ciclo'] = otros
    return ps.aviso_de_ciclos(pesos, corr, vol) if not corr.empty else []


def _accion_final(accion_ia, p: dict) -> str:
    """La IA decide si la tesis sigue viva (VENDER); el peso, la casa.

    Sin esto la IA proponía AÑADIR a lo que no es Prioridad, que es sugerir una compra
    sin el análisis de la lista detrás.
    """
    accion_ia = str(accion_ia or '').upper()
    if accion_ia == 'VENDER':
        return 'VENDER'
    if p.get('asset_type', 'stock') != 'stock' or p.get('es_fondo') or not p.get('peso_accion'):
        return accion_ia if accion_ia in ('MANTENER', 'REDUCIR') else 'MANTENER'
    return p['peso_accion']


def _sobreponderada(p: dict) -> bool:
    """Pesa más que su techo (position_sizer.peso_de_posicion)."""
    techo = p.get('peso_techo_pct')
    return bool(techo) and (p.get('portfolio_pct') or 0) > techo


def _corregir_si_añade_sobreponderada(row: dict, p: dict) -> None:
    """La IA no veía el peso óptimo y proponía añadir a posiciones que ya lo
    triplicaban; la ficha decía «↑ SOBRE» y la estrategia «vende puts para
    aumentar peso». Si aun viéndolo lo propone, no se publica."""
    if not _sobreponderada(p):
        return
    if row.get('options_strategy') in ('CASH_SECURED_PUT', 'BUY_MORE') or row.get('action') == 'AÑADIR':
        row['options_strategy'] = 'HOLD'
        if row.get('action') == 'AÑADIR':
            row['action'] = 'MANTENER'
        row['options_rationale'] = (
            f"Ya pesa un {p.get('portfolio_pct', 0):.1f}% con un techo del "
            f"{p['peso_techo_pct']:.1f}%: no añadas, ni con acciones ni vendiendo puts.")


def _validar_contrato(rec: dict, expiries: list, objetivo: float | None,
                      sobreponderada: bool) -> str | None:
    """Motivo para descartar la recomendación de contrato, o None si vale."""
    pc = (rec or {}).get('primary_contract')
    estrategia = str((rec or {}).get('recommended_strategy') or '')
    if sobreponderada and estrategia in ('CASH_SECURED_PUT', 'LEAPS_CALL'):
        return 'proponía añadir exposición a una posición que ya está sobreponderada'
    if not pc:
        return None
    try:
        strike = float(pc.get('strike'))
    except (TypeError, ValueError):
        return 'el contrato no traía un strike legible'
    tipo = str(pc.get('type') or '').upper()
    lista = 'covered_calls' if tipo == 'CALL' else 'protective_puts'
    existe = any(e['expiry'] == pc.get('expiry') and any(abs(c['strike'] - strike) < 0.01 for c in e[lista])
                 for e in expiries)
    if not existe:
        return 'el contrato propuesto no está en la cadena real'
    if tipo == 'CALL' and str(pc.get('action') or '').upper() == 'VENDER' and objetivo and strike < objetivo:
        return (f'vender la call de {strike:g} obligaría a vender por debajo del objetivo '
                f'({objetivo:g}), y el criterio es vender a precio objetivo')
    return None


@app.route('/api/options-chain/<ticker>')
# Mismo motivo: Groq/Claude en cada request para elegir el contrato óptimo.
@limiter.limit("20 per hour")
def options_chain(ticker: str):
    """Return real options contracts across all horizons + thesis-aware Groq recommendation.

    Buckets expiries into short (30-75d), medium (3-6mo), long (6-15mo LEAPS).
    Groq receives the full investment thesis and selects the optimal contract
    across ALL horizons — not just the nearest expiry.
    """
    import yfinance as _yf, json as _json, os as _os, re as _re, math as _math
    from datetime import datetime as _dt

    def _safe_float(val, default=0.0):
        try:
            return float(val or default)
        except (TypeError, ValueError):
            return default

    ticker    = ticker.upper().strip()[:10]
    cur_price = _safe_float(request.args.get('price'), 0.0)
    pl_pct    = _safe_float(request.args.get('pl'), 0.0)
    upside    = _safe_float(request.args.get('upside'), 0.0)
    action    = request.args.get('action', 'MANTENER')
    conviction= request.args.get('conviction', 'MEDIA')
    thesis    = (request.args.get('thesis', '') or '')[:800]   # AI analysis text
    key_risk  = (request.args.get('key_risk', '') or '')[:300]
    peso      = _safe_float(request.args.get('weight'), 0.0)
    techo     = _safe_float(request.args.get('techo'), 0.0)
    objetivo  = _safe_float(request.args.get('target'), 0.0) or None
    sobrepond = _sobreponderada({'portfolio_pct': peso, 'peso_techo_pct': techo})

    try:
        t = _yf.Ticker(ticker)
        if not cur_price:
            info = t.info
            cur_price = (info.get('currentPrice') or info.get('regularMarketPrice')
                         or info.get('previousClose') or 0)
        if not cur_price:
            return jsonify({'error': 'No se pudo obtener precio actual'}), 400

        all_expiries = t.options
        if not all_expiries:
            return jsonify({'error': f'{ticker} no tiene opciones negociables (puede ser acción europea o de baja liquidez)'}), 404

        # ── Bucket all available expiries ─────────────────────────────────
        today = _dt.now().date()

        def bucket(days):
            if days < 75:    return 'short'    # 30-75d: covered call income
            if days < 180:   return 'medium'   # 3-6mo: balanced
            if days <= 450:  return 'long'     # 6-15mo: LEAPS, thesis plays
            return None

        buckets = {'short': [], 'medium': [], 'long': []}
        for exp in all_expiries:
            d = _dt.strptime(exp, '%Y-%m-%d').date()
            days_out = (d - today).days
            if days_out < 20:
                continue
            b = bucket(days_out)
            if b and len(buckets[b]) < 2:   # max 2 per bucket
                buckets[b].append((days_out, exp))

        # Fall back: if no buckets filled, take first 3 available
        selected_expiries = []
        for b in ['short', 'medium', 'long']:
            selected_expiries.extend(buckets[b])
        if not selected_expiries:
            for exp in all_expiries[:3]:
                d = _dt.strptime(exp, '%Y-%m-%d').date()
                selected_expiries.append(((d - today).days, exp))

        selected_expiries.sort()

        def _safe_int(v):
            """Convert to int, handling NaN/None/float safely."""
            if v is None or (isinstance(v, float) and (_math.isnan(v) or _math.isinf(v))):
                return 0
            try:
                return int(v)
            except (ValueError, TypeError):
                return 0

        def _safe_float(v, default=0.0):
            if v is None or (isinstance(v, float) and (_math.isnan(v) or _math.isinf(v))):
                return default
            try:
                return float(v)
            except (ValueError, TypeError):
                return default

        def row_to_dict(row, kind, days_out):
            d = {
                'strike':        round(_safe_float(row['strike']), 2),
                'bid':           round(_safe_float(row.get('bid', 0)), 2),
                'ask':           round(_safe_float(row.get('ask', 0)), 2),
                'mid':           round(_safe_float(row.get('mid', 0)), 2),
                'volume':        _safe_int(row.get('volume', 0)),
                'open_interest': _safe_int(row.get('openInterest', 0)),
                'iv':            round(_safe_float(row.get('impliedVolatility', 0)) * 100, 1),
                'pct_otm':       round(_safe_float(row.get('pct_otm', 0)), 1),
                'spread_pct':    round(_safe_float(row.get('spread_pct', 0)), 0),
            }
            if kind == 'call':
                d['annual_yield_pct'] = round(_safe_float(row.get('annual_yield', 0)), 1)
            else:
                d['cost_pct'] = round(_safe_float(row.get('cost_pct', 0)), 1)
            return d

        result_expiries = []
        for days_out, exp in selected_expiries:
            chain = t.option_chain(exp)

            calls_df = chain.calls.copy()
            calls_df = calls_df[
                (calls_df['strike'] > cur_price * 1.02) &
                (calls_df['strike'] < cur_price * 1.25) &
                (calls_df['bid'] > 0)
            ].copy()
            if not calls_df.empty:
                calls_df['openInterest'] = calls_df['openInterest'].fillna(0)
                calls_df['volume']       = calls_df['volume'].fillna(0)
                calls_df['mid']          = (calls_df['bid'] + calls_df['ask']) / 2
                calls_df['pct_otm']      = (calls_df['strike'] - cur_price) / cur_price * 100
                # Al vender se cobra el bid, no el medio: con spreads de 2,10/8,05
                # el «rendimiento» al medio se duplicaba.
                calls_df['annual_yield'] = calls_df['bid'] / cur_price * (365 / max(days_out, 1)) * 100
                calls_df['spread_pct']   = (calls_df['ask'] - calls_df['bid']) / calls_df['mid'] * 100
                calls_df = calls_df.nlargest(5, 'openInterest').sort_values('strike')

            puts_df = chain.puts.copy()
            puts_df = puts_df[
                (puts_df['strike'] < cur_price * 0.98) &
                (puts_df['strike'] > cur_price * 0.80) &
                (puts_df['bid'] > 0)
            ].copy()
            if not puts_df.empty:
                puts_df['openInterest'] = puts_df['openInterest'].fillna(0)
                puts_df['volume']       = puts_df['volume'].fillna(0)
                puts_df['mid']      = (puts_df['bid'] + puts_df['ask']) / 2
                puts_df['pct_otm']  = (cur_price - puts_df['strike']) / cur_price * 100
                puts_df['cost_pct'] = puts_df['ask'] / cur_price * 100   # al comprar se paga el ask
                puts_df['spread_pct'] = (puts_df['ask'] - puts_df['bid']) / puts_df['mid'] * 100
                puts_df = puts_df.nlargest(5, 'openInterest').sort_values('strike')

            result_expiries.append({
                'expiry':          exp,
                'days_out':        days_out,
                'bucket':          bucket(days_out) or 'short',
                'covered_calls':   [row_to_dict(r, 'call', days_out) for _, r in calls_df.iterrows()],
                'protective_puts': [row_to_dict(r, 'put',  days_out) for _, r in puts_df.iterrows()],
            })

        # ── Thesis-aware Groq recommendation across ALL horizons ──────────
        groq_key = _os.environ.get('GROQ_API_KEY', '')
        ai_recommendation = None
        if groq_key and result_expiries:
            # Build a compact contracts summary per expiry for Groq
            contracts_text = []
            for exp_data in result_expiries:
                calls_str = '; '.join(
                    f"CALL ${c['strike']} cobras(bid) ${c['bid']} yield={c['annual_yield_pct']}%/año OTM={c['pct_otm']}% spread={c['spread_pct']:.0f}%"
                    for c in exp_data['covered_calls'][:3]
                ) or 'sin liquidez'
                puts_str = '; '.join(
                    f"PUT ${p['strike']} pagas(ask) ${p['ask']} cobras(bid) ${p['bid']} coste={p['cost_pct']}% OTM={p['pct_otm']}% spread={p['spread_pct']:.0f}%"
                    for p in exp_data['protective_puts'][:3]
                ) or 'sin liquidez'
                contracts_text.append(
                    f"  [{exp_data['bucket'].upper()} — {exp_data['expiry']} ({exp_data['days_out']}d)]\n"
                    f"    Calls: {calls_str}\n"
                    f"    Puts:  {puts_str}"
                )

            thesis_block = f"\nTesis de inversión: {thesis}" if thesis else ''
            risk_block   = f"\nRiesgo principal: {key_risk}" if key_risk else ''

            prompt = f"""Eres un asesor de opciones que da instrucciones EXACTAS y ULTRA-ESPECÍFICAS. El usuario va a abrir su broker y ejecutar la orden AHORA MISMO. No puede haber ambigüedad.

POSICIÓN ACTUAL:
- Ticker: {ticker}
- Precio actual: ${cur_price:.2f}
- P&L actual: {pl_pct:+.1f}%
- Upside según analistas: {upside:+.1f}%
- Acción recomendada: {action}
- Convicción: {conviction}{thesis_block}{risk_block}
- Precio objetivo de la posición: {f"${objetivo:.2f}" if objetivo else "sin objetivo"}
- Peso en cartera: {peso:.1f}% · peso óptimo por volatilidad: {peso_opt:.1f}%{" → SOBREPONDERADA" if sobrepond else ""}

CONTRATOS DISPONIBLES EN EL MERCADO AHORA MISMO:
{chr(10).join(contracts_text)}

INSTRUCCIONES CRÍTICAS:
1. Elige EXACTAMENTE UN contrato principal de la lista de arriba. NO inventes strikes ni expiries que no estén en la lista.
2. Si la convicción es ALTA y el upside >20%, NO vendas covered calls que limiten — mejor LEAPS call o protective put.
3. Si la posición está en pérdida y la tesis es intacta, considera LEAPS call para duplicar exposición a bajo coste.
4. Si hay poco upside, covered call OTM genera ingreso.
5. Piensa en el horizonte de la tesis: catalizador a 6-12 meses → expiry LEAPS.
6. El inversor vende a PRECIO OBJETIVO: nunca vendas una call con strike por debajo del precio objetivo.
7. Si está SOBREPONDERADA, no propongas CASH_SECURED_PUT ni LEAPS_CALL: no se añade exposición.
8. Usa precios ejecutables: al VENDER cobras el bid, al COMPRAR pagas el ask. Evita contratos con spread > 30%.
9. Si ningún contrato encaja con estas reglas, "HOLD" con primary_contract null es la respuesta correcta.

RESPONDE EN JSON VÁLIDO (sin markdown, sin texto extra). Incluye instrucciones tan claras que un principiante pueda ejecutar la orden:
{{
  "recommended_strategy": "COVERED_CALL | PROTECTIVE_PUT | COLLAR | LEAPS_CALL | CASH_SECURED_PUT | HOLD",
  "thesis_alignment": "por qué esta estrategia encaja con la tesis en 1-2 frases",
  "primary_contract": {{
    "action": "COMPRAR | VENDER",
    "type": "CALL | PUT",
    "strike": 123.00,
    "expiry": "YYYY-MM-DD",
    "premium_approx": 2.50,
    "total_cost_100_shares": 250.00,
    "horizon": "corto | medio | largo",
    "order_instructions": "En tu broker: Sell to Open 1x {ticker} CALL $strike exp DD/MM/YYYY, limit price $X.XX. Necesitas tener 100 acciones."
  }},
  "secondary_contract": null,
  "profit_if_target": "Si {ticker} sube a $X (target analistas), ganas $Y (+Z%) con este contrato",
  "loss_if_drops": "Si {ticker} cae un 15% a $X, pierdes $Y (-Z%)",
  "max_risk": "Lo máximo que puedes perder es $X (la prima pagada / asignación a $strike)",
  "when_to_close": "Cierra la posición cuando: condición exacta (precio, fecha, % ganancia)",
  "step_by_step": "1. Abre tu broker. 2. Busca {ticker} opciones. 3. Selecciona [tipo] strike $X exp DD/MM/YYYY. 4. Pon orden [compra/venta] limit a $X.XX. 5. Confirma."
}}"""

            try:
                from groq_utils import claude_chat as _claude_chat, CLAUDE_SONNET
                # 800 tokens no daban para el JSON de 10 campos con frases, y Sonnet 5
                # piensa antes de escribir: la respuesta salía cortada, el
                # json.loads fallaba y la tarjeta no aparecía, sin decir nada.
                _ai_text = _claude_chat(
                    messages=[{'role': 'user', 'content': prompt}],
                    model=CLAUDE_SONNET,
                    max_tokens=3000,
                    temperature=0.2,
                )
                if _ai_text:
                    import re as _re
                    _m = _re.search(r'\{[\s\S]*\}', _ai_text)
                    ai_recommendation = _json.loads(_m.group(0)) if _m else _json.loads(_ai_text)
                else:
                    raise ValueError("empty")
            except Exception:
                try:
                    from groq import Groq as _Groq
                    from groq_utils import groq_chat as _groq_chat
                    client = _Groq(api_key=groq_key)
                    resp = _groq_chat(client, messages=[{'role': 'user', 'content': prompt}],
                                     max_tokens=2500, temperature=0.2,
                                     response_format={"type": "json_object"})
                    ai_recommendation = _json.loads(resp.choices[0].message.content.strip())
                except Exception:
                    ai_recommendation = None

        ai_error = None
        if ai_recommendation is None and result_expiries:
            ai_error = 'no se pudo generar la recomendación (la IA no respondió)'
        elif ai_recommendation is not None:
            ai_error = _validar_contrato(ai_recommendation, result_expiries, objetivo, sobrepond)
            if ai_error:
                ai_recommendation = None

        return jsonify({
            'ticker':           ticker,
            'current_price':    round(cur_price, 2),
            'expiries':         result_expiries,
            'ai_recommendation': ai_recommendation,
            'ai_error':         ai_error,
        })

    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ─────────────────────────────────────────────────────────────────────────────

@app.route('/api/technical-signals')
def technical_signals():
    """Return technical signals summary + detail from docs/ CSVs."""
    try:
        summary_path = DOCS / 'technical_signals_summary.csv'
        signals_path = DOCS / 'technical_signals.csv'
        if not summary_path.exists() or not signals_path.exists():
            return jsonify({'error': 'Technical signals not generated yet'}), 404
        summary_df = pd.read_csv(str(summary_path))
        signals_df = pd.read_csv(str(signals_path))
        return jsonify({
            'summary': summary_df.to_dict(orient='records'),
            'signals': signals_df.to_dict(orient='records'),
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/live-prices')
def live_prices():
    """Real-time key market prices — VIX, SPY, Oil, Gold, 10Y, 30Y, DXY.
    Cached 30s to avoid hammering yfinance on every frontend poll."""
    import yfinance as yf
    import time

    cache = getattr(live_prices, '_cache', None)
    now = time.time()
    if cache and now - cache['ts'] < 30:
        return jsonify(cache['data'])

    # 9-sep-2026: 'spy' y 'gold' apuntaban a los ETF (SPY, GLD) pero se
    # mostraban con el nombre del subyacente. La cinta ponía "S&P 500 765.96"
    # cuando el índice estaba en 7673, y "Oro 399.72" con la onza a 4439 —
    # un factor de ~10 en ambos, porque un ETF no cotiza al valor de lo que
    # replica. El % de variación sí era correcto, que es lo que hacía que
    # colara. Ahora los siete son lo que dicen ser: índice o futuro real,
    # igual que ^VIX, CL=F y los yields, que nunca estuvieron mal.
    TICKERS = {
        'vix':  ('^VIX',     'VIX',       'volatility'),
        'spy':  ('^GSPC',    'S&P 500',   'equity'),
        'oil':  ('CL=F',     'Petróleo',  'commodity'),
        'gold': ('GC=F',     'Oro',       'commodity'),
        'tnx':  ('^TNX',     '10Y Yield', 'rate'),
        'tyx':  ('^TYX',     '30Y Yield', 'rate'),
        'dxy':  ('DX-Y.NYB', 'Dólar DXY', 'currency'),
    }

    result = {}
    try:
        symbols = [v[0] for v in TICKERS.values()]
        raw = yf.download(symbols, period='2d', interval='1d',
                          progress=False, auto_adjust=True, group_by='ticker')

        for key, (sym, label, kind) in TICKERS.items():
            try:
                closes = raw[sym]['Close'].dropna()

                if closes is None or len(closes) < 1:
                    result[key] = {'symbol': sym, 'label': label, 'kind': kind,
                                   'current': None, 'prev_close': None, 'change_pct': None}
                    continue

                current    = float(closes.iloc[-1])
                prev_close = float(closes.iloc[-2]) if len(closes) >= 2 else current
                change_pct = (current / prev_close - 1) * 100 if prev_close else 0.0

                result[key] = {
                    'symbol':     sym,
                    'label':      label,
                    'kind':       kind,
                    'current':    round(current, 2),
                    'prev_close': round(prev_close, 2),
                    'change_pct': round(change_pct, 2),
                }
            except Exception:
                result[key] = {'symbol': sym, 'label': label, 'kind': kind,
                               'current': None, 'prev_close': None, 'change_pct': None}

    except Exception as e:
        return jsonify({'error': str(e), 'prices': {}}), 500

    from datetime import datetime, timezone, timedelta
    eastern  = datetime.now(timezone(timedelta(hours=-4)))
    weekday  = eastern.weekday()
    hour     = eastern.hour + eastern.minute / 60
    market_open = (weekday < 5) and (9.5 <= hour < 16.0)

    payload = {
        'prices':      result,
        'market_open': market_open,
        'fetched_at':  datetime.utcnow().isoformat() + 'Z',
    }
    live_prices._cache = {'ts': now, 'data': payload}
    return jsonify(payload)


@app.route('/api/price-history/<ticker>')
def price_history(ticker: str):
    """Return 6-month weekly closing prices for mini charts / sparklines."""
    import yfinance as yf
    ticker = ticker.upper().strip()
    try:
        hist = yf.Ticker(ticker).history(period='6mo', interval='1wk')
        if hist.empty:
            return jsonify({'ticker': ticker, 'prices': []})
        prices = [
            {'date': str(idx.date()), 'close': round(float(row['Close']), 2)}
            for idx, row in hist.iterrows()
        ]
        return jsonify({'ticker': ticker, 'prices': prices})
    except Exception as e:
        return jsonify({'ticker': ticker, 'prices': [], 'error': str(e)})


_REGLA_CACHE: dict[tuple[str, str], dict] = {}


@app.route('/api/regla/<ticker>')
def regla_para_cualquiera(ticker):
    """«¿Y esta?»: la regla de Value US aplicada hoy a una empresa de fuera del universo
    (regla_cualquiera.py). Una consulta por empresa y día: las cuentas de la SEC no cambian
    dentro del día y así no se le pide lo mismo dos veces."""
    ticker = ticker.upper().strip()
    if not _validate_ticker(ticker):
        return jsonify({"error": f"Ticker inválido: '{ticker}'"}), 400
    clave = (ticker, date.today().isoformat())
    if clave not in _REGLA_CACHE:
        try:
            from regla_cualquiera import veredicto
            _REGLA_CACHE[clave] = veredicto(ticker)
        except Exception as e:
            _logger.exception("regla para %s", ticker)
            return jsonify({'ticker': ticker, 'grupo': None,
                            'porque': f'ahora no se ha podido calcular ({type(e).__name__}); prueba en un rato'}), 502
    return jsonify(_REGLA_CACHE[clave])


@app.route('/api/portfolio-prices', methods=['POST'])
def portfolio_prices():
    """Precio de ahora de cada ticker, su divisa y cuánto vale en euros una unidad de cada
    divisa (`a_eur`). «Qué hacer hoy» pasa los pesos a acciones y euros con esto, en el
    navegador: la cartera no sale de ahí. Londres cotiza en peniques (GBp): su cambio va
    ya dividido entre 100. Sin cambio para una divisa, no se inventa: queda fuera."""
    import yfinance as yf
    data = request.get_json(silent=True) or {}
    tickers = [t.upper().strip() for t in (data.get('tickers') or []) if t][:60]
    if not tickers:
        return jsonify({'prices': {}, 'divisas': {}, 'a_eur': {}})
    prices: dict[str, float] = {}
    divisas: dict[str, str] = {}
    for t in tickers:
        try:
            info = yf.Ticker(t).fast_info
            price = float(getattr(info, 'last_price', None) or 0)
            if price > 0:
                prices[t] = round(price, 4)
                divisas[t] = str(getattr(info, 'currency', None) or '')
        except Exception:
            pass
    a_eur: dict[str, float] = {'EUR': 1.0}
    for d in sorted({d for d in divisas.values() if d and d != 'EUR'}):
        base, factor = ('GBP', 0.01) if d in ('GBp', 'GBX') else (d.upper(), 1.0)
        try:
            cambio = float(getattr(yf.Ticker(f'{base}EUR=X').fast_info, 'last_price', None) or 0)
            if cambio > 0:
                a_eur[d] = round(cambio * factor, 6)
        except Exception:
            pass
    return jsonify({'prices': prices, 'divisas': divisas, 'a_eur': a_eur})


@app.route('/api/bonds')
def bonds():
    """Bond ETF opportunities from bond_scanner.py output."""
    import json as _json
    p = DOCS / 'bonds_opportunities.csv'
    if not p.exists():
        return jsonify({'data': [], 'count': 0, 'error': 'bonds_opportunities.csv not found'})
    try:
        df = pd.read_csv(p)
        records = _json.loads(df.to_json(orient='records'))
        return jsonify({'data': records, 'count': len(records)})
    except Exception as e:
        return jsonify({'data': [], 'count': 0, 'error': str(e)})


@app.route('/api/preferred-stocks')
def preferred_stocks():
    """Preferred stocks from bond_scanner.py output."""
    import json as _json
    p = DOCS / 'preferred_stocks.csv'
    if not p.exists():
        return jsonify({'data': [], 'count': 0, 'error': 'preferred_stocks.csv not found'})
    try:
        df = pd.read_csv(p)
        records = _json.loads(df.to_json(orient='records'))
        return jsonify({'data': records, 'count': len(records)})
    except Exception as e:
        return jsonify({'data': [], 'count': 0, 'error': str(e)})


@app.route('/api/commodities')
def commodities():
    """Commodity ETF opportunities from commodity_scanner.py output."""
    import json as _json
    p = DOCS / 'commodity_opportunities.csv'
    if not p.exists():
        return jsonify({'data': [], 'count': 0, 'error': 'commodity_opportunities.csv not found'})
    try:
        df = pd.read_csv(p)
        records = _json.loads(df.to_json(orient='records'))
        return jsonify({'data': records, 'count': len(records)})
    except Exception as e:
        return jsonify({'data': [], 'count': 0, 'error': str(e)})


# ─────────────────────────────────────────────────────────────────────────────
# ADMIN — solo accesible por el owner (user_id hardcoded)
# ─────────────────────────────────────────────────────────────────────────────

_ADMIN_USER_ID = '3da8acd3-0b70-43c7-9684-6da77fbc6cfa'


def _admin_only():
    """Returns (user_id, error_response). error_response is None if authorized."""
    token = request.headers.get('Authorization', '').removeprefix('Bearer ').strip()
    if not token:
        return None, (jsonify({'error': 'unauthorized'}), 401)
    user_id = _extract_jwt_sub(token)
    if user_id != _ADMIN_USER_ID:
        return None, (jsonify({'error': 'forbidden'}), 403)
    return user_id, None


def _supabase_admin_get(path: str, params: str = '') -> list[dict]:
    """GET against Supabase REST API using service role key."""
    import requests as _req
    url_base = (os.environ.get('SUPABASE_URL') or SUPABASE_URL or '').rstrip('/')
    svc_key = os.environ.get('SUPABASE_SERVICE_ROLE_KEY', '')
    if not url_base or not svc_key:
        return []
    url = f"{url_base}/rest/v1/{path}"
    if params:
        url += f"?{params}"
    headers = {
        'apikey': svc_key,
        'Authorization': f'Bearer {svc_key}',
        'Accept': 'application/json',
        'Prefer': 'count=exact',
    }
    try:
        r = _req.get(url, headers=headers, timeout=10)
        r.raise_for_status()
        return r.json() if isinstance(r.json(), list) else []
    except Exception as e:
        _logger.warning("supabase_admin_get %s → %s", path, e)
        return []


@app.route('/api/admin/usage', methods=['GET'])
def admin_usage():
    """Admin dashboard: registered users, portfolio usage, ticker searches."""
    _, err = _admin_only()
    if err:
        return err

    import json as _json
    from collections import Counter

    url_base = (os.environ.get('SUPABASE_URL') or SUPABASE_URL or '').rstrip('/')
    svc_key = os.environ.get('SUPABASE_SERVICE_ROLE_KEY', '')

    # ── registered users (auth.users via admin endpoint) ──────────────────────
    registered_users = []
    _debug: dict = {'url_base': bool(url_base), 'svc_key': bool(svc_key)}
    if url_base and svc_key:
        import requests as _req
        try:
            r = _req.get(
                f"{url_base}/auth/v1/admin/users?per_page=100",
                headers={'apikey': svc_key, 'Authorization': f'Bearer {svc_key}'},
                timeout=10,
            )
            _debug['auth_status'] = r.status_code
            if r.ok:
                data = r.json()
                _debug['auth_raw_keys'] = list(data.keys()) if isinstance(data, dict) else type(data).__name__
                users_list = data.get('users', data) if isinstance(data, dict) else data
                _debug['users_found'] = len(users_list)
                registered_users = [
                    {
                        'user_id': u.get('id'),
                        'email': u.get('email'),
                        'created_at': u.get('created_at'),
                        'last_sign_in': u.get('last_sign_in_at'),
                        'confirmed': bool(u.get('email_confirmed_at')),
                    }
                    for u in users_list
                ]
            else:
                _debug['auth_error'] = r.text[:300]
        except Exception as e:
            _debug['auth_exception'] = str(e)
            _logger.warning("admin/users fetch → %s", e)

    # ── personal portfolio positions ───────────────────────────────────────────
    positions = _supabase_admin_get(
        'personal_portfolio_positions',
        'select=user_id,ticker,created_at&order=created_at.desc&limit=500',
    )
    positions_by_user: dict[str, dict] = {}
    for p in positions:
        uid = p.get('user_id', '')
        if uid not in positions_by_user:
            positions_by_user[uid] = {'count': 0, 'tickers': [], 'last_activity': ''}
        positions_by_user[uid]['count'] += 1
        positions_by_user[uid]['tickers'].append(p.get('ticker', ''))
        ts = p.get('created_at', '')
        if ts > positions_by_user[uid]['last_activity']:
            positions_by_user[uid]['last_activity'] = ts

    portfolio_stats = [
        {
            'user_id': uid,
            'positions': v['count'],
            'tickers': list(dict.fromkeys(v['tickers'])),  # unique, preserves order
            'last_activity': v['last_activity'],
        }
        for uid, v in sorted(positions_by_user.items(), key=lambda x: x[1]['last_activity'], reverse=True)
    ]

    # ── trade journal entries ──────────────────────────────────────────────────
    journal = _supabase_admin_get(
        'trade_journal',
        'select=user_id,ticker,created_at&order=created_at.desc&limit=500',
    )
    journal_by_user: dict[str, int] = {}
    for j in journal:
        uid = j.get('user_id', '')
        journal_by_user[uid] = journal_by_user.get(uid, 0) + 1

    # ── enrich registered users with activity ─────────────────────────────────
    for u in registered_users:
        uid = u['user_id']
        ps = positions_by_user.get(uid, {})
        u['positions'] = ps.get('count', 0)
        u['tickers'] = list(dict.fromkeys(ps.get('tickers', [])))
        u['last_portfolio_activity'] = ps.get('last_activity', '')
        u['journal_entries'] = journal_by_user.get(uid, 0)

    # ── global totals ──────────────────────────────────────────────────────────
    all_tickers = [p.get('ticker', '') for p in positions if p.get('ticker')]
    ticker_frequency = Counter(all_tickers).most_common(20)

    # ── gasto de Claude ────────────────────────────────────────────────────────
    # Con varios usuarios usando la app (self-signup, 25-ago-2026) tiene sentido
    # que quien paga la factura lo vea aquí, en el mismo sitio donde ya ve quién
    # usa la app — en vez de mirar Railway o el JSON del repo a mano.
    claude_budget = None
    claude_desglose = None
    try:
        from claude_budget import estado_alerta, desglose
        claude_budget = estado_alerta()
        claude_desglose = desglose()
    except Exception as e:
        _logger.warning("admin/usage: no se pudo leer claude_budget → %s", e)

    return jsonify({
        'registered_users': registered_users,
        'total_users': len(registered_users),
        'total_positions': len(positions),
        'total_journal_entries': len(journal),
        'portfolio_by_user': portfolio_stats,
        'top_tickers': [{'ticker': t, 'count': c} for t, c in ticker_frequency],
        'claude_budget': claude_budget,
        'claude_desglose': claude_desglose,
        '_debug': _debug,
    })


# ─────────────────────────────────────────────────────────────────────────────


@app.route('/api/political-signals')
def get_political_signals():
    """Devuelve señales políticas: trades del Congreso, contratos gov, EOs."""
    path = DOCS / 'political_signals.json'
    if not path.exists():
        return jsonify([])
    try:
        signals = json.loads(path.read_text())
        source_type = request.args.get('source_type')
        if source_type:
            signals = [s for s in signals if s.get('source_type') == source_type.upper()]
        sig_type = request.args.get('type')
        if sig_type:
            signals = [s for s in signals if s.get('signal_type') == sig_type.upper()]
        ticker = request.args.get('ticker', '').upper()
        if ticker:
            signals = [s for s in signals if ticker in (s.get('tickers') or [])]
        limit = int(request.args.get('limit', 100))
        return jsonify(signals[:limit])
    except Exception as e:
        return jsonify({'error': str(e)}), 500


if __name__ == '__main__':
    import sys
    port = int(os.environ.get('PORT', sys.argv[1] if len(sys.argv) > 1 else 5002))
    print(f"\n🚀 Ticker Analyzer API en http://localhost:{port}")
    print("   /api/analyze/AAPL  |  /api/tickers  |  /api/health\n")
    app.run(host='0.0.0.0', port=port, debug=False)
