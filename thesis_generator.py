#!/usr/bin/env python3
"""
THESIS GENERATOR
Genera tesis de inversión completas para cada ticker candidato
basándose en análisis técnico, fundamental, sector, y catalizadores
"""
import pandas as pd
import json
import math
import re
from pathlib import Path
from datetime import datetime

from contexto_casa import contexto_para_prompt
from value_bands import anios_de_historia


def _texto_o_nada(valor):
    """Un hueco del CSV llega como NaN, y en un prompt NaN se lee como dato."""
    if valor is None or valor != valor or str(valor).strip() == '':
        return None
    return str(valor).strip()


def _tesis_completa(texto) -> bool:
    """Una tesis cortada por max_tokens acaba a media frase y sin Conclusión.

    claude_chat devuelve el texto aunque se haya cortado, así que 75 de las 76
    tesis con IA de theses.json terminaban sin veredicto y casi sin riesgos."""
    t = (texto or '').strip()
    return bool(t) and 'conclusi' in t.lower() and t[-1] in '.!?)*"%'


# 10-nov-2026: la tesis de PGR decía «clasificada OBSERVAR, no PRIORIDAD» con la
# etiqueta de Prioridad al lado, y la de BRO concluía «vigilar reconquista de medias
# móviles antes de entrar; la compra tiene sentido a $60». Una ficha que contradice a
# la lista hace que no te fíes de ninguna de las dos, y el usuario no compra por
# niveles técnicos (vende a precio objetivo por valoración).
_TECNICO = re.compile(r'medias?\s+m[oó]vil|reconquist|ruptura|\bstops?\b|stop[\s-]?loss|'
                      r'confirmaci[oó]n\s+t[eé]cnica|se[nñ]al\s+t[eé]cnica|'
                      r'(?:soporte|resistencia)s?\s+(?:en|de|a|t[eé]cnic)', re.I)
_PRECIO_DE_ENTRADA = re.compile(r'(?:compr|entr)\w*[^.\n]{0,50}?(?:\ba|por debajo de|bajo|menos de)\s+\$\s?\d', re.I)


def tesis_contradice_a_la_casa(texto: str, row: dict) -> str | None:
    """Motivo por el que una tesis de Value US no se puede publicar; None si vale."""
    grupo = str(row.get('value_grupo') or '').upper()
    if grupo not in ('PRIORIDAD', 'OBSERVAR'):
        return None
    if grupo == 'PRIORIDAD' and re.search(r'\bOBSERVAR\b', texto, re.I):
        return 'dice OBSERVAR y la casa la tiene en PRIORIDAD'
    if grupo == 'OBSERVAR' and re.search(r'(?:clasificad[ao]|est[aá]|es)\s+(?:como\s+|en\s+)?PRIORIDAD\b', texto, re.I):
        return 'dice PRIORIDAD y la casa la tiene en OBSERVAR'
    m = re.search(r'conclusi[oó]n\s*:?\s*\**([\s\S]*)', texto, re.I)
    conclusion = m.group(1) if m else ''
    if _TECNICO.search(conclusion):
        return 'pone condiciones técnicas en la conclusión'
    if _PRECIO_DE_ENTRADA.search(conclusion):
        return 'se inventa un precio de entrada'
    return None


def _tickers_publicados_us() -> set[str] | None:
    """Los US que la web enseña (los que pasan el gate de Claude).

    None = no hay lista fiable, no se restringe nada."""
    p = Path("docs/value_opportunities_filtered.csv")
    try:
        t = pd.read_csv(p, usecols=['ticker'])['ticker'].astype(str).tolist()
    except Exception:
        return None
    return set(t) or None


def _fmt_fund_score(val) -> str:
    """fundamental_score para el prompt de la IA: nunca un número inventado.

    Sin datos se emite vacío (None → NaN al leer el CSV). Se sigue tratando el
    50.0 como ausente por compatibilidad: es el centinela que usaba el scorer
    hasta el 7-ago-2026 y que arrastran los CSV ya publicados y el histórico.
    Sin esto el prompt recibía literalmente "nan/100".
    """
    if val is None:
        return 'SIN DATOS REALES'
    try:
        f = float(val)
    except (TypeError, ValueError):
        return 'SIN DATOS REALES'
    if math.isnan(f) or abs(f - 50.0) < 0.01:
        return 'SIN DATOS REALES'
    return f'{val}/100'


class ThesisGenerator:
    """Genera tesis de inversión narrativas a partir de datos"""

    def __init__(self, use_ai=False):
        self.csv_5d = None
        self.vcp_data = None
        self.ai_client = None
        self._publicados_us = _tickers_publicados_us()
        # TIKR Pro enrichment data (optional — silently skip if missing)
        self._tikr_data: dict = {}
        tikr_path = Path("docs/tikr_earnings_data.json")
        if tikr_path.exists():
            try:
                raw = json.loads(tikr_path.read_text())
                self._tikr_data = raw.get('data', {})
                print(f"✅ TIKR data loaded: {len(self._tikr_data)} tickers")
            except Exception:
                pass
        # Load Cerebro IA per-ticker signals (optional — silently skip if missing)
        self._cerebro_map: dict = {}
        cerebro_csv = Path("docs/cerebro_ticker_signals.csv")
        if cerebro_csv.exists():
            try:
                cdf = pd.read_csv(cerebro_csv)
                for _, r in cdf.iterrows():
                    t = str(r.get("ticker", "")).upper()
                    self._cerebro_map[t] = {
                        "signal":    str(r.get("cerebro_signal", "")),
                        "score_adj": r.get("cerebro_score_adj", 0),
                        "reason":    str(r.get("cerebro_reason", "")),
                    }
                print(f"✅ Cerebro IA signals loaded: {len(self._cerebro_map)} tickers")
            except Exception:
                pass
        if use_ai:
            try:
                import os
                if not os.environ.get('GROQ_API_KEY'):
                    print("⚠️ GROQ_API_KEY not set, using templates")
                else:
                    from groq import Groq
                    from groq_utils import groq_chat as _groq_chat
                    self.ai_client = Groq()
                    self._groq_chat = _groq_chat
                    print("✅ AI narratives enabled (Groq Llama 3.3 70B + fallback)")
            except Exception as e:
                print(f"⚠️ AI not available ({e}), using templates")

    def load_data(self):
        """Carga datos del CSV 5D y VCP scan"""
        # Cargar 5D CSV
        csv_path = Path("docs/super_opportunities_5d_complete.csv")
        if csv_path.exists():
            self.csv_5d = pd.read_csv(csv_path)
            print(f"✅ CSV 5D cargado: {len(self.csv_5d)} tickers")
        else:
            print("❌ CSV 5D no encontrado")
            return False

        # Cargar VCP data — el pipeline actual escribe docs/reports/vcp/latest.csv
        # (los directorios vcp_scan_* son el formato antiguo: el único que queda
        # es de jul-2025 y este loader estuvo un año usándolo sin que se notara)
        vcp_dir = Path("docs/reports/vcp")
        vcp_latest = vcp_dir / "latest.csv"
        if vcp_latest.exists():
            self.vcp_data = pd.read_csv(vcp_latest)
            print(f"✅ VCP data cargado: {len(self.vcp_data)} tickers (latest.csv)")
        elif vcp_dir.exists():
            scan_dirs = sorted([d for d in vcp_dir.iterdir() if d.is_dir() and d.name.startswith("vcp_scan_")])
            if scan_dirs:
                latest_scan = scan_dirs[-1]
                vcp_csv = latest_scan / "data.csv"
                if vcp_csv.exists():
                    self.vcp_data = pd.read_csv(vcp_csv)
                    print(f"✅ VCP data cargado: {len(self.vcp_data)} tickers ({latest_scan.name})")

        return True

    def generate_thesis(self, ticker):
        """Genera tesis completa para un ticker desde CSV 5D"""
        if self.csv_5d is None:
            self.load_data()

        # Buscar ticker en datos 5D
        row_5d = self.csv_5d[self.csv_5d['ticker'] == ticker]
        if row_5d.empty:
            return {"error": f"Ticker {ticker} no encontrado en 5D data"}

        row_5d = row_5d.iloc[0].to_dict()

        # Buscar en VCP data
        vcp_row = None
        if self.vcp_data is not None:
            vcp_match = self.vcp_data[self.vcp_data['ticker'] == ticker]
            if not vcp_match.empty:
                vcp_row = vcp_match.iloc[0].to_dict()

        return self.generate_thesis_from_row(row_5d, vcp_row)

    def generate_thesis_from_row(self, row_dict, vcp_row=None):
        """Genera tesis a partir de un dict normalizado (no requiere CSV 5D)"""
        ticker = row_dict.get('ticker', '')
        return {
            "ticker": ticker,
            "generated_at": datetime.now().isoformat(),
            "overview": self._generate_overview(row_dict),
            "technical": self._analyze_technical(row_dict, vcp_row),
            "fundamental": self._analyze_fundamental(row_dict),
            "catalysts": self._analyze_catalysts(row_dict),
            "thesis_narrative": self._generate_narrative(row_dict, vcp_row),
            "rating": self._calculate_rating(row_dict, vcp_row),
            "raw_data": {"5d": row_dict, "vcp": vcp_row}
        }

    def _normalize_value_row(self, record, fund_row=None):
        """Convierte un record de value/momentum_opportunities al formato esperado por los métodos de análisis"""
        import ast

        # Parsear detail blobs de fundamental_scores (son Python dicts, no JSON)
        health, earnings, growth = {}, {}, {}
        if fund_row is not None:
            for col, target in [('health_details', health), ('earnings_details', earnings), ('growth_details', growth)]:
                raw = fund_row.get(col, '')
                if raw and str(raw) not in ('', 'nan'):
                    try:
                        target.update(ast.literal_eval(str(raw)))
                    except (ValueError, SyntaxError):
                        pass

        roe_pct = health.get('roe_pct')
        rev_growth = growth.get('revenue_growth_yoy')
        profit_margin = earnings.get('profit_margin_pct')
        op_margin = health.get('operating_margin_pct')
        debt_eq = health.get('debt_to_equity')
        current_ratio = health.get('current_ratio')

        value_score = float(record.get('value_score', record.get('momentum_score', 0)) or 0)
        sector_bonus = float(record.get('sector_bonus', 0) or 0)
        source = record.get('_source', 'value')

        def _safe_float(val, default=0):
            if val is None or str(val).lower() in ('nan', 'none', ''):
                return default
            try:
                return float(val)
            except (ValueError, TypeError):
                return default

        # Cargar datos de insiders detallados
        insider_detail = self._load_insider_detail(record.get('ticker', ''))

        return {
            'ticker': record.get('ticker', ''),
            '_source': source,
            'super_score_5d': value_score,
            'value_score': value_score,
            'vcp_score': _safe_float(record.get('vcp_score')),
            'entry_score': None,
            'fundamental_score': _safe_float(record.get('fundamental_score'), None),
            'pe_ratio': None,
            'peg_ratio': None,
            'fcf_yield': None,
            'roe': roe_pct / 100 if roe_pct is not None else None,
            'roe_pct': roe_pct,
            'revenue_growth': rev_growth / 100 if rev_growth is not None else None,
            'revenue_growth_pct': rev_growth,
            'profit_margin_pct': profit_margin,
            'operating_margin_pct': op_margin,
            'debt_to_equity': debt_eq,
            'current_ratio': current_ratio,
            'sector_name': record.get('sector', ''),
            'sector_momentum': 'improving' if sector_bonus > 0 else '',
            'sector_score': None,
            'tier_boost': sector_bonus,
            'num_whales': int(_safe_float(record.get('num_whales'))),
            'top_whales': str(record.get('top_whales', '') or ''),
            'insiders_score': _safe_float(record.get('insiders_score'), None),
            'insider_detail': insider_detail,
            'days_to_earnings': None,
            'analyst_upside': None,
            'num_analysts': 0,
            'price_target': None,
            'upside_percent': None,
            'current_price': record.get('current_price'),
            # Target prices (from fundamental_scores)
            'target_price_analyst': _safe_float(fund_row.get('target_price_analyst')) if fund_row and _safe_float(fund_row.get('target_price_analyst')) > 0 else None,
            'target_price_analyst_high': _safe_float(fund_row.get('target_price_analyst_high')) if fund_row and _safe_float(fund_row.get('target_price_analyst_high')) > 0 else None,
            'target_price_analyst_low': _safe_float(fund_row.get('target_price_analyst_low')) if fund_row and _safe_float(fund_row.get('target_price_analyst_low')) > 0 else None,
            'analyst_count': int(_safe_float(fund_row.get('analyst_count'))) if fund_row and _safe_float(fund_row.get('analyst_count')) > 0 else None,
            'analyst_recommendation': fund_row.get('analyst_recommendation') if fund_row else None,
            'analyst_upside_pct': _safe_float(fund_row.get('analyst_upside_pct')) if fund_row and _safe_float(fund_row.get('analyst_upside_pct')) != 0 else None,
            'target_price_dcf': _safe_float(fund_row.get('target_price_dcf')) if fund_row and _safe_float(fund_row.get('target_price_dcf')) > 0 else None,
            'target_price_pe': _safe_float(fund_row.get('target_price_pe')) if fund_row and _safe_float(fund_row.get('target_price_pe')) > 0 else None,
            'entry_bonus': 0,
            'sentiment': record.get('sentiment', ''),
            'mr_bonus': _safe_float(record.get('mr_bonus')),
            'eps_growth_yoy': _safe_float(record.get('eps_growth_yoy')) or None,
            'rev_growth_yoy': _safe_float(record.get('rev_growth_yoy')) or None,
            'eps_accelerating': record.get('eps_accelerating', False),
            'rev_accelerating': record.get('rev_accelerating', False),
            'eps_accel_quarters': _safe_float(record.get('eps_accel_quarters')),
            'rev_accel_quarters': _safe_float(record.get('rev_accel_quarters')),
            'financial_health_score': _safe_float(record.get('financial_health_score')),
            'earnings_quality_score': _safe_float(record.get('earnings_quality_score')),
            'growth_acceleration_score': _safe_float(record.get('growth_acceleration_score')),
            'short_percent_float': _safe_float(record.get('short_percent_float')),
            'proximity_to_52w_high': _safe_float(record.get('proximity_to_52w_high')),
            'company_name': record.get('company_name', ''),
            '_universo': record.get('_universo'),
            'why_cheap': record.get('why_cheap'),
            'why_cheap_resumen': record.get('why_cheap_resumen'),
            'entry_readiness': record.get('entry_readiness'),
            'entry_readiness_reason': record.get('entry_readiness_reason'),
            # Regla de Value US (value_bands.nota_value)
            'value_grupo': _texto_o_nada(record.get('value_grupo')),
            'value_falta': _texto_o_nada(record.get('value_falta')),
            'value_avisos': _texto_o_nada(record.get('value_avisos')),
            'per_z': _safe_float(record.get('per_z'), None),
            'per_norm': _safe_float(record.get('per_norm'), None),
            'per_mediana_10a': _safe_float(record.get('per_mediana_10a'), None),
            'per_meses': _safe_float(record.get('per_meses'), None),
            'ventas_anual_pct': _safe_float(record.get('ventas_anual_pct'), None),
            'revision_13s_pct': _safe_float(record.get('revision_13s_pct'), None),
            'upside_triangulated_pct': _safe_float(record.get('upside_triangulated_pct'), None),
            # Leído de un CSV es texto, y bool('False') es True.
            'value_dobla': str(record.get('value_dobla')).strip().lower() == 'true',
            'recorrido_propio_pct': _safe_float(record.get('recorrido_propio_pct'), None),
            'bpa_sobre_tendencia_pct': _safe_float(record.get('bpa_sobre_tendencia_pct'), None),
            # TIKR NTM multiples (enrichment, if available)
            'tikr_ntm_pe':          self._tikr_data.get(record.get('ticker', '').upper(), {}).get('multiples', {}).get('ntm_pe'),
            'tikr_ntm_ev_ebitda':   self._tikr_data.get(record.get('ticker', '').upper(), {}).get('multiples', {}).get('ntm_ev_ebitda'),
            'tikr_ntm_fcf_yield':   self._tikr_data.get(record.get('ticker', '').upper(), {}).get('multiples', {}).get('ntm_fcf_yield_pct'),
            'tikr_target_price':    self._tikr_data.get(record.get('ticker', '').upper(), {}).get('valuation_model', {}).get('target_price'),
            'tikr_irr_pct':         self._tikr_data.get(record.get('ticker', '').upper(), {}).get('valuation_model', {}).get('irr_pct'),
        }

    def _load_insider_detail(self, ticker: str) -> dict:
        """Carga datos detallados de insiders para un ticker, con recencia"""
        import json as _json

        detail = {'purchases': 0, 'recurring': False, 'recurring_count': 0,
                  'unique_insiders': 0, 'transactions': [], 'last_purchase_date': None,
                  'days_since_last': None, 'recent': False}

        today = datetime.now()

        # Recurring insiders
        recurring_path = Path("docs/recurring_insiders.csv")
        if recurring_path.exists():
            try:
                rdf = pd.read_csv(recurring_path)
                match = rdf[rdf['ticker'] == ticker]
                if not match.empty:
                    row = match.iloc[0]
                    detail['recurring'] = True
                    detail['recurring_count'] = int(row.get('purchase_count', 0))
                    detail['unique_insiders'] = int(row.get('unique_insiders', 0))
                    detail['confidence_score'] = int(row.get('confidence_score', 0))
                    last = row.get('last_purchase', '')
                    if last and str(last) != 'nan':
                        detail['last_purchase_date'] = str(last)
            except Exception:
                pass

        # Insider index (transacciones individuales)
        idx_path = Path("docs/insider_index.json")
        if idx_path.exists():
            try:
                idx = _json.load(open(idx_path))
                if ticker in idx:
                    data = idx[ticker]
                    detail['purchases'] = data.get('purchases', 0)
                    detail['sales'] = data.get('sales', 0)
                    # Solo compras (tipo P)
                    buy_txs = [t for t in data.get('transactions', [])
                               if 'P' in str(t.get('type', ''))]
                    detail['transactions'] = buy_txs[:5]
                    # Fecha más reciente
                    if buy_txs and buy_txs[0].get('date'):
                        detail['last_purchase_date'] = buy_txs[0]['date']
            except Exception:
                pass

        # Calcular recencia
        if detail['last_purchase_date']:
            try:
                last_dt = datetime.strptime(detail['last_purchase_date'], '%Y-%m-%d')
                days = (today - last_dt).days
                detail['days_since_last'] = days
                detail['recent'] = days <= 60  # < 2 meses = reciente
            except Exception:
                pass

        return detail

    def _generate_overview(self, row):
        """Overview/resumen ejecutivo"""
        source = row.get('_source', '5d')
        score = row.get('super_score_5d', 0) or 0
        tier = row.get('tier', 'N/A')
        sector = row.get('sector_name', 'N/A')
        current_price = row.get('current_price')
        target = row.get('price_target')
        upside = row.get('upside_percent')

        # Clasificación profesional por score
        if row.get('value_grupo'):
            # La nota de Value US no es una escala: OBSERVAR llega a 60 y aquí salía «Muy atractiva».
            classification = row['value_grupo'].capitalize()
            score_label = "value_score"
        elif source in ('value', 'momentum'):
            if score >= 50:
                classification = "Muy atractiva"
            elif score >= 40:
                classification = "Atractiva"
            elif score >= 30:
                classification = "Moderada"
            else:
                classification = "En observación"
            score_label = "value_score" if source == 'value' else "momentum_score"
        else:
            if score >= 80:
                classification = "Excelente"
            elif score >= 65:
                classification = "Muy buena"
            elif score >= 55:
                classification = "Buena"
            else:
                classification = "Moderada"
            score_label = "score_5d"

        return {
            "score": score,
            "score_5d": score,
            "score_label": score_label,
            "classification": classification,
            "source": source,
            "tier": tier,
            "sector": sector,
            "sector_momentum": row.get('sector_momentum', 'N/A'),
            "current_price": current_price,
            "price_target": target,
            "upside_percent": upside,
            "tier_boost": row.get('tier_boost', 0),
            "entry_bonus": row.get('entry_bonus', 0)
        }

    def _analyze_technical(self, row, vcp_row):
        """Análisis técnico detallado"""
        analysis = {
            "vcp_score": row.get('vcp_score', 0),
            "entry_score": row.get('entry_score', 0),
            "strengths": [],
            "concerns": [],
            "signals": []
        }

        # VCP Pattern Analysis
        vcp_score = row.get('vcp_score', 0)
        if vcp_score >= 85:
            analysis['strengths'].append("Patrón VCP de calidad excepcional")
            analysis['signals'].append("🟢 Setup técnico muy fuerte")
        elif vcp_score >= 70:
            analysis['strengths'].append("Buen patrón VCP")
            analysis['signals'].append("🟢 Setup técnico sólido")
        else:
            analysis['concerns'].append("Patrón VCP moderado")

        # Entry Timing
        entry_score = row.get('entry_score')
        if entry_score and entry_score >= 80:
            analysis['strengths'].append("Momento de entrada óptimo (cerca de 52w high, encima de SMAs)")
            analysis['signals'].append("🟢 Timing ideal para entrada")
        elif entry_score and entry_score >= 60:
            analysis['strengths'].append("Buen momento de entrada")
        elif entry_score and entry_score < 40:
            analysis['concerns'].append("Timing de entrada no ideal (lejos de máximos)")

        # VCP Details (si disponible)
        if vcp_row:
            stage = vcp_row.get('etapa_analisis', '')
            listo_comprar = vcp_row.get('listo_comprar', False)
            breakout = vcp_row.get('breakout_potential', 0)
            contracciones = vcp_row.get('num_contracciones', 0)

            analysis['stage'] = stage
            analysis['ready_to_buy'] = listo_comprar
            analysis['breakout_potential'] = breakout
            analysis['num_contractions'] = contracciones

            if stage == "Stage 2 Strong":
                analysis['strengths'].append("En Stage 2 (fase de tendencia alcista ideal)")
                analysis['signals'].append("🟢 Stage 2 confirmado")

            if listo_comprar:
                analysis['signals'].append("✅ SEÑAL DE COMPRA activada")

            if contracciones >= 15:
                analysis['strengths'].append(f"Patrón maduro ({contracciones} contracciones)")
            elif contracciones >= 10:
                analysis['strengths'].append(f"Buen número de contracciones ({contracciones})")

        return analysis

    def _analyze_fundamental(self, row):
        """Análisis fundamental detallado"""
        analysis = {
            "valuation_rating": "N/A",
            "profitability_rating": "N/A",
            "growth_rating": "N/A",
            "health_rating": "N/A",
            "strengths": [],
            "concerns": []
        }

        # Valoración
        peg = row.get('peg_ratio')
        pe = row.get('pe_ratio')
        if peg and peg < 1.0:
            analysis['valuation_rating'] = "⭐⭐⭐⭐⭐ Infravalorada"
            analysis['strengths'].append(f"PEG {peg:.2f} - muy atractiva según crecimiento")
        elif peg and peg < 2.0:
            analysis['valuation_rating'] = "⭐⭐⭐ Razonable"
            analysis['strengths'].append(f"PEG {peg:.2f} - valoración justa")
        elif peg and peg >= 2.5:
            analysis['valuation_rating'] = "⭐ Cara"
            analysis['concerns'].append(f"PEG {peg:.2f} - cara respecto a crecimiento")

        # Rentabilidad
        roe = row.get('roe')
        if roe:
            roe_pct = roe * 100
            if roe_pct > 20:
                analysis['profitability_rating'] = "⭐⭐⭐⭐⭐ Excelente"
                analysis['strengths'].append(f"ROE {roe_pct:.1f}% - rentabilidad excepcional")
            elif roe_pct > 15:
                analysis['profitability_rating'] = "⭐⭐⭐⭐ Buena"
                analysis['strengths'].append(f"ROE {roe_pct:.1f}% - buena rentabilidad")
            elif roe_pct > 10:
                analysis['profitability_rating'] = "⭐⭐⭐ Moderada"
            else:
                analysis['profitability_rating'] = "⭐⭐ Baja"
                analysis['concerns'].append(f"ROE {roe_pct:.1f}% - rentabilidad baja")

        # Crecimiento
        rev_growth = row.get('revenue_growth')
        if rev_growth:
            growth_pct = rev_growth * 100
            if growth_pct > 20:
                analysis['growth_rating'] = "⭐⭐⭐⭐⭐ Fuerte"
                analysis['strengths'].append(f"Crecimiento de ingresos {growth_pct:.1f}% - muy fuerte")
            elif growth_pct > 10:
                analysis['growth_rating'] = "⭐⭐⭐⭐ Sólido"
                analysis['strengths'].append(f"Crecimiento de ingresos {growth_pct:.1f}% - sólido")
            elif growth_pct > 5:
                analysis['growth_rating'] = "⭐⭐⭐ Moderado"
            elif growth_pct > 0:
                analysis['growth_rating'] = "⭐⭐ Lento"
            else:
                analysis['concerns'].append("Ingresos en contracción")

        # Cash Flow
        fcf_yield = row.get('fcf_yield')
        if fcf_yield and fcf_yield > 5:
            analysis['strengths'].append(f"FCF Yield {fcf_yield:.1f}% - fuerte generación de caja")
        elif fcf_yield and fcf_yield > 2:
            analysis['strengths'].append(f"FCF Yield {fcf_yield:.1f}% - buena caja")

        # Analistas
        num_analysts = row.get('num_analysts', 0)
        analyst_upside = row.get('analyst_upside')
        if num_analysts > 10:
            if analyst_upside and analyst_upside > 15:
                analysis['strengths'].append(f"{num_analysts} analistas con upside medio de +{analyst_upside:.0f}%")
            elif analyst_upside and analyst_upside < -10:
                analysis['concerns'].append(f"{num_analysts} analistas ven downside de {analyst_upside:.0f}%")

        return analysis

    def _analyze_catalysts(self, row):
        """Catalizadores y contexto"""
        catalysts = {
            "sector": [],
            "institutional": [],
            "insiders": [],
            "earnings": []
        }

        # Sector
        sector_name = row.get('sector_name', '')
        sector_momentum = row.get('sector_momentum', '')
        sector_score = row.get('sector_score') or 0
        tier_boost = row.get('tier_boost', 0) or 0

        if sector_name:
            if sector_momentum == 'improving' and tier_boost > 0:
                catalysts['sector'].append(f"Sector {sector_name} con momentum mejorando (score {sector_score:.0f}, bonus +{tier_boost})")
            elif sector_momentum == 'improving':
                catalysts['sector'].append(f"Sector {sector_name} con momentum mejorando")
            elif sector_momentum == 'declining':
                catalysts['sector'].append(f"Sector {sector_name} con momentum declinando")

        # Institucionales
        num_whales = row.get('num_whales', 0)
        top_whales = row.get('top_whales', '')
        if num_whales > 0:
            catalysts['institutional'].append(f"{num_whales} grandes inversores institucionales: {top_whales}")
        else:
            catalysts['institutional'].append("Sin posiciones institucionales significativas identificadas")

        # Insiders — detalle real
        insider_score = row.get('insiders_score', 0) or 0
        insider_detail = row.get('insider_detail', {})
        purchases = insider_detail.get('purchases', 0)
        recurring = insider_detail.get('recurring', False)
        recurring_count = insider_detail.get('recurring_count', 0)
        unique_ins = insider_detail.get('unique_insiders', 0)
        transactions = insider_detail.get('transactions', [])

        if recurring and recurring_count > 0:
            catalysts['insiders'].append(
                f"Compras recurrentes: {recurring_count} compras de {unique_ins} insider(s) — patrón consistente de acumulación")
        if purchases > 0:
            catalysts['insiders'].append(f"{purchases} compras de insiders registradas")
            if transactions:
                for tx in transactions[:3]:
                    role = tx.get('insider', '')
                    qty = tx.get('qty', 0)
                    price = tx.get('price', 0)
                    date = tx.get('date', '')
                    if qty and price:
                        amount = qty * price
                        catalysts['insiders'].append(f"  → {role}: ${amount:,.0f} el {date}")
        if not catalysts['insiders']:
            if insider_score >= 60:
                catalysts['insiders'].append(f"Actividad de insiders positiva (score {insider_score:.0f}/100)")
            else:
                catalysts['insiders'].append("Sin compras significativas de insiders recientes")

        # Earnings
        days_to_earnings = row.get('days_to_earnings')
        if days_to_earnings and not pd.isna(days_to_earnings):
            days = int(days_to_earnings)
            if 0 <= days <= 7:
                catalysts['earnings'].append(f"Earnings en {days} días — evento cercano, considerar riesgo")
            elif days > 0:
                catalysts['earnings'].append(f"Próximo earnings en {days} días")

        return catalysts

    def _cerebro_context(self, ticker: str, solo_dato: bool = False) -> str:
        """Returns a Cerebro IA context block for the AI prompt, or empty string."""
        c = self._cerebro_map.get(str(ticker).upper())
        if not c or not c.get("signal"):
            return ""
        signal   = c["signal"]
        adj      = c["score_adj"]
        reason   = c["reason"]
        adj_str  = f"+{adj}" if adj > 0 else str(adj)
        if solo_dato:
            # En Value US no ajusta la nota y sus señales, medidas, no separan.
            return (
                f"\nCEREBRO IA (un dato más; medidas, sus señales no han separado ganadoras de perdedoras):\n"
                f"- Señal: {signal}\n"
                f"- Razones detectadas: {reason}\n"
            )
        return (
            f"\nCEREBRO IA (sistema de agentes proactivo):\n"
            f"- Señal: {signal} (ajuste score: {adj_str} pts)\n"
            f"- Razones detectadas: {reason}\n"
            f"- IMPORTANTE: si la señal es AVOID o EXIT, destaca los riesgos en la conclusión.\n"
            f"  Si es CONFIRM o WATCH, refuerza la tesis con esta confluencia de señales.\n"
        )

    @staticmethod
    def _pe_ntm(ticker: str, d: dict):
        from owner_earnings import pe_ntm_de_ticker
        return pe_ntm_de_ticker(ticker, d)

    def _divisa_de_las_cuentas(self, ticker: str, d: dict) -> tuple:
        """(divisa de las cuentas de TIKR, aviso para el prompt o None).

        Las cifras de TIKR van en la divisa de la empresa y por acción
        ordinaria; el precio que ve el modelo es el del ADR. Escribirlas con «$»
        hacía que un objetivo de 45 EUR se leyera como 45 USD junto a un precio
        de 30 USD.
        """
        from owner_earnings import _divisas_del_ticker, conversion_de_ticker, divisas_distintas
        cuentas, precio = _divisas_del_ticker(ticker)
        ccy = cuentas or ((d.get('price') or {}).get('curr') or None)
        if not divisas_distintas(ticker):
            return ccy, None
        conv = conversion_de_ticker(ticker, d)
        if not conv:
            return ccy, (f"- DIVISA: las cifras de TIKR van en {cuentas} y el precio en {precio}; "
                         f"no hay conversión fiable, NO compares estos importes con el precio.")
        f = conv['factor']
        por_adr = []
        eps = (d.get('multiples') or {}).get('ntm_eps')
        if eps:
            por_adr.append(f"EPS NTM {float(eps) * f:.2f}")
        objetivo = (d.get('valuation_model') or {}).get('target_price')
        if objetivo:
            por_adr.append(f"objetivo TIKR {float(objetivo) * f:.2f}")
        equivalente = f" Equivalente por ADR en {precio}: {', '.join(por_adr)}." if por_adr else ""
        n = conv['adr_por_accion']
        equiv_adr = ("1 ADR = 1 acción" if n == 1 else
                     f"1 ADR = {1 / n:g} acciones" if n < 1 else f"1 ADR = 1/{n:g} acción")
        return ccy, (f"- DIVISA: las cifras de TIKR van en {cuentas} y por acción ordinaria; el precio es el "
                     f"del ADR en {precio} ({equiv_adr}, 1 {cuentas} = {conv['fx']:g} {precio}).{equivalente}")

    def _tikr_context(self, ticker: str) -> str:
        """Returns a TIKR Pro context block for the AI prompt, or empty string."""
        d = self._tikr_data.get(str(ticker).upper()) or self._tikr_data.get(str(ticker))
        if not d:
            return ""

        lines = ["\nTIKR PRO DATA (NTM multiples + historial financiero):"]
        ccy, nota = self._divisa_de_las_cuentas(ticker, d)
        mon = f" {ccy}" if ccy else ""
        if nota:
            lines.append(nota)

        # NTM multiples
        m = d.get('multiples', {})
        if m:
            parts = []
            if m.get('ntm_ev_ebitda'):
                parts.append(f"EV/EBITDA NTM={m['ntm_ev_ebitda']}x")
            pe_ntm = self._pe_ntm(ticker, d)
            if pe_ntm:
                parts.append(f"P/E NTM={pe_ntm}x")
            if m.get('ntm_fcf_yield_pct'):
                parts.append(f"FCF Yield NTM={m['ntm_fcf_yield_pct']}%")
            if m.get('ntm_ev_revenue'):
                parts.append(f"EV/Revenue NTM={m['ntm_ev_revenue']}x")
            if m.get('ntm_eps'):
                parts.append(f"EPS NTM={m['ntm_eps']}{mon}")
            if parts:
                lines.append("- Múltiplos NTM: " + " | ".join(parts))

        # Valuation model (TIKR DCF / IRR)
        vm = d.get('valuation_model', {})
        if vm.get('target_price'):
            irr = f", IRR={vm['irr_pct']}%" if vm.get('irr_pct') else ""
            lines.append(f"- Modelo valoración TIKR: target {vm['target_price']:.2f}{mon}{irr}")
        if vm.get('revenue_cagr'):
            cagr = vm['revenue_cagr']
            parts = [f"{k}={v}%" for k, v in sorted(cagr.items())]
            lines.append(f"- CAGR ingresos (modelo): {', '.join(parts)}")

        # Historical financials (last 5 years)
        fh = d.get('financials_history', {})
        metrics = fh.get('metrics', {})
        years = sorted(fh.get('annual_years', []), reverse=True)[:5]
        if years and metrics:
            def _hist_line(key, label, pct=False):
                vals = metrics.get(key, {})
                if not vals:
                    return None
                # JSON keys are strings; year list may contain ints or strings
                parts = [f"{y}: {vals.get(str(y), vals.get(y)):.1f}{'%' if pct else 'M'}"
                         for y in years if vals.get(str(y), vals.get(y)) is not None]
                return f"- {label}: {' | '.join(parts)}" if parts else None

            for line in filter(None, [
                _hist_line('total_revenue',      f'Ingresos (M{mon})'),
                _hist_line('ebitda',             f'EBITDA (M{mon})'),
                _hist_line('ebitda_margin_pct',  'Margen EBITDA', pct=True),
                _hist_line('net_margin_pct',     'Margen neto', pct=True),
                _hist_line('roe_pct',            'ROE', pct=True),
            ]):
                lines.append(line)

            rc = fh.get('revenue_cagr', {})
            if rc:
                cagr_parts = [f"{k}={v}%" for k, v in sorted(rc.items())]
                lines.append(f"- Revenue CAGR real: {', '.join(cagr_parts)}")

        # Top institutional shareholders
        sh = d.get('shareholders', {})
        top = sh.get('top_holders', [])[:3]
        if top:
            holder_strs = [f"{h['name']} ({h.get('pct_of_shares', '?')}%)" for h in top if h.get('name')]
            if holder_strs:
                lines.append(f"- Top accionistas institucionales: {', '.join(holder_strs)}")

        # Recent filings / earnings releases
        rp = d.get('reports', {})
        releases = rp.get('earnings_releases', [])
        filings  = rp.get('sec_filings', [])
        if releases:
            r0 = releases[0]
            lines.append(f"- Último earnings release: {r0.get('form_name','')} ({r0.get('release_date','')})")
        if filings:
            recent_f = [f"{f['form_type']} {f.get('period_end','')}" for f in filings[:2] if f.get('form_type')]
            if recent_f:
                lines.append(f"- Filings recientes: {', '.join(recent_f)}")

        # Analyst consensus estimates (forward)
        ae = d.get('analyst_estimates', {})
        fwd = ae.get('forward', {})
        rev_flag = ae.get('revision_flag', '')
        if fwd:
            rev_str = {'up': ' ↑ revisiones al alza', 'down': ' ↓ revisiones a la baja', 'stable': ''}.get(rev_flag, '')
            lines.append(f"- Estimaciones consenso analistas{rev_str}:")
            for yr in sorted(fwd.keys()):
                yr_data = fwd[yr]
                parts = []
                if yr_data.get('revenue'):
                    parts.append(f"Rev={yr_data['revenue']/1000:.1f}B{mon}")
                if yr_data.get('ebitda'):
                    parts.append(f"EBITDA={yr_data['ebitda']/1000:.1f}B{mon}")
                if yr_data.get('eps_norm'):
                    parts.append(f"EPS={yr_data['eps_norm']}{mon}")
                if yr_data.get('fcf'):
                    parts.append(f"FCF={yr_data['fcf']/1000:.1f}B{mon}")
                if parts:
                    lines.append(f"  {yr}E: {' | '.join(parts)}")

        if len(lines) == 1:
            return ""
        return "\n".join(lines) + "\n"

    def _generate_narrative(self, row, vcp_row):
        """Genera la narrativa/tesis escrita — adaptada al tipo de oportunidad"""
        source = row.get('_source', '5d')
        if source == 'value':
            if self.ai_client and self._merece_ia(row):
                try:
                    return self._narrative_value_ai(row)
                except Exception as e:
                    print(f"  ⚠️ AI fallback para {row.get('ticker', '?')}: {e}")
            return self._narrative_value(row)
        elif source == 'momentum':
            return self._narrative_momentum(row, vcp_row)
        else:
            return self._narrative_5d(row, vcp_row)

    def _merece_ia(self, row) -> bool:
        """En Value US, solo la Prioridad lleva tesis escrita por la IA: es la que se compra.
        Observar se queda con la plantilla, que dice el grupo y lo que le falta (5-dic-2026:
        unas 15 tesis al día, 3,2 $ al mes, para una lista en la que no entra dinero nuevo).
        Un US que la web no enseña (no pasó el gate), tampoco."""
        if row.get('_universo') != 'VALUE':
            return True
        if str(row.get('value_grupo') or '').upper() != 'PRIORIDAD':
            return False
        publicados = self._publicados_us
        return publicados is None or str(row.get('ticker', '')) in publicados

    def _narrative_value_ai(self, row):
        """Narrativa VALUE generada por Groq Llama — análisis real, no template"""
        ticker = row['ticker']

        # Construir contexto de datos (solo valores reales, None → "no disponible")
        def _fmt(val, suffix='', prefix=''):
            if val is None:
                return 'no disponible'
            return f'{prefix}{val}{suffix}'

        insider = row.get('insider_detail', {})
        transactions_str = ''
        for tx in insider.get('transactions', [])[:5]:
            qty = tx.get('qty', 0)
            price = tx.get('price', 0)
            if qty and price:
                transactions_str += f"\n  - {tx.get('insider', '?')}: ${qty * price:,.0f} ({tx.get('date', '?')})"

        # En Value US el grupo decide y el timing es riesgo de corto plazo: medido, dentro de
        # la lista lo que cae bajo su media descendente es lo mejor a 12 meses. La regla de
        # «ESPERAR = no comprar» dejaba en «esperar» la tesis de casi toda la PRIORIDAD.
        if row.get('value_grupo'):
            casa = ('LO QUE LA CASA YA SABE (no lo contradigas). El horizonte es de 12 meses: ESPERAR o VIGILAR '
                    'significan que el precio aún cae, no que la tesis sea mala. Dentro de esta lista, lo que cae '
                    'bajo su media descendente es lo que mejor ha salido a 12 meses. Dilo como riesgo de corto '
                    'plazo, no como motivo para no comprar:')
            regla_conclusion = ('- La causa de la caída manda sobre tu intuición: si es DETERIORO, la conclusión es evitar. '
                                'Si no: en PRIORIDAD la conclusión es comprar, salvo que los datos de arriba la desmientan '
                                '(dilo); en OBSERVAR es esperar, y di qué le falta. El estado de entrada no cambia la conclusión.\n'
                                f"- El grupo lo decide la casa con su regla y es {row.get('value_grupo')}: dilo así y no lo "
                                'recalcules con otro dato (el crecimiento de un trimestre no es el del año).\n'
                                '- La valoración que manda es la nuestra (NUESTRA VALORACIÓN, DCF, P/E justo). El consenso de '
                                'analistas es una referencia: que le vea poco recorrido no es motivo para no comprar.\n'
                                '- Ni precios de entrada ni condiciones técnicas (medias móviles, soportes, resistencias, '
                                'rupturas, stops): el inversor compra por valoración y vende al llegar al precio objetivo.')
        else:
            casa = 'LO QUE LA CASA YA SABE (no lo contradigas; si la ficha muestra ESPERAR o VIGILAR, tu conclusión no puede ser comprar ya):'
            regla_conclusion = ('- La causa de la caída manda sobre tu intuición: si es DETERIORO, la conclusión es evitar; '
                                'si el estado de entrada es ESPERAR o VIGILAR, la conclusión es esperar (di qué falta); '
                                'solo si es ENTRADA puedes decir comprar.')

        data_context = f"""TICKER: {ticker}
EMPRESA: {_fmt(row.get('company_name'))}
SECTOR: {_fmt(row.get('sector_name'))}
PRECIO ACTUAL: {_fmt(row.get('current_price'), prefix='$')}
GRUPO VALUE: {_fmt(row.get('value_grupo'))} (PRIORIDAD: ventas del último año >=10% y PER a más de 1σ bajo su media de hasta 10 años, o que nuestros modelos le vean +100% con el beneficio en su tendencia; es lo que tiene ventaja medida. Para entrar, además, el objetivo de los analistas al menos un 5% sobre el precio. OBSERVAR: barata según nuestra valoración, pero le falta eso)
PUEDE DOBLAR: {'sí: DCF y P/E propios (sin el consenso) le ven ' + _fmt(row.get('recorrido_propio_pct'), '%') + ' con el BPA a ' + _fmt(row.get('bpa_sobre_tendencia_pct'), '%') + ' de su tendencia de seis años, así que no es beneficio de pico' if row.get('value_dobla') else 'no'}
PER CONTRA SU HISTORIA: {_fmt(row.get('per_z'), 'σ')} (PER {_fmt(row.get('per_norm'))} frente a mediana de {anios_de_historia(row.get('per_meses'))} {_fmt(row.get('per_mediana_10a'))}) · VENTAS ÚLTIMO AÑO: {_fmt(row.get('ventas_anual_pct'), '%')} · LE FALTA: {_fmt(row.get('value_falta'))} · AVISOS: {_fmt(row.get('value_avisos'))}
NUESTRA VALORACIÓN (mediana de consenso, DCF y P/E): {_fmt(row.get('upside_triangulated_pct'), '%')} · CONSENSO DE BPA EN 13 SEMANAS: {_fmt(row.get('revision_13s_pct'), '%')} (un recorte fuerte es un riesgo que hay que nombrar)

FUNDAMENTALES:
- Score fundamental: {_fmt_fund_score(row.get('fundamental_score'))}
- ROE: {_fmt(row.get('roe_pct'), '%')}
- Margen operativo: {_fmt(row.get('operating_margin_pct'), '%')}
- Margen neto: {_fmt(row.get('profit_margin_pct'), '%')}
- Deuda/Capital: {_fmt(row.get('debt_to_equity'))}
- Ratio corriente: {_fmt(row.get('current_ratio'))}
- Crecimiento ingresos YoY: {_fmt(row.get('rev_growth_yoy'), '%')}
- Crecimiento EPS YoY: {_fmt(row.get('eps_growth_yoy'), '%')}
- Ingresos acelerando: {row.get('rev_accelerating', False)} ({_fmt(row.get('rev_accel_quarters'))} trimestres)
- EPS acelerando: {row.get('eps_accelerating', False)} ({_fmt(row.get('eps_accel_quarters'))} trimestres)
- Salud financiera (sub-score): {_fmt(row.get('financial_health_score'), '/100')}
- Calidad beneficios (sub-score): {_fmt(row.get('earnings_quality_score'), '/100')}
- Aceleración crecimiento (sub-score): {_fmt(row.get('growth_acceleration_score'), '/100')}

INSIDERS:
- Score insiders: {_fmt(row.get('insiders_score'), '/100')}
- Compras totales: {insider.get('purchases', 0)}
- Patrón recurrente: {insider.get('recurring', False)} ({insider.get('recurring_count', 0)} compras, {insider.get('unique_insiders', 0)} insiders)
- Última compra: {insider.get('last_purchase_date', 'no disponible')}
- Días desde última compra: {_fmt(insider.get('days_since_last'))}
- Reciente (< 60 días): {insider.get('recent', False)}
- Transacciones:{transactions_str if transactions_str else ' ninguna registrada'}

VALORACIÓN / TARGETS:
- Target analistas (consenso): {_fmt(row.get('target_price_analyst'), prefix='$')}
- Target analistas alto: {_fmt(row.get('target_price_analyst_high'), prefix='$')}
- Target analistas bajo: {_fmt(row.get('target_price_analyst_low'), prefix='$')}
- Num. analistas: {_fmt(row.get('analyst_count'))}
- Recomendación: {_fmt(row.get('analyst_recommendation'))}
- Upside analistas: {_fmt(row.get('analyst_upside_pct'), '%')}
- Valor DCF: {_fmt(row.get('target_price_dcf'), prefix='$')}
- Valor P/E justo: {_fmt(row.get('target_price_pe'), prefix='$')}

CONTEXTO MERCADO:
- Distancia máx. 52 semanas: {_fmt(row.get('proximity_to_52w_high'), '%')}
- Short interest: {_fmt(row.get('short_percent_float'), '% del float')}
- Flujo opciones: {_fmt(row.get('sentiment'))}
{self._cerebro_context(ticker, solo_dato=bool(row.get('value_grupo')))}{self._tikr_context(ticker)}
{casa}
{contexto_para_prompt(row)}

Eres un analista de inversión value/GARP profesional (estilo Peter Lynch).
Escribe una tesis de inversión breve y accionable en español basada EXCLUSIVAMENTE en los datos anteriores.

REGLAS ESTRICTAS:
- Usa SOLO los datos proporcionados. NUNCA inventes cifras, ratios, o hechos.
- Si un dato dice "no disponible", menciónalo honestamente como limitación.
- Si fundamental_score = 50.0, indica que no hay datos fundamentales reales.
- Conecta las señales entre sí cuando sea posible (ej: insiders comprando + mejora de márgenes).
- Si hay datos TIKR Pro, úsalos para contextualizar la valoración (NTM multiples vs histórico).
- Señala riesgos y preocupaciones, no solo lo positivo.
- Las compras de insiders > 6 meses son menos relevantes, señálalo.
{regla_conclusion}
- Máximo unas 300 palabras, sin tablas. Cada sección en 1-3 frases; la Conclusión SIEMPRE se escribe.
- Tono profesional y directo. Sin hipérbole, sin emojis.

ESTRUCTURA (usa **negrita** para cada sección):
1. **Resumen** — Una frase sobre la empresa y la oportunidad
2. **Fundamentales** — Analiza ROE, márgenes, crecimiento, salud financiera; usa historial TIKR si disponible
3. **Insiders** — Evalúa calidad y recencia de las compras
4. **Valoración** — Compara precio actual con targets (analistas, DCF, P/E, múltiplos NTM TIKR)
5. **Riesgos** — Al menos 1-2 riesgos concretos
6. **Conclusión** — Veredicto claro: comprar, esperar, o evitar. Con justificación.
"""

        def _claude():
            from groq_utils import claude_chat as _claude_chat, CLAUDE_HAIKU
            return _claude_chat(
                messages=[{"role": "user", "content": data_context}],
                model=CLAUDE_HAIKU,
                max_tokens=1100,
                temperature=0.3,
            )

        def _groq():
            # Modelo de razonamiento: el razonamiento se come parte del presupuesto
            response = self._groq_chat(
                self.ai_client,
                messages=[{"role": "user", "content": data_context}],
                max_tokens=1600,
                temperature=0.3,
            )
            return response.choices[0].message.content or ''

        # Europa va por Groq (política del repo: EU=Groq, US=Claude)
        proveedores = [('Groq', _groq)] if row.get('_universo') == 'EU_VALUE' \
            else [('Claude Haiku', _claude), ('Groq', _groq)]
        for nombre, llamar in proveedores:
            try:
                text = llamar()
            except Exception as e:
                print(f"  ⚠️  {nombre} falló para {ticker}: {e}")
                continue
            if not _tesis_completa(text):
                print(f"  ⚠️  {nombre} dejó la tesis de {ticker} cortada o sin conclusión")
                continue
            motivo = tesis_contradice_a_la_casa(text, row)
            if motivo:
                print(f"  ⚠️  {nombre}: la tesis de {ticker} {motivo} — no se publica")
                continue
            return text
        raise ValueError('tesis con IA incompleta')

    @staticmethod
    def _conclusion_value_us(row) -> str:
        """La conclusión de la casa, sin stops ni niveles técnicos: el grupo decide y se
        vende al precio objetivo de nuestra valoración."""
        grupo = str(row.get('value_grupo') or '').upper()
        nuestra = row.get('upside_triangulated_pct')
        valoracion = f" Nuestra valoración le ve un {nuestra:+.0f} %." if isinstance(nuestra, (int, float)) and nuestra == nuestra else ''
        dias = row.get('days_to_earnings')
        try:
            d = int(float(dias))
            resultados = f" Presenta resultados en {d} días." if 0 <= d <= 14 else ''
        except (TypeError, ValueError):
            resultados = ''
        if grupo == 'PRIORIDAD':
            return f"\n**Conclusión:** COMPRAR — está en Prioridad, que es lo que tiene ventaja medida.{valoracion}{resultados}"
        falta = row.get('value_falta')
        return f"\n**Conclusión:** ESPERAR — está en Observar" + (f": {falta}." if falta else '.') + f"{valoracion}{resultados}"

    def _narrative_value(self, row):
        """Narrativa para oportunidades VALUE — foco en fundamentales e insiders (template)"""
        ticker = row['ticker']
        score = row.get('value_score', row.get('super_score_5d', 0)) or 0
        sector = row.get('sector_name', '')
        roe_pct = row.get('roe_pct')
        op_margin = row.get('operating_margin_pct')
        profit_margin = row.get('profit_margin_pct')
        debt_eq = row.get('debt_to_equity')
        rev_growth = row.get('revenue_growth_pct')
        fund_score = row.get('fundamental_score', 0) or 0
        insiders_score = row.get('insiders_score', 0) or 0
        insider_detail = row.get('insider_detail', {})
        sentiment = row.get('sentiment', '')
        mr_bonus = row.get('mr_bonus', 0) or 0

        parts = []

        # Intro con puntuación value
        grupo = row.get('value_grupo')
        if grupo:
            parts.append(f"**{ticker}** — **{grupo.capitalize()}** | Sector: {sector}")
            if row.get('per_z') is not None and row.get('ventas_anual_pct') is not None:
                parts.append(f"PER a {row['per_z']:+.1f}σ de su media de {anios_de_historia(row.get('per_meses'))}; "
                             f"ventas del último año {row['ventas_anual_pct']:+.1f}%.")
            if row.get('value_dobla') and row.get('recorrido_propio_pct') is not None:
                parts.append(f"Nuestros modelos le ven {row['recorrido_propio_pct']:+.0f}% con el beneficio en su tendencia: puede doblar.")
            if row.get('value_falta'):
                parts.append(f"Le falta: {row['value_falta']}.")
        else:
            parts.append(f"**{ticker}** — Puntuación value: **{score:.1f}/100** | Sector: {sector}")

        # Fundamentales — datos detallados si disponibles, sub-scores como fallback
        fund_lines = []
        if fund_score is not None and abs(fund_score - 50.0) > 0.1:
            fund_lines.append(f"Score fundamental: {fund_score:.0f}/100")
        if roe_pct is not None:
            label = "excelente" if roe_pct > 20 else "buena" if roe_pct > 15 else "moderada" if roe_pct > 10 else "baja"
            fund_lines.append(f"ROE: {roe_pct:.1f}% ({label})")
        if op_margin is not None:
            fund_lines.append(f"Margen operativo: {op_margin:.1f}%")
        if profit_margin is not None:
            fund_lines.append(f"Margen neto: {profit_margin:.1f}%")
        if debt_eq is not None:
            level = "conservador" if debt_eq < 0.5 else "moderado" if debt_eq < 1.5 else "elevado"
            fund_lines.append(f"Deuda/Capital: {debt_eq:.2f} ({level})")

        # Growth data (directamente de value CSV si no hay health_details)
        rev_growth_yoy = row.get('rev_growth_yoy')
        eps_growth_yoy = row.get('eps_growth_yoy')
        if rev_growth is not None:
            fund_lines.append(f"Crecimiento ingresos: {rev_growth:+.1f}%")
        elif rev_growth_yoy:
            fund_lines.append(f"Crecimiento ingresos: {rev_growth_yoy:+.1f}%")
        if eps_growth_yoy:
            fund_lines.append(f"Crecimiento EPS: {eps_growth_yoy:+.1f}%")
        if row.get('rev_accelerating'):
            q = row.get('rev_accel_quarters', 0)
            fund_lines.append(f"Ingresos acelerando ({int(q)} trimestres consecutivos)" if q else "Ingresos acelerando")

        # Sub-scores del scanner (cuando no hay datos granulares)
        health_sc = row.get('financial_health_score', 0)
        earn_sc = row.get('earnings_quality_score', 0)
        growth_sc = row.get('growth_acceleration_score', 0)
        if not roe_pct and not op_margin:
            # No hay datos granulares — mostrar sub-scores
            if health_sc:
                label = "excelente" if health_sc >= 80 else "buena" if health_sc >= 60 else "moderada"
                fund_lines.append(f"Salud financiera: {health_sc:.0f}/100 ({label})")
            if earn_sc:
                fund_lines.append(f"Calidad de beneficios: {earn_sc:.0f}/100")
            if growth_sc:
                fund_lines.append(f"Aceleración de crecimiento: {growth_sc:.0f}/100")

        # Proximidad a máximos
        prox = row.get('proximity_to_52w_high')
        if prox and prox != 0:
            fund_lines.append(f"Distancia a máx. 52 semanas: {prox:+.1f}%")
        short_float = row.get('short_percent_float')
        if short_float and short_float > 5:
            fund_lines.append(f"Short interest: {short_float:.1f}% del float")

        if fund_lines:
            parts.append("\n**Fundamentales:**\n" + "\n".join(f"• {l}" for l in fund_lines))
        else:
            parts.append("\n**Fundamentales:** Datos detallados no disponibles.")

        # Insiders — con recencia
        insider_lines = []
        recurring = insider_detail.get('recurring', False)
        recurring_count = insider_detail.get('recurring_count', 0)
        unique_ins = insider_detail.get('unique_insiders', 0)
        purchases = insider_detail.get('purchases', 0)
        transactions = insider_detail.get('transactions', [])
        days_since = insider_detail.get('days_since_last')
        is_recent = insider_detail.get('recent', False)

        if recurring and recurring_count > 0:
            insider_lines.append(f"Compras recurrentes: {recurring_count} compras de {unique_ins} insider(s)")
        if purchases > 0:
            insider_lines.append(f"Total compras registradas: {purchases}")

        # Recencia de última compra
        if days_since is not None:
            if days_since <= 30:
                insider_lines.append(f"Última compra: hace {days_since} días (muy reciente)")
            elif days_since <= 60:
                insider_lines.append(f"Última compra: hace {days_since} días (reciente)")
            elif days_since <= 180:
                meses = days_since // 30
                insider_lines.append(f"Última compra: hace {meses} meses (no reciente)")
            else:
                meses = days_since // 30
                insider_lines.append(f"Última compra: hace {meses} meses (antigua — menor relevancia)")

        for tx in transactions[:3]:
            role = tx.get('insider', '')
            qty = tx.get('qty', 0)
            price = tx.get('price', 0)
            date = tx.get('date', '')
            if qty and price:
                insider_lines.append(f"  → {role}: ${qty * price:,.0f} ({date})")

        if insider_lines:
            recency_flag = ""
            if days_since is not None and days_since > 180:
                recency_flag = " — ⚠️ compras antiguas"
            parts.append("\n**Actividad de insiders** (score {:.0f}/100{}):\n{}".format(
                insiders_score, recency_flag, "\n".join(f"• {l}" for l in insider_lines)))
        elif insiders_score >= 60:
            parts.append(f"\n**Actividad de insiders:** Score {insiders_score:.0f}/100 — actividad positiva detectada.")
        else:
            parts.append("\n**Actividad de insiders:** Sin compras significativas recientes.")

        # Puntos de entrada / Valoración
        entry_lines = []
        current_price = row.get('current_price')

        # Analyst targets
        t_analyst = row.get('target_price_analyst')
        t_analyst_high = row.get('target_price_analyst_high')
        t_analyst_low = row.get('target_price_analyst_low')
        analyst_count = row.get('analyst_count')
        analyst_rec = row.get('analyst_recommendation')
        analyst_upside = row.get('analyst_upside_pct')

        if t_analyst and current_price:
            rec_label = str(analyst_rec).replace('_', ' ').title() if analyst_rec and str(analyst_rec) != 'nan' else ''
            n_label = f" ({analyst_count} analistas)" if analyst_count else ""
            upside_str = f" ({analyst_upside:+.1f}%)" if analyst_upside is not None else ""
            entry_lines.append(f"Consenso analistas{n_label}: ${t_analyst:.2f}{upside_str}{' — ' + rec_label if rec_label else ''}")
            if t_analyst_low and t_analyst_high:
                entry_lines.append(f"  Rango: ${t_analyst_low:.2f} — ${t_analyst_high:.2f}")

        # DCF target — solo si hay datos reales de crecimiento (upside precalculado en fundamental_scorer)
        t_dcf = row.get('target_price_dcf')
        dcf_upside_stored = row.get('target_price_dcf_upside_pct')
        if t_dcf and dcf_upside_stored is not None:
            try:
                dcf_upside = float(dcf_upside_stored)
                label = "infravalorada" if dcf_upside > 10 else "cerca de valor justo" if dcf_upside > -10 else "sobrevalorada"
                entry_lines.append(f"Valor intrínseco (DCF): ${t_dcf:.2f} ({dcf_upside:+.1f}% — {label})")
            except (TypeError, ValueError):
                pass

        # P/E fair value target — solo si hay datos reales de EPS y crecimiento
        t_pe = row.get('target_price_pe')
        pe_upside_stored = row.get('target_price_pe_upside_pct')
        if t_pe and pe_upside_stored is not None:
            try:
                pe_upside = float(pe_upside_stored)
                entry_lines.append(f"Valor por P/E justo: ${t_pe:.2f} ({pe_upside:+.1f}%)")
            except (TypeError, ValueError):
                pass

        # Proximity to 52w high
        prox = row.get('proximity_to_52w_high')
        if prox and prox != 0 and current_price and grupo:
            # En Value US la distancia al máximo es dato, no señal: medida, no separa.
            entry_lines.append(f"A {abs(prox):.1f}% de su máximo de 52 semanas")
        elif prox and prox != 0 and current_price:
            if prox >= -5:
                entry_lines.append(f"A {abs(prox):.1f}% del máximo 52 semanas — zona de breakout")
            elif prox >= -15:
                entry_lines.append(f"A {abs(prox):.1f}% del máximo 52 semanas — cerca de máximos")
            elif prox < -30:
                entry_lines.append(f"A {abs(prox):.1f}% del máximo 52 semanas — lejos de máximos, mayor riesgo")

        # Mean reversion signal as potential entry
        if mr_bonus > 0:
            entry_lines.append("Señal de mean reversion: precio temporalmente deprimido en empresa de calidad")

        if entry_lines:
            parts.append("\n**Puntos de entrada / Valoración:**\n" + "\n".join(f"• {l}" for l in entry_lines))
        elif current_price:
            parts.append(f"\n**Puntos de entrada:** Precio actual: ${current_price:.2f}. Datos de valoración no disponibles — ejecutar análisis fundamental para obtener targets.")
        else:
            parts.append("\n**Puntos de entrada:** Datos de valoración no disponibles.")

        # Catalizadores adicionales
        extras = []
        if sentiment == 'BULLISH':
            extras.append("Flujo de opciones alcista (más calls que puts)")
        if row.get('sector_momentum') == 'improving':
            extras.append(f"Sector {sector} con momentum mejorando")
        if is_recent and insiders_score >= 60:
            extras.append("Compras de insiders recientes refuerzan la convicción")

        if extras:
            parts.append("\n**Catalizadores:**\n" + "\n".join(f"• {e}" for e in extras))

        if grupo:
            parts.append(self._conclusion_value_us(row))
            return "\n".join(parts)

        # Conclusión — veredicto accionable con entrada/target/R:R
        best_target = t_analyst or t_dcf or t_pe
        rr_str = ''
        entry_suggestion = ''
        if best_target and current_price and current_price > 0:
            stop = current_price * 0.92  # stop estándar 8%
            reward = best_target - current_price
            risk = current_price - stop
            rr = reward / risk if risk > 0 else 0
            upside_pct = (best_target / current_price - 1) * 100
            rr_str = f" · R:R {rr:.1f}x (objetivo ${best_target:.2f}, +{upside_pct:.0f}%)"
            if mr_bonus > 0:
                entry_suggestion = f" Entrada en zona actual (señal MR activa)."
            elif prox and prox >= -5:
                entry_suggestion = f" Entrada en pullback a soporte; zona actual cerca de máximos."
            else:
                entry_suggestion = f" Entrada en zona actual ${current_price:.2f}, stop 8% en ${stop:.2f}."

        days_to_earn = row.get('days_to_earnings')
        earnings_caveat = ''
        if days_to_earn is not None:
            try:
                d = int(float(days_to_earn))
                if 0 <= d <= 7:
                    earnings_caveat = f" ⚠️ Earnings en {d} días — esperar resultado o reducir tamaño."
                elif 0 <= d <= 14:
                    earnings_caveat = f" Earnings en {d} días — considerar esperar."
            except (ValueError, TypeError):
                pass

        strong = score >= 60 and (roe_pct or 0) > 12 and insiders_score >= 50
        decent = score >= 45 and ((roe_pct or 0) > 10 or insiders_score >= 60)
        ai_verdict = str(row.get('ai_verdict', '') or '').upper()
        entry_timing = str(row.get('entry_timing', '') or '').upper()
        buy_now = 'BUY NOW' in entry_timing
        buy_pullback = 'PULLBACK' in entry_timing or 'DIP' in entry_timing

        if strong and is_recent:
            parts.append(f"\n**Conclusión:** ✅ COMPRAR — alta convicción. Fundamentales sólidos con compras recientes de insiders.{rr_str}{entry_suggestion}{earnings_caveat}")
        elif strong:
            parts.append(f"\n**Conclusión:** ✅ COMPRAR — convicción alta. Fundamentales y valoración favorables.{rr_str}{entry_suggestion}{earnings_caveat}")
        elif decent and ai_verdict == 'BUY' and buy_now:
            parts.append(f"\n**Conclusión:** ✅ COMPRAR — IA confirma señal. Precio en zona de entrada.{rr_str}{entry_suggestion}{earnings_caveat}")
        elif decent and ai_verdict == 'BUY' and buy_pullback:
            parts.append(f"\n**Conclusión:** ✅ COMPRAR EN PULLBACK — candidata sólida. Esperar caída del 2-5% para mejorar ratio R:R.{rr_str}{entry_suggestion}{earnings_caveat}")
        elif decent and ai_verdict == 'BUY':
            parts.append(f"\n**Conclusión:** ✅ COMPRAR — IA confirma. Esperar confirmación técnica (señal MR o ruptura de resistencia).{rr_str}{entry_suggestion}{earnings_caveat}")
        elif decent and best_target:
            parts.append(f"\n**Conclusión:** 👀 VIGILAR — candidata válida, esperar confirmación técnica (señal MR o ruptura de resistencia).{rr_str}{entry_suggestion}{earnings_caveat}")
        elif ai_verdict == 'BUY' and score >= 40:
            parts.append(f"\n**Conclusión:** 👀 VIGILAR — calidad moderada pese a señal BUY. Confirmar con señal técnica antes de entrar.{rr_str}{earnings_caveat}")
        elif score >= 40:
            if best_target:
                parts.append(f"\n**Conclusión:** ⏸ BAJA PRIORIDAD — perfil incompleto o calidad moderada. Solo considerar si se confirma señal técnica adicional.{rr_str}{earnings_caveat}")
            else:
                parts.append(f"\n**Conclusión:** ⏸ BAJA PRIORIDAD — sin targets de valoración disponibles. Monitorizar fundamentales.{earnings_caveat}")
        else:
            parts.append(f"\n**Conclusión:** ❌ DESCARTAR por ahora — score insuficiente ({score:.0f}). Revisar si mejoran fundamentales o insiders.{earnings_caveat}")

        return "\n".join(parts)

    def _narrative_momentum(self, row, vcp_row):
        """Narrativa para oportunidades MOMENTUM — foco en técnico"""
        ticker = row['ticker']
        score = row.get('super_score_5d', 0) or 0
        vcp_score = row.get('vcp_score') or 0
        sector = row.get('sector_name', 'N/A')

        parts = []
        parts.append(f"**{ticker}** — Puntuación momentum: **{score:.1f}/100** | Sector: {sector}")

        # Técnico
        tech_lines = []
        if vcp_score >= 85:
            tech_lines.append(f"Patrón VCP de alta calidad ({vcp_score:.0f}/100)")
        elif vcp_score >= 70:
            tech_lines.append(f"Patrón VCP sólido ({vcp_score:.0f}/100)")
        elif vcp_score > 0:
            tech_lines.append(f"Patrón VCP moderado ({vcp_score:.0f}/100)")

        if vcp_row:
            stage = vcp_row.get('etapa_analisis', '')
            if stage:
                tech_lines.append(f"Etapa: {stage}")
            if vcp_row.get('listo_comprar'):
                tech_lines.append("Señal de compra activada")
            contracciones = vcp_row.get('num_contracciones', 0)
            if contracciones:
                tech_lines.append(f"Contracciones: {contracciones}")

        if tech_lines:
            parts.append("\n**Análisis técnico:**\n" + "\n".join(f"• {l}" for l in tech_lines))

        # Fundamentales breves
        roe_pct = row.get('roe_pct')
        rev_growth = row.get('revenue_growth_pct')
        fund_lines = []
        if roe_pct is not None:
            fund_lines.append(f"ROE: {roe_pct:.1f}%")
        if rev_growth is not None:
            fund_lines.append(f"Crecimiento ingresos: {rev_growth:+.1f}%")
        if fund_lines:
            parts.append("\n**Fundamentales:** " + " | ".join(fund_lines))

        # Conclusión
        if vcp_score >= 80:
            parts.append("\n**Conclusión:** Setup técnico fuerte. Adecuada para operativa de momentum/swing.")
        else:
            parts.append("\n**Conclusión:** Setup moderado. Esperar confirmación de breakout antes de entrar.")

        return "\n".join(parts)

    def _narrative_5d(self, row, vcp_row):
        """Narrativa para oportunidades 5D (original)"""
        ticker = row['ticker']
        score_5d = row.get('super_score_5d', 0) or 0
        vcp_score = row.get('vcp_score') or 0
        entry_score = row.get('entry_score') or 0
        upside = row.get('upside_percent') or 0
        sector = row.get('sector_name', 'N/A')

        parts = []
        parts.append(f"**{ticker}** — Score combinado: **{score_5d:.1f}/100** | Sector: {sector}")

        # Technical
        if vcp_score >= 85:
            parts.append(f"\nPatrón VCP de alta calidad ({vcp_score:.0f}/100).")
            if vcp_row and vcp_row.get('listo_comprar'):
                parts[-1] += " Señal de compra activada."
        elif vcp_score >= 70:
            parts.append(f"\nPatrón VCP sólido ({vcp_score:.0f}/100).")

        if entry_score and entry_score >= 80:
            parts.append(f"Timing de entrada favorable ({entry_score:.0f}/100) — cerca de máximos de 52 semanas.")

        # Fundamental
        peg = row.get('peg_ratio')
        if peg and peg < 1.5:
            parts.append(f"Valoración atractiva (PEG {peg:.2f}).")
        if upside and upside > 20:
            parts.append(f"Precio objetivo sugiere upside de +{upside:.0f}%.")

        # Sector
        if sector and sector != 'N/A':
            momentum = row.get('sector_momentum', '')
            if momentum == 'improving':
                parts.append(f"Sector {sector} con momentum mejorando.")
            elif momentum == 'declining':
                parts.append(f"Sector {sector} con momentum declinando — viento en contra.")

        if score_5d >= 70:
            parts.append("\n**Conclusión:** Oportunidad de alta calidad que combina técnico y fundamental.")
        elif score_5d >= 55:
            parts.append("\n**Conclusión:** Oportunidad sólida. Considerar para diversificación.")
        else:
            parts.append("\n**Conclusión:** Oportunidad moderada. Requiere seguimiento.")

        return "\n".join(parts)

    def _calculate_rating(self, row, vcp_row):
        """Calcula rating de estrellas para diferentes aspectos"""
        import numpy as np
        rating = {}

        # Technical Setup (0-5 stars)
        vcp_score = row.get('vcp_score', 0) or 0
        entry_score = row.get('entry_score', 0)

        # Handle NaN/None in entry_score
        if entry_score is None or (isinstance(entry_score, float) and np.isnan(entry_score)):
            entry_score = None

        tech_scores = [s for s in [vcp_score if vcp_score else None, entry_score] if s is not None]
        tech_avg = sum(tech_scores) / len(tech_scores) if tech_scores else None
        rating['technical'] = min(5, int(tech_avg / 20) + 1) if tech_avg is not None else None

        # Fundamental Value (0-5 stars)
        fund_score = row.get('fundamental_score')
        if fund_score is None or (isinstance(fund_score, float) and (np.isnan(fund_score) or abs(fund_score - 50.0) < 0.01)):
            fund_score = None
        rating['fundamental'] = min(5, int(fund_score / 20) + 1) if fund_score is not None else None

        # Risk/Reward (0-5 stars) - basado en combinación
        #
        # Dos arreglos, y los dos estaban a dos líneas de su propio antídoto:
        # justo encima, `fundamental_score` sí comprueba el 50 y lo deja en None.
        #
        #  · `super_score_5d` caía a 50 cuando faltaba, y 50 es exactamente el
        #    valor que CLAUDE.md declara "dato ausente". Sin score no hay
        #    estrellas de riesgo/recompensa.
        #  · `abs(upside)`: un upside de -30% (la acción está POR ENCIMA del
        #    objetivo, o sea cara) puntuaba igual que uno de +30%. Cuanto más
        #    sobrevalorada, más estrellas. Un upside negativo no aporta nada.
        score_5d = row.get('super_score_5d')
        if score_5d is None or (isinstance(score_5d, float) and
                                (np.isnan(score_5d) or abs(score_5d - 50.0) < 0.01)):
            score_5d = None

        upside = row.get('upside_percent', 0)
        if upside is None or (isinstance(upside, float) and np.isnan(upside)):
            upside = 0
        upside = max(0.0, float(upside))

        if score_5d is None:
            rating['risk_reward'] = None
        else:
            risk_reward = (score_5d + upside) / 2
            rating['risk_reward'] = min(5, int(risk_reward / 20) + 1)

        # Overall — use only non-None components. Sin ninguna, None: un 3/5 por
        # defecto es "regular" y se lee como una nota, no como un hueco.
        _stars = [v for v in [rating['technical'], rating['fundamental'], rating['risk_reward']] if v is not None]
        rating['overall'] = round(sum(_stars) / len(_stars), 1) if _stars else None

        return rating


def main():
    """Genera tesis para top N oportunidades"""
    import sys
    import argparse

    parser = argparse.ArgumentParser(description='Genera tesis de inversión')
    parser.add_argument('num_stocks', nargs='?', type=int, default=50, help='Top N tickers 5D')
    parser.add_argument('--ai', action='store_true', help='Usar Claude AI para narrativas VALUE')
    args = parser.parse_args()
    num_stocks = args.num_stocks

    gen = ThesisGenerator(use_ai=args.ai)
    gen.load_data()

    # Generar tesis para top N
    top_n = gen.csv_5d.nlargest(num_stocks, 'super_score_5d')['ticker'].tolist()

    print("\n" + "="*80)
    print(f"📝 GENERANDO TESIS PARA TOP {num_stocks} OPORTUNIDADES")
    print("="*80)

    theses = {}
    for idx, ticker in enumerate(top_n, 1):
        print(f"\n🔍 [{idx}/{num_stocks}] Generando tesis para {ticker}...", end=" ")
        # Aislamiento por ticker: un fallo no puede matar el archivo entero
        try:
            thesis = gen.generate_thesis(ticker)
        except Exception as e:
            print(f"❌ {ticker}: {e}")
            continue
        theses[ticker] = thesis

        # Mostrar resumen — defensivo: rating['technical'/'fundamental'] es None
        # cuando falta el dato (regla del proyecto) y '⭐' * None crasheaba aquí.
        # Este print de LOG mató el generador entero en el ticker 3/50 cada día
        # desde el 8-abr (bajo '|| echo failed'): theses.json congelado 3 meses.
        if 'error' not in thesis:
            _r = thesis.get('rating') or {}
            _stars = lambda v: '⭐' * v if v else 'n/d'  # noqa: E731
            _sc = (thesis.get('overview') or {}).get('score_5d')
            _sc_txt = f"{_sc:.1f}" if isinstance(_sc, (int, float)) else 'n/d'
            print(f"✅ Score: {_sc_txt} | Tech: {_stars(_r.get('technical'))} | Fund: {_stars(_r.get('fundamental'))}")
        else:
            print(f"❌ {thesis['error']}")

    # ── Generar tesis para tickers VALUE + MOMENTUM no cubiertos por 5D ────────
    fund_df = None
    fund_path = Path("docs/fundamental_scores.csv")
    if fund_path.exists():
        fund_df = pd.read_csv(fund_path)
    # Merge European fundamental scores if available
    eu_fund_path = Path("docs/european_fundamental_scores.csv")
    if eu_fund_path.exists():
        eu_fund_df = pd.read_csv(eu_fund_path)
        if fund_df is not None:
            fund_df = pd.concat([fund_df, eu_fund_df], ignore_index=True)
        else:
            fund_df = eu_fund_df

    for opp_csv, score_col, label in [
        ("docs/value_opportunities.csv", "value_score", "VALUE"),
        ("docs/momentum_opportunities.csv", "momentum_score", "MOMENTUM"),
        ("docs/european_value_opportunities_filtered.csv", "value_score", "EU_VALUE"),
    ]:
        opp_path = Path(opp_csv)
        if not opp_path.exists():
            continue
        opp_df = pd.read_csv(opp_path)
        source_key = 'momentum' if label == 'MOMENTUM' else 'value'
        print(f"\n📊 Generando tesis {label} para todos los tickers...")
        for _, rec in opp_df.iterrows():
            ticker = str(rec.get('ticker', ''))
            if not ticker:
                continue
            # fundamental_scores row para datos adicionales
            fund_row = None
            if fund_df is not None:
                match = fund_df[fund_df['ticker'] == ticker]
                if not match.empty:
                    fund_row = match.iloc[0].to_dict()
            # VCP row
            vcp_row = None
            if gen.vcp_data is not None:
                vcp_match = gen.vcp_data[gen.vcp_data['ticker'] == ticker]
                if not vcp_match.empty:
                    vcp_row = vcp_match.iloc[0].to_dict()

            try:
                rec_dict = rec.to_dict()
                rec_dict['_source'] = source_key
                rec_dict['_universo'] = label
                row_dict = gen._normalize_value_row(rec_dict, fund_row)
                thesis = gen.generate_thesis_from_row(row_dict, vcp_row)
            except Exception as e:
                print(f"  ❌ [{label}] {ticker}: {e}")
                continue
            # Guardar con clave específica por fuente (TICKER__value, TICKER__momentum)
            # para que cada tabla tenga su propia narrativa adaptada
            theses[f"{ticker}__{source_key}"] = thesis
            # Si no existe ya como 5D, guardar también como clave simple
            if ticker not in theses:
                theses[ticker] = thesis
            score = row_dict.get('super_score_5d')
            _sc_txt = f"{score:.1f}" if isinstance(score, (int, float)) else 'n/d'
            print(f"  ✅ [{label}] {ticker} → score {_sc_txt}")

    # ── Guardar JSON (convertir NaN a null para compatibilidad con JavaScript) ─
    import numpy as np
    def convert_nan_to_none(obj):
        """Convierte NaN/Inf a None recursivamente para compatibilidad JSON"""
        if isinstance(obj, dict):
            return {k: convert_nan_to_none(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [convert_nan_to_none(item) for item in obj]
        elif isinstance(obj, float):
            if np.isnan(obj) or np.isinf(obj):
                return None
            return obj
        return obj

    theses_clean = convert_nan_to_none(theses)
    # Clave top-level para pipeline_health (frescura por contenido, el mtime
    # miente en CI). El frontend hace lookups por ticker, no itera claves.
    from datetime import timezone as _tz
    theses_clean['generated_at'] = datetime.now(_tz.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

    output_file = Path("docs/theses.json")
    with open(output_file, 'w') as f:
        json.dump(theses_clean, f, indent=2, default=str)

    print(f"\n{'='*80}")
    print(f"✅ {len(theses)} tesis guardadas en: {output_file}")
    print(f"📊 Tamaño del archivo: {output_file.stat().st_size / 1024:.1f} KB")

    # Stats
    ratings = [r for t in theses.values() if 'error' not in t
               for r in [(t.get('rating') or {}).get('overall')] if r is not None]
    if ratings:
        print(f"\n📈 Rating promedio: {sum(ratings)/len(ratings):.1f}/5")
        print(f"⭐ Mejor rating: {max(ratings):.1f}/5")
        print(f"📉 Peor rating: {min(ratings):.1f}/5")

    # Mostrar una tesis completa como ejemplo (top 1)
    if top_n:
        example = top_n[0]
        print(f"\n{'='*80}")
        print(f"📄 EJEMPLO DE TESIS COMPLETA: {example}")
        print('='*80)
        thesis = theses[example]
        if 'error' not in thesis:
            print(f"\n{thesis['thesis_narrative']}")
            _ov = thesis['rating']['overall']
            print(f"\n⭐ Rating Overall: {_ov}/5" if _ov is not None
                  else "\n⭐ Rating Overall: sin datos suficientes")


if __name__ == "__main__":
    main()
