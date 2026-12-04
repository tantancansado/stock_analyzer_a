#!/usr/bin/env python3
"""
PORTFOLIO TRACKER — Track recommendations and measure real performance
Records each VALUE/MOMENTUM recommendation with price at signal date.
Checks 7d, 14d, 30d returns to calculate real win rate.
Learns which signals actually work.
"""
import pandas as pd
import numpy as np
import yfinance as yf
from pathlib import Path
import os

# Europa y Global, apagados (8-nov-2026, MERCADOS_FUERA_DE_EEUU en daily-analysis.yml).
# Con el interruptor apagado el tracker ni recalcula sus señales antiguas (755 de EU_VALUE
# que aún esperaban su dato a 90/180/365 días) ni las cuenta: el titular es solo Value US.
# El usuario, 12-nov: «que solo calcule value us». Las filas se quedan en el CSV.
FUERA_DE_EEUU = os.environ.get('MERCADOS_FUERA_DE_EEUU', 'off') == 'on'
ESTRATEGIAS_FUERA_DE_EEUU = {'EU_VALUE', 'GLOBAL_VALUE'}
from datetime import datetime, timedelta
import json
import math
import time
import argparse
from value_bands import (UPSIDE_MIN, UPSIDE_GOLDEN_MAX, UPSIDE_ALTO,
                         solo_politica_vigente)


TRACKER_DIR = Path('docs/portfolio_tracker')

# Empresas que se llevaron la cotización a otra bolsa. Yahoo borra la línea
# vieja entera, historial incluido, y sus filas se pedían cada día con un 404
# sin llegar nunca a su lectura a 90 días. Se miden con la línea nueva pasada a
# la unidad de la vieja (peniques = dólares / GBPUSD × 100), para no mezclar
# divisas dentro de una misma fila.
COTIZACION_TRASLADADA = {
    'AHT.L': ('SUNB', 'GBPUSD=X', 100.0),   # Ashtead → Sunbelt Rentals, 2-mar-2026
    'CRH.L': ('CRH', 'GBPUSD=X', 100.0),    # CRH deja Londres en abril de 2026
}


def _historial(ticker: str, start: str, end: str) -> pd.DataFrame:
    """Historial diario sin zona horaria; el de la línea nueva si se trasladó."""
    traslado = COTIZACION_TRASLADADA.get(ticker)
    h = yf.Ticker(traslado[0] if traslado else ticker).history(start=start, end=end)
    if h.index.tz is not None:
        h.index = h.index.tz_localize(None)
    if traslado and not h.empty:
        fx = yf.Ticker(traslado[1]).history(start=start, end=end)
        if fx.empty:
            return pd.DataFrame()
        fx = fx['Close']
        if fx.index.tz is not None:
            fx.index = fx.index.tz_localize(None)
        h.index = h.index.normalize()
        fx.index = fx.index.normalize()
        fx = fx[~fx.index.duplicated(keep='last')].reindex(h.index, method='ffill')
        for c in ('Open', 'High', 'Low', 'Close'):
            h[c] = h[c] / fx * traslado[2]
        h = h.dropna(subset=['Close'])
    return h

# Muestra mínima para publicar un horizonte. Por debajo no se dice nada: es
# preferible un hueco a un número de otra población.
MIN_MUESTRA_LIMPIA = 15
# Entre este umbral y el anterior el dato se publica marcando que la muestra es
# corta y el intervalo, ancho.
MUESTRA_COMODA = 30


def _wilson(exitos: int, total: int, z: float = 1.96) -> tuple[float | None, float | None]:
    """Intervalo de Wilson al 95% para una proporción, en porcentaje.

    Por qué Wilson y no el normal de toda la vida: con n pequeña o tasas
    pegadas a 0/100 —que es exactamente el caso aquí— el intervalo normal se
    sale del rango [0,100] y da cosas como "win rate 100% ± 20%". Wilson se
    queda dentro y no necesita corrección.

    Para qué sirve en esta app: un 100% con n=8 y un 66,7% con n=27 se ven
    idénticos en pantalla, y no lo son — el primero abarca del 67% al 100%.
    """
    if total <= 0:
        return None, None
    p = exitos / total
    d = 1 + z * z / total
    centro = (p + z * z / (2 * total)) / d
    margen = z * ((p * (1 - p) / total + z * z / (4 * total * total)) ** 0.5) / d
    return round(max(0.0, centro - margen) * 100, 1), round(min(1.0, centro + margen) * 100, 1)


def _mejor_base(horizonte: str, limpio: pd.DataFrame, historico: pd.DataFrame,
                win_stats) -> dict:
    """Estadísticas de un horizonte, prefiriendo SIEMPRE el periodo limpio.

    El histórico (golden_zone_hist) incluye el tramo contaminado y describe otra
    población: a 30d daba 76,9% de acierto y +5,05% cuando las señales que el
    sistema emite hoy van al 21,0% y −4,68%. Se eligió como base porque cuando se
    montó el tracker el periodo limpio aún no tenía señales vencidas a 30d; ya
    tiene 100, así que la sustitución dejó de estar justificada y solo quedaba el
    titular inflado. El respaldo está en `stats_basis`, pero nadie lee la letra
    pequeña de un 76,9%.

    Se cae al histórico únicamente mientras el limpio no llegue a
    MIN_MUESTRA_LIMPIA, y en ese caso `basis` lo dice.
    """
    ret, win = f'return_{horizonte}', f'win_{horizonte}'
    n_limpio = int(limpio[ret].notna().sum()) if (not limpio.empty and ret in limpio) else 0
    if n_limpio >= MUESTRA_COMODA:
        return {**win_stats(ret, win, limpio), 'basis': 'clean_period'}
    if n_limpio >= MIN_MUESTRA_LIMPIA:
        return {**win_stats(ret, win, limpio), 'basis': 'clean_period',
                'nota': (f'muestra corta ({n_limpio} señales): el porcentaje es '
                         f'orientativo, no un veredicto')}
    # Ya NO se cae al histórico. Describe otra población por partida doble —
    # incluye el tramo contaminado y la política de upside que hoy es
    # hard-reject — y siempre infla: a 90d publicaba 87,4% y +15,93% cuando lo
    # que el sistema emite hoy va al 66,7% y +3,46%. Un hueco se lee como "aún
    # no lo sé"; un 87,4% se lee como que el sistema funciona.
    return {'count': n_limpio, 'win_rate': None, 'avg_return': None,
            'nota': (f'sin muestra suficiente a {horizonte} ({n_limpio} de '
                     f'{MIN_MUESTRA_LIMPIA}) — se rellena según envejezcan las señales')}


def _alpha_stats(df: pd.DataFrame, alpha_col: str, return_col: str) -> dict:
    """Alpha = señal return - benchmark return en el mismo período."""
    if alpha_col not in df.columns or return_col not in df.columns:
        return {'count': 0, 'avg_alpha': None, 'positive_alpha_rate': None,
                'avg_signal_return': None, 'avg_benchmark_return': None}
    valid = df[df[alpha_col].notna() & (df[return_col] > -95) & (df[return_col] < 500)]
    if len(valid) < 3:
        return {'count': 0, 'avg_alpha': None, 'positive_alpha_rate': None,
                'avg_signal_return': None, 'avg_benchmark_return': None}
    bench_col = alpha_col.replace('alpha_', 'benchmark_return_')
    return {
        'count': int(len(valid)),
        'avg_alpha': round(float(valid[alpha_col].mean()), 2),
        'avg_signal_return': round(float(valid[return_col].mean()), 2),
        'avg_benchmark_return': round(float(valid[bench_col].mean()), 2) if bench_col in valid.columns else None,
        'positive_alpha_rate': round(float((valid[alpha_col] > 0).mean() * 100), 1),
        'best_alpha': round(float(valid[alpha_col].max()), 2),
        'worst_alpha': round(float(valid[alpha_col].min()), 2),
    }
RECOMMENDATIONS_FILE = TRACKER_DIR / 'recommendations.csv'
PERFORMANCE_FILE = TRACKER_DIR / 'performance.csv'
SUMMARY_FILE = TRACKER_DIR / 'summary.json'
CALIBRATION_FILE = TRACKER_DIR / 'calibration.json'


class PortfolioTracker:
    """Track recommendations and measure real-world results"""

    def __init__(self):
        TRACKER_DIR.mkdir(parents=True, exist_ok=True)
        self.recommendations = self._load_recommendations()

    @staticmethod
    def _occ_symbol(ticker: str, expiry: str, strike: float, call_put: str = 'C') -> str | None:
        """Símbolo OCC del contrato, que es como se sigue una opción.

        Formato: RAIZ + AAMMDD + C/P + strike en milésimas a 8 dígitos.
        MSFT, 2028-01-21, strike 370 -> MSFT280121C00370000

        Durante meses este módulo dio por imposible medir el contrato ("el
        precio de la opción depende del strike y no se puede seguir con
        yfinance") y registró solo el subyacente. Es falso: yfinance sirve
        estos símbolos igual que un ticker. Comprobado el 12-sep-2026 contra
        MSFT280121C00370000, AXP280121C00250000 e ICE280121C00115000.
        """
        try:
            y, m, d = str(expiry).split('-')
            strike_miles = int(round(float(strike) * 1000))
        except (ValueError, TypeError):
            return None
        if not ticker or len(y) != 4 or strike_miles <= 0:
            return None
        return f"{ticker.upper().strip()}{y[2:]}{m}{d}{call_put}{strike_miles:08d}"

    def _load_recommendations(self) -> pd.DataFrame:
        """Load existing recommendations history"""
        if RECOMMENDATIONS_FILE.exists():
            return pd.read_csv(RECOMMENDATIONS_FILE, parse_dates=['signal_date'])
        return pd.DataFrame(columns=[
            'ticker', 'company_name', 'strategy', 'signal_date', 'signal_price',
            'value_score', 'value_grupo', 'value_dobla', 'recorrido_propio_pct', 'per_z', 'ventas_anual_pct', 'revision_13s_pct', 'bpa_sobre_tendencia_pct', 'fundamental_score',
            'momentum_score', 'fcf_yield_pct', 'risk_reward_ratio',
            'analyst_upside_pct', 'upside_triangulated_pct', 'proximity_to_52w_high', 'rev_growth_yoy',
            'short_percent_float', 'sector', 'market_regime',
            'entry_readiness', 'entry_readiness_reason',
            'cerebro_signal', 'cerebro_score_adj',
            'return_7d', 'return_14d', 'return_30d', 'return_90d', 'return_180d', 'return_365d',
            'price_7d', 'price_14d', 'price_30d', 'price_90d', 'price_180d', 'price_365d',
            'win_7d', 'win_14d', 'win_30d', 'win_90d', 'win_180d', 'win_365d',
            'max_drawdown_30d', 'status',
            'stop_loss', 'target_price', 'exit_price', 'exit_day', 'exit_reason', 'exit_date', 'exit_motivo',
            'benchmark_return_7d', 'benchmark_return_14d', 'benchmark_return_30d',
            'benchmark_return_90d', 'benchmark_return_180d', 'benchmark_return_365d',
            'alpha_7d', 'alpha_14d', 'alpha_30d', 'alpha_90d', 'alpha_180d', 'alpha_365d',
            # LEAPS: el CONTRATO, no el subyacente. Ver _occ_symbol y
            # update_leaps_contracts.
            'option_symbol', 'option_entry_price',
            'option_return_7d', 'option_return_14d', 'option_return_30d',
            'option_return_90d', 'option_return_180d',
            'option_price_7d', 'option_price_14d', 'option_price_30d',
            'option_price_90d', 'option_price_180d',
        ])

    # Cuántos días puede tener el DATO de un CSV antes de dejar de registrarse.
    # El tracker congela `signal_price` en el momento de registrar: si el CSV
    # trae un precio viejo, la señal nace con un precio que ya no existe y el
    # rendimiento que se le calcula incluye un movimiento anterior a la señal.
    #
    # Pasó con EME: 16 filas entre el 8-abr y el 12-jun-2026, todas con
    # `signal_price` 750,42 mientras la acción llegaba a 943. Cada reemisión se
    # apuntaba una subida ya ocurrida. Las 16 son el 73% de las señales
    # MOMENTUM del tracker. El cooldown de 21 días llegó después y ya impide
    # las reemisiones; lo que faltaba era impedir el precio fósil.
    MAX_ANTIGUEDAD_DATO_DIAS = 3

    @staticmethod
    def _antiguedad_del_dato(df) -> int | None:
        """Días desde la fecha del DATO (no del fichero). None si no la declara."""
        for col in ('data_as_of_date', 'score_timestamp', 'scan_date', 'detected_date'):
            if col not in df.columns:
                continue
            try:
                fechas = pd.to_datetime(df[col], errors='coerce').dropna()
                if fechas.empty:
                    continue
                return (pd.Timestamp.now().normalize() - fechas.max().normalize()).days
            except Exception:
                continue
        return None

    def _dato_caducado(self, df, nombre: str) -> bool:
        dias = self._antiguedad_del_dato(df)
        if dias is not None and dias > self.MAX_ANTIGUEDAD_DATO_DIAS:
            print(f"  🛑 {nombre}: el dato es de hace {dias} días "
                  f"(máximo {self.MAX_ANTIGUEDAD_DATO_DIAS}) — no se registran señales. "
                  f"Un precio fósil se apunta una subida anterior a la señal.")
            return True
        return False

    def record_signals(self):
        """Registra las señales de hoy de todas las estrategias."""
        today = pd.Timestamp.now().normalize()

        # El corte de "ya registrado hoy" es POR ESTRATEGIA, no global. Cuando
        # era global, bastaba con que VALUE se hubiera registrado antes para
        # que el resto no se guardara nunca — que es justo lo que mantenía a
        # los rebotes y a LEAPS sin una sola fila en el tracker.
        ya_hoy = set()
        if not self.recommendations.empty:
            hoy_df = self.recommendations[self.recommendations['signal_date'] == today]
            ya_hoy = set(hoy_df['strategy'].dropna().unique())
            if ya_hoy:
                print(f"  Ya registradas hoy: {', '.join(sorted(ya_hoy))}")

        signals_recorded = 0

        # Build cooldown set: tickers signalled in the last 21 days — skip re-entry
        # Prevents same ticker appearing 15+ consecutive days, which inflates win rate stats
        COOLDOWN_DAYS = 21
        cooldown_cutoff = today - pd.Timedelta(days=COOLDOWN_DAYS)
        if not self.recommendations.empty:
            recent = self.recommendations[self.recommendations['signal_date'] >= cooldown_cutoff]
            cooldown_tickers = set(recent['ticker'].str.upper().str.strip())
        else:
            cooldown_tickers = set()
        # Pasar a PRIORIDAD es una idea nueva aunque esté en el enfriamiento (ADSK y
        # FCNCA subieron el 20-nov con una fila de OBSERVAR de días antes), salvo que
        # ya tenga una idea de Prioridad abierta. Una vez vendida (cerrar_prioridades),
        # volver a entrar es otra idea: BRO entró el 9-nov, se vendió el 26 y volvió el 1-dic.
        prioridad_abierta = set(self._prioridades_abiertas()['ticker'].str.upper().str.strip())
        if cooldown_tickers:
            print(f"  Cooldown active for {len(cooldown_tickers)} tickers (signalled in last {COOLDOWN_DAYS}d)")

        # Record VALUE opportunities
        # El CSV FILTRADO: lo que el gate de Claude ha verificado y lo único que
        # el usuario llega a ver. Leyendo el sin-filtrar, el tracker medía un
        # conjunto distinto del publicado y la cifra de rendimiento de la app
        # hablaba de otra cosa — en las dos direcciones. Una señal que nunca
        # llegó al usuario no forma parte del historial del sistema.
        # Comprobado el 16-sep-2026: con los filtros de aquí aplicados, ambos
        # CSV dan exactamente los mismos 4 tickers, así que el cambio corrige la
        # definición sin romper la serie.
        value_path = Path('docs/value_opportunities_filtered.csv')
        if 'VALUE' not in ya_hoy and value_path.exists():
            vdf = pd.read_csv(value_path)
            if not vdf.empty and not self._dato_caducado(vdf, value_path.name):
                # Se registra TODO lo publicado. Hasta el 7-nov-2026 había aquí una
                # cartera aparte (nota 50-65, upside 10-30, sin tecnología ni
                # inmobiliario, solo en tendencia alcista, sin ESPERAR, caída menor
                # del 30 %, máximo 5 al día), así que la cifra de rendimiento de la
                # app hablaba de una selección que la app no enseñaba. FICO, MSFT o
                # SAP nunca se medían. El enfriamiento de abajo evita repetir señal.
                for _, row in vdf.iterrows():
                    ticker = str(row['ticker']).upper().strip()
                    # Prioridad: una idea abierta por empresa, pasen los días que pasen (el 4-dic-2026
                    # ADBE, abierta desde el 12-nov, volvió a apuntarse al caducar el enfriamiento de 21
                    # días). El resto, con el enfriamiento de siempre.
                    if row.get('value_grupo') == 'PRIORIDAD':
                        if ticker in prioridad_abierta:
                            continue
                    elif ticker in cooldown_tickers:
                        continue
                    price = row.get('current_price', 0)
                    if not price or pd.isna(price) or float(price) <= 0:
                        continue
                    rec = {
                        'ticker': row['ticker'],
                        'company_name': str(row.get('company_name') or row['ticker']),
                        'strategy': 'VALUE',
                        'signal_date': today,
                        'signal_price': float(price),
                        'value_score': row.get('value_score'),
                        # Capturados desde 7-nov-2026 para medir la lista por grupos
                        # y para que el monitor de tesis compare con el fundamental
                        # de entonces, no con una nota que mide otra cosa.
                        'value_grupo': row.get('value_grupo'),
                        # Desde 8-nov-2026: PRIORIDAD por recorrido (value_bands.puede_doblar).
                        # Es lo más fino de lo medido; en febrero se lee aparte.
                        'value_dobla': row.get('value_dobla'),
                        'recorrido_propio_pct': row.get('recorrido_propio_pct'),
                        'per_z': row.get('per_z'),
                        'ventas_anual_pct': row.get('ventas_anual_pct'),
                        'revision_13s_pct': row.get('revision_13s_pct'),
                        'bpa_sobre_tendencia_pct': row.get('bpa_sobre_tendencia_pct'),
                        'fundamental_score': row.get('fundamental_score'),
                        'momentum_score': None,
                        'stop_loss': float(price) * 0.92 if price else None,  # 8% standard stop
                        'target_price': float(row.get('target_price_analyst') or (float(price) * (1 + float(row.get('analyst_upside_pct', 0) or 0) / 100))),
                        'fcf_yield_pct': row.get('fcf_yield_pct'),
                        'risk_reward_ratio': row.get('risk_reward_ratio'),
                        'analyst_upside_pct': row.get('analyst_upside_pct'),
                        # Capturados desde 5-nov-2026: los datos de la regla de
                        # value_bands.motivo_fuera_de_value. Se midió sobre los
                        # snapshots de git; con esto se podrá medir sobre el tracker.
                        'upside_triangulated_pct': row.get('upside_triangulated_pct'),
                        'proximity_to_52w_high': row.get('proximity_to_52w_high'),
                        'rev_growth_yoy': row.get('rev_growth_yoy'),
                        # Capturado desde 11-ago-2026 para poder decidir CON NUESTRAS
                        # señales si el interés corto predice algo. Hoy no se puede:
                        # solo hay 31 snapshots de docs/history y dan n=20 a 7 días.
                        # El estudio transversal sobre el universo (6265 obs) no
                        # encuentra efecto — si acaso el contrario — pero cubre 6
                        # semanas de mercado alcista y no basta para fijar un umbral.
                        'short_percent_float': row.get('short_percent_float'),
                        'sector': row.get('sector', 'N/A'),
                        'market_regime': row.get('market_regime', 'N/A'),
                        # Capturado desde 6-ago-2026: hace falta para responder la pregunta
                        # pendiente del plan de recalibración VALUE — si comprar solo en
                        # ENTRADA (vs VIGILAR/ESPERAR) mejora el alpha de entrada frente a
                        # comprar el día del screen. Sin este dato en el momento de la señal
                        # no se puede reconstruir después (el timing técnico cambia a diario).
                        'entry_readiness': row.get('entry_readiness'),
                        'entry_readiness_reason': row.get('entry_readiness_reason'),
                        # Capturado desde 11-sep-2026 por el mismo motivo que los dos
                        # de arriba: hoy NO se puede saber si el ajuste de cerebro al
                        # value_score (de -12 a +11, sobre 20 de 33 picks) ayuda o
                        # estorba. Se intentó reconstruyendo desde docs/history y el
                        # cruce solo da 28 señales: n=14/8/5 por grupo a 7 días, con
                        # intervalos de 30-60 puntos que se solapan, y el sentido se
                        # INVIERTE entre 14d y 30d. No es que cerebro salga bien o
                        # mal: es que no se puede medir.
                        #
                        # El motivo de fondo de esa escasez es que el gate publicó
                        # 4-6 picks/día en vez de 60-74 durante casi todo el periodo
                        # con snapshots (bug de max_tokens, arreglado el 9-sep).
                        # Guardándolo AQUÍ, en el momento de la señal, la pregunta
                        # queda respondible sin depender del cruce frágil con
                        # snapshots diarios — que además solo existen desde julio.
                        'cerebro_signal': row.get('cerebro_signal'),
                        'cerebro_score_adj': row.get('cerebro_score_adj'),
                        'return_7d': None, 'return_14d': None, 'return_30d': None,
                        'price_7d': None, 'price_14d': None, 'price_30d': None,
                        'win_7d': None, 'win_14d': None, 'win_30d': None,
                        'max_drawdown_30d': None,
                        'status': 'ACTIVE'
                    }
                    self.recommendations = pd.concat(
                        [self.recommendations, pd.DataFrame([rec])],
                        ignore_index=True
                    )
                    cooldown_tickers.add(ticker)
                    if rec['value_grupo'] == 'PRIORIDAD':
                        prioridad_abierta.add(ticker)
                    signals_recorded += 1
                print(f"  Recorded {signals_recorded} VALUE signals")

        # Record MOMENTUM opportunities
        mom_recorded = 0
        momentum_path = Path('docs/momentum_opportunities_filtered.csv')
        if 'MOMENTUM' not in ya_hoy and momentum_path.exists():
            mdf = pd.read_csv(momentum_path)
            if not mdf.empty and not self._dato_caducado(mdf, momentum_path.name):
                for _, row in mdf.iterrows():
                    ticker = str(row['ticker']).upper().strip()
                    if ticker in cooldown_tickers:
                        continue
                    price = row.get('current_price', 0)
                    if not price or pd.isna(price) or float(price) <= 0:
                        continue
                    rec = {
                        'ticker': row['ticker'],
                        'company_name': str(row.get('company_name') or row['ticker']),
                        'strategy': 'MOMENTUM',
                        'signal_date': today,
                        'signal_price': float(price),
                        'value_score': None,
                        'momentum_score': row.get('momentum_score'),
                        'fcf_yield_pct': row.get('fcf_yield_pct'),
                        'risk_reward_ratio': row.get('risk_reward_ratio'),
                        'analyst_upside_pct': row.get('analyst_upside_pct'),
                        # Capturado desde 11-ago-2026 para poder decidir CON NUESTRAS
                        # señales si el interés corto predice algo. Hoy no se puede:
                        # solo hay 31 snapshots de docs/history y dan n=20 a 7 días.
                        # El estudio transversal sobre el universo (6265 obs) no
                        # encuentra efecto — si acaso el contrario — pero cubre 6
                        # semanas de mercado alcista y no basta para fijar un umbral.
                        'short_percent_float': row.get('short_percent_float'),
                        'sector': row.get('sector', 'N/A'),
                        'market_regime': row.get('market_regime', 'N/A'),
                        'entry_readiness': row.get('entry_readiness'),
                        'entry_readiness_reason': row.get('entry_readiness_reason'),
                        # Ver la nota del bloque VALUE: capturado para poder medir algún día si el ajuste de cerebro ayuda.
                        'cerebro_signal': row.get('cerebro_signal'),
                        'cerebro_score_adj': row.get('cerebro_score_adj'),
                        'return_7d': None, 'return_14d': None, 'return_30d': None,
                        'price_7d': None, 'price_14d': None, 'price_30d': None,
                        'win_7d': None, 'win_14d': None, 'win_30d': None,
                        'max_drawdown_30d': None,
                        'status': 'ACTIVE'
                    }
                    self.recommendations = pd.concat(
                        [self.recommendations, pd.DataFrame([rec])],
                        ignore_index=True
                    )
                    cooldown_tickers.add(ticker)
                    mom_recorded += 1
                print(f"  Recorded {mom_recorded} MOMENTUM signals")

        # ── Estrategias de corto plazo: REBOTES ────────────────────────────
        # Se emitían desde hace meses SIN registrarse, así que no había forma
        # de saber si aciertan: 0 filas en el tracker frente a 805 de VALUE.
        # Un sistema que emite señales que nadie mide es un sistema a ciegas —
        # y el usuario decide con ellas.
        #
        # Horizonte propio: estas son de 1-5 días, así que el 7d ya es tarde y
        # el 30d no dice nada. Se guardan target y stop del propio setup para
        # poder medir después lo que de verdad importa: si tocó target antes
        # que stop, no solo el retorno a fecha fija.
        bounce_recorded = 0
        for ruta, estrategia, col_precio in (
            (Path('docs/bounce_setups_broad.csv'), 'BOUNCE_BROAD', 'price'),
            (Path('docs/mean_reversion_opportunities.csv'), 'MEAN_REVERSION', 'current_price'),
            (Path('docs/rebote_tras_resultados.csv'), 'TRAS_RESULTADOS', 'price'),
            (Path('docs/rebote_tras_resultados_extendido.csv'), 'TRAS_RESULTADOS', 'price'),
        ):
            if not ruta.exists():
                continue
            try:
                bdf = pd.read_csv(ruta)
            except Exception as e:
                print(f"  no se pudo leer {ruta.name}: {e}")
                continue
            if bdf.empty or self._dato_caducado(bdf, ruta.name):
                continue
            for _, row in bdf.iterrows():
                ticker = str(row.get('ticker', '')).upper().strip()
                if not ticker:
                    continue
                precio = pd.to_numeric(row.get(col_precio), errors='coerce')
                if not precio or pd.isna(precio) or float(precio) <= 0:
                    continue
                # El vigía de resultados avisa en el after-hours o la
                # preapertura y el tracker no corre hasta la madrugada: la
                # señal es del día del aviso y a su precio, no de hoy.
                fecha = pd.to_datetime(row.get('fecha_aviso'), errors='coerce')
                fecha = today if pd.isna(fecha) else min(fecha.normalize(), today)
                # Sin cooldown de 21 días aquí: un rebote es un evento de
                # 1-5 días y el mismo ticker puede dar dos setups válidos en
                # un mes. Se evita solo el duplicado del MISMO día.
                ya = self.recommendations[
                    (self.recommendations['ticker'].astype(str).str.upper() == ticker)
                    & (self.recommendations['strategy'] == estrategia)
                    & (self.recommendations['signal_date'] == fecha)
                ] if not self.recommendations.empty else []
                if len(ya):
                    continue
                target = pd.to_numeric(row.get('target') or row.get('bounce_target'), errors='coerce')
                stop = pd.to_numeric(row.get('stop') or row.get('stop_loss'), errors='coerce')
                rec = {
                    'ticker': ticker,
                    'company_name': str(row.get('company_name') or ticker),
                    'strategy': estrategia,
                    'signal_date': fecha,
                    'signal_price': float(precio),
                    'value_score': pd.to_numeric(row.get('value_score'), errors='coerce'),
                    'momentum_score': pd.to_numeric(row.get('reversion_score'), errors='coerce'),
                    'risk_reward_ratio': pd.to_numeric(row.get('rr') or row.get('risk_reward'), errors='coerce'),
                    'short_percent_float': pd.to_numeric(row.get('short_pct_float'), errors='coerce'),
                    'sector': row.get('sector', 'N/A'),
                    'market_regime': row.get('market_regime', 'N/A'),
                    'target_price': float(target) if pd.notna(target) else None,
                    'stop_loss': float(stop) if pd.notna(stop) else None,
                    'status': 'ACTIVE',
                }
                self.recommendations = pd.concat(
                    [self.recommendations, pd.DataFrame([rec])], ignore_index=True)
                bounce_recorded += 1
        if bounce_recorded:
            print(f"  Recorded {bounce_recorded} señales de rebote (BOUNCE_BROAD / MEAN_REVERSION / TRAS_RESULTADOS)")

        # ── LEAPS ──────────────────────────────────────────────────────────
        # Mismo problema: se publican cada día y nadie mide si el contrato
        # recomendado habría ganado dinero. Se registra el SUBYACENTE — el
        # precio de la opción depende del contrato y no se puede seguir con
        # yfinance —, que al menos dice si la tesis de la acción acertó.
        leaps_recorded = 0
        leaps_path = Path('docs/leaps_opportunities.json')
        if leaps_path.exists():
            try:
                ldata = json.loads(leaps_path.read_text())
                for o in (ldata.get('opportunities') or [])[:10]:
                    ticker = str(o.get('ticker', '')).upper().strip()
                    spot = pd.to_numeric(o.get('spot'), errors='coerce')
                    if not ticker or not spot or pd.isna(spot):
                        continue
                    ya = self.recommendations[
                        (self.recommendations['ticker'].astype(str).str.upper() == ticker)
                        & (self.recommendations['strategy'] == 'LEAPS')
                        & (self.recommendations['signal_date'] == today)
                    ] if not self.recommendations.empty else []
                    if len(ya):
                        continue
                    pat = o.get('profit_at_target') or {}
                    rc = o.get('recommended_contract') or {}
                    # El contrato concreto que se recomendó. Sin esto solo se
                    # puede medir la acción, que no es lo que se compra.
                    occ = self._occ_symbol(ticker, rc.get('expiry'), rc.get('strike'))
                    entrada = pd.to_numeric(rc.get('mid'), errors='coerce')
                    self.recommendations = pd.concat([self.recommendations, pd.DataFrame([{
                        'ticker': ticker,
                        'company_name': str(o.get('company_name') or ticker),
                        'strategy': 'LEAPS',
                        'signal_date': today,
                        'signal_price': float(spot),
                        'option_symbol': occ,
                        'option_entry_price': entrada,
                        'value_score': pd.to_numeric(o.get('opportunity_score'), errors='coerce'),
                        'analyst_upside_pct': pd.to_numeric(o.get('analyst_upside_pct'), errors='coerce'),
                        'sector': o.get('sector', 'N/A'),
                        'target_price': pd.to_numeric(pat.get('target_price'), errors='coerce'),
                        'status': 'ACTIVE',
                    }])], ignore_index=True)
                    leaps_recorded += 1
            except Exception as e:
                print(f"  no se pudo leer leaps_opportunities.json: {e}")
        if leaps_recorded:
            print(f"  Recorded {leaps_recorded} señales LEAPS (subyacente + contrato)")

        # EU_VALUE pausado: WR 16%, avg -5.9%, alpha -6.6% en 738 señales (feb-may 2026)
        # El modelo europeo no tiene edge real — requiere revisión de scoring antes de reactivar
        # Para reactivar: cambiar EU_VALUE_PAUSED = False
        EU_VALUE_PAUSED = True
        if not EU_VALUE_PAUSED:
            pass  # reactivar aquí cuando el scoring EU esté calibrado
        print("  EU_VALUE pausado (WR 16% en backtest — sin edge)")

        total = signals_recorded + mom_recorded + bounce_recorded + leaps_recorded
        print(f"  Total new signals recorded: {total}")
        self._save_recommendations()

    def _prioridades_abiertas(self) -> pd.DataFrame:
        r = self.recommendations
        if r.empty or 'value_grupo' not in r.columns:
            return r.iloc[0:0]
        abierta = r['exit_reason'].isna() if 'exit_reason' in r.columns else pd.Series(True, index=r.index)
        return r[(r['strategy'] == 'VALUE') & (r['value_grupo'] == 'PRIORIDAD') & abierta]

    def cerrar_prioridades(self, docs: Path = Path('docs'), hoy: pd.Timestamp | None = None) -> int:
        """Cierra la idea de Prioridad abierta cuando la regla dice vender.

        El motivo es el de `position_sizer.motivos_de_venta` (value_bands.motivo_de_venta),
        el mismo que avisa en Mi cartera; el precio, el del cálculo de hoy. Sin precio no
        se cierra: un cierre a un precio inventado ensucia el historial para siempre.
        """
        from position_sizer import motivos_de_venta
        hoy = (hoy or pd.Timestamp.now()).normalize()
        motivos = {t: m for t, m in motivos_de_venta(docs).items() if m}
        abiertas = self._prioridades_abiertas()
        if not motivos or abiertas.empty:
            return 0
        try:
            fund = pd.read_csv(docs / 'fundamental_scores.csv', usecols=['ticker', 'current_price'])
            precios = dict(zip(fund['ticker'].astype(str).str.upper(), pd.to_numeric(fund['current_price'], errors='coerce')))
        except (OSError, ValueError):
            return 0
        for c in ('exit_date', 'exit_motivo', 'exit_reason'):
            if c not in self.recommendations.columns:
                self.recommendations[c] = None
            self.recommendations[c] = self.recommendations[c].astype(object)
        for c in ('exit_price', 'exit_day', 'exit_pnl_pct'):
            if c not in self.recommendations.columns:
                self.recommendations[c] = np.nan
        cerradas = 0
        for idx, r in abiertas.iterrows():
            t = str(r['ticker']).upper().strip()
            precio = precios.get(t)
            if t not in motivos or precio is None or not precio > 0:
                continue
            entrada = float(r['signal_price'])
            self.recommendations.at[idx, 'exit_price'] = round(float(precio), 2)
            self.recommendations.at[idx, 'exit_date'] = hoy.strftime('%Y-%m-%d')
            self.recommendations.at[idx, 'exit_day'] = (hoy - pd.Timestamp(r['signal_date']).normalize()).days
            self.recommendations.at[idx, 'exit_reason'] = 'VENTA_REGLA'
            self.recommendations.at[idx, 'exit_motivo'] = motivos[t]
            self.recommendations.at[idx, 'exit_pnl_pct'] = round((float(precio) / entrada - 1) * 100, 2)
            print(f"  Vendida {t}: {motivos[t]} ({(float(precio) / entrada - 1) * 100:+.1f} %)")
            cerradas += 1
        return cerradas

    def historial_ideas(self, docs: Path = Path('docs'), hoy: pd.Timestamp | None = None) -> dict:
        """Cada idea de Prioridad con su entrada, su salida (o el precio de hoy) y el S&P
        en esos mismos días. Lo pinta la página de Resultados (docs/historial_ideas.json)."""
        hoy = (hoy or pd.Timestamp.now()).normalize()
        r = self.recommendations
        if r.empty or 'value_grupo' not in r.columns:
            return {}
        ideas = r[(r['strategy'] == 'VALUE') & (r['value_grupo'] == 'PRIORIDAD')].copy()
        if ideas.empty:
            return {}
        try:
            fund = pd.read_csv(docs / 'fundamental_scores.csv', usecols=['ticker', 'current_price'])
            actual = dict(zip(fund['ticker'].astype(str).str.upper(), pd.to_numeric(fund['current_price'], errors='coerce')))
        except (OSError, ValueError):
            actual = {}
        inicio = pd.Timestamp(ideas['signal_date'].min()).normalize() - timedelta(days=7)
        spy = _historial('SPY', inicio.strftime('%Y-%m-%d'), (hoy + timedelta(days=1)).strftime('%Y-%m-%d'))
        # yfinance trae a veces días sin cierre: un NaN aquí tumbó el registro entero el
        # 4-dic-2026 (json con allow_nan=False). Fuera los huecos antes de buscar el precio.
        spy = spy['Close'].dropna() if not spy.empty else pd.Series(dtype=float)

        def spy_en(fecha: pd.Timestamp):
            antes = spy[spy.index.normalize() <= fecha]
            return float(antes.iloc[-1]) if not antes.empty else None

        def _num(v):
            v = pd.to_numeric(v, errors='coerce')
            return None if pd.isna(v) else float(v)

        def _pct(a, b):
            if not a or not b:
                return None
            r = (b / a - 1) * 100
            return round(r, 2) if math.isfinite(r) else None

        def _txt(v):
            return '' if v is None or (isinstance(v, float) and pd.isna(v)) else str(v)

        lista = []
        for _, f in ideas.sort_values('signal_date').iterrows():
            t = str(f['ticker']).upper().strip()
            entrada = pd.Timestamp(f['signal_date']).normalize()
            p0 = _num(f.get('signal_price'))
            abierta = pd.isna(f.get('exit_reason')) or f.get('exit_reason') != 'VENTA_REGLA'
            salida = None if abierta else pd.Timestamp(f.get('exit_date')).normalize()
            p1 = _num(actual.get(t)) if abierta else _num(f.get('exit_price'))
            s0, s1 = spy_en(entrada), spy_en(salida or hoy)
            lista.append({
                'ticker': t, 'empresa': _txt(f.get('company_name')) or t,
                'entrada': entrada.strftime('%Y-%m-%d'), 'precio_entrada': p0,
                'salida': salida.strftime('%Y-%m-%d') if salida is not None else None,
                'precio_salida': p1, 'motivo_salida': None if abierta else _txt(f.get('exit_motivo')),
                'abierta': bool(abierta), 'dias': int(((salida or hoy) - entrada).days),
                'resultado_pct': _pct(p0, p1),
                'sp500_pct': _pct(s0, s1),
                'puede_doblar': str(f.get('value_dobla')).strip().lower() == 'true',
            })
        cerradas = [i for i in lista if not i['abierta'] and i['resultado_pct'] is not None]
        def media(c):
            v = [i[c] for i in cerradas if i[c] is not None]
            return round(sum(v) / len(v), 2) if v else None
        return {'generado': hoy.strftime('%Y-%m-%d'), 'ideas': lista, 'resumen': {
            'ideas': len(lista), 'cerradas': len(cerradas), 'abiertas': sum(i['abierta'] for i in lista),
            'ganadoras': sum(i['resultado_pct'] > 0 for i in cerradas),
            'le_ganan_al_sp500': sum(i['sp500_pct'] is not None and i['resultado_pct'] > i['sp500_pct'] for i in cerradas),
            'resultado_medio_pct': media('resultado_pct'), 'sp500_medio_pct': media('sp500_pct')}}

    def update_performance(self):
        """Check actual returns for past recommendations"""
        if self.recommendations.empty:
            print("  No recommendations to update")
            return

        today = pd.Timestamp.now().normalize()
        updated = 0

        # ── Download benchmarks once for the full date range ──────────────────
        # SPY = benchmark for VALUE US / MOMENTUM
        # VGK = benchmark for EU_VALUE (Vanguard FTSE Europe)
        bench_hists: dict[str, pd.DataFrame] = {}
        # Además de las ACTIVE, backfillea horizontes largos (90/180d) en las
        # COMPLETED: una tesis value se juzga a trimestres, no a 30 días —
        # medir solo 7/14/30d es puntuar value picks con regla de trader.
        # SOLO filas con edad suficiente para llenar el checkpoint que les
        # falta — sin este gate se re-escaneaban ~190 tickers/día esperando
        # su 180d y el job core-scoring reventó su timeout de 60 min
        # (run 28682078892, cancelado a los 60:00 exactos el 3-jul).
        _recs = self.recommendations
        _age_days = (today - pd.to_datetime(_recs['signal_date'])).dt.days
        _needs_long = pd.Series(False, index=_recs.index)
        for _col, _min_age in (('return_90d', 90), ('return_180d', 180), ('return_365d', 365)):
            _missing = (pd.to_numeric(_recs[_col], errors='coerce').isna()
                        if _col in _recs.columns
                        else pd.Series(True, index=_recs.index))
            _needs_long |= _missing & (_age_days >= _min_age)
        active_all = _recs[(_recs['status'] == 'ACTIVE') | _needs_long].copy()
        if not FUERA_DE_EEUU:
            active_all = active_all[~active_all['strategy'].isin(ESTRATEGIAS_FUERA_DE_EEUU)]
        if not active_all.empty:
            earliest = pd.Timestamp(active_all['signal_date'].min()) - timedelta(days=1)
            bench_end = (today + timedelta(days=1)).strftime('%Y-%m-%d')
            bench_start = earliest.strftime('%Y-%m-%d')
            for bench in (['SPY', 'VGK'] if FUERA_DE_EEUU else ['SPY']):
                try:
                    h = yf.Ticker(bench).history(start=bench_start, end=bench_end)
                    if not h.empty:
                        if h.index.tz is not None:
                            h.index = h.index.tz_localize(None)
                        bench_hists[bench] = h
                except Exception as e:
                    print(f"    Warning: could not download {bench}: {e}")
        # ──────────────────────────────────────────────────────────────────────

        # Group by ticker to batch yfinance calls
        active = active_all.copy()
        tickers_to_check = active['ticker'].unique()

        print(f"  Checking {len(tickers_to_check)} tickers for performance updates...")

        for ticker in tickers_to_check:
            ticker_recs = active_all[active_all['ticker'] == ticker]

            # Fetch price history
            try:
                earliest_date = ticker_recs['signal_date'].min()
                start_date = pd.Timestamp(earliest_date) - timedelta(days=1)
                hist = _historial(ticker, start_date.strftime('%Y-%m-%d'),
                                  (today + timedelta(days=1)).strftime('%Y-%m-%d'))
                if hist.empty:
                    continue

                for idx, rec in ticker_recs.iterrows():
                    signal_date = pd.Timestamp(rec['signal_date'])
                    signal_price = float(rec['signal_price'])
                    days_since = (today - signal_date).days

                    # Get prices at 7d..365d checkpoints (90/180/365d = horizonte
                    # real de una tesis value; 7-30d mide ruido/momentum)
                    for period, col_return, col_price, col_win in [
                        (7, 'return_7d', 'price_7d', 'win_7d'),
                        (14, 'return_14d', 'price_14d', 'win_14d'),
                        (30, 'return_30d', 'price_30d', 'win_30d'),
                        (90, 'return_90d', 'price_90d', 'win_90d'),
                        (180, 'return_180d', 'price_180d', 'win_180d'),
                        (365, 'return_365d', 'price_365d', 'win_365d'),
                    ]:
                        if days_since >= period and pd.isna(rec.get(col_return)):
                            check_date = signal_date + timedelta(days=period)
                            # Find closest trading day
                            mask = hist.index >= check_date
                            if mask.any():
                                check_price = float(hist.loc[mask, 'Close'].iloc[0])
                                # LSE GBp/GBP sanity: if prices differ by ~100x, correct
                                if signal_price > 0 and check_price > 0:
                                    ratio = check_price / signal_price
                                    if ratio < 0.02:   # signal in GBp, fetch in GBP
                                        check_price = check_price * 100
                                    elif ratio > 50:   # signal in GBP, fetch in GBp
                                        check_price = check_price / 100
                                pct_return = ((check_price - signal_price) / signal_price) * 100
                                self.recommendations.at[idx, col_return] = round(pct_return, 2)
                                self.recommendations.at[idx, col_price] = round(check_price, 2)
                                self.recommendations.at[idx, col_win] = pct_return > 0
                                updated += 1

                                # ── Alpha vs benchmark ────────────────────────
                                strategy = rec.get('strategy', 'VALUE')
                                bench_key = 'VGK' if strategy == 'EU_VALUE' else 'SPY'
                                bench_col_ret  = f'benchmark_return_{period}d'
                                bench_col_alpha = f'alpha_{period}d'
                                if bench_key in bench_hists and pd.isna(rec.get(bench_col_ret)):
                                    bh = bench_hists[bench_key]
                                    b_signal_mask = bh.index >= signal_date
                                    b_check_mask  = bh.index >= check_date
                                    if b_signal_mask.any() and b_check_mask.any():
                                        b_signal_price = float(bh.loc[b_signal_mask, 'Close'].iloc[0])
                                        b_check_price  = float(bh.loc[b_check_mask,  'Close'].iloc[0])
                                        if b_signal_price > 0:
                                            bench_ret = ((b_check_price - b_signal_price) / b_signal_price) * 100
                                            alpha     = pct_return - bench_ret
                                            self.recommendations.at[idx, bench_col_ret]   = round(bench_ret, 2)
                                            self.recommendations.at[idx, bench_col_alpha] = round(alpha, 2)
                                # ─────────────────────────────────────────────

                    # Max drawdown over 30 days
                    if days_since >= 7 and pd.isna(rec.get('max_drawdown_30d')):
                        window_end = min(signal_date + timedelta(days=30), today)
                        window = hist[(hist.index >= signal_date) & (hist.index <= window_end)]
                        if not window.empty:
                            min_price = float(window['Low'].min())
                            drawdown = ((min_price - signal_price) / signal_price) * 100
                            self.recommendations.at[idx, 'max_drawdown_30d'] = round(drawdown, 2)

                    # Simulate stop/target exit (daily check for active signals)
                    stop = rec.get('stop_loss')
                    target = rec.get('target_price')
                    # Lo registrado con grupo (Value US desde el 7-nov-2026) no tiene stop
                    # ni se vende al objetivo del analista: una idea de Prioridad se cierra
                    # cuando la regla dice vender (cerrar_prioridades); OBSERVAR no es compra.
                    # Esto le ponía «STOP» a INTU y «TARGET» a BRO, PGR y PAYX.
                    if (pd.isna(rec.get('exit_reason')) and pd.isna(rec.get('value_grupo')) and
                            stop and target and not pd.isna(stop) and not pd.isna(target)):
                        stop_f = float(stop)
                        target_f = float(target)
                        sim_end = min(signal_date + timedelta(days=45), today)
                        sim_window = hist[(hist.index > signal_date) & (hist.index <= sim_end)]
                        # Sin sesiones tras la señal (la de hoy) el for no da
                        # vueltas y el else leía sim_day sin definir: la
                        # excepción saltaba el resto de señales del ticker
                        sim_day = 0
                        for sim_day, (sim_dt, sim_row) in enumerate(sim_window.iterrows(), 1):
                            if sim_row['Low'] <= stop_f:
                                self.recommendations.at[idx, 'exit_price'] = round(stop_f, 2)
                                self.recommendations.at[idx, 'exit_day'] = sim_day
                                self.recommendations.at[idx, 'exit_reason'] = 'STOP'
                                break
                            elif sim_row['High'] >= target_f:
                                self.recommendations.at[idx, 'exit_price'] = round(target_f, 2)
                                self.recommendations.at[idx, 'exit_day'] = sim_day
                                self.recommendations.at[idx, 'exit_reason'] = 'TARGET'
                                break
                        else:
                            if sim_day >= 30:
                                last_p = float(sim_window['Close'].iloc[-1]) if not sim_window.empty else signal_price
                                self.recommendations.at[idx, 'exit_price'] = round(last_p, 2)
                                self.recommendations.at[idx, 'exit_day'] = sim_day
                                self.recommendations.at[idx, 'exit_reason'] = 'TIME_30D'

                    # Mark completed if 30d has passed
                    if days_since >= 30 and not pd.isna(self.recommendations.at[idx, 'return_30d']):
                        self.recommendations.at[idx, 'status'] = 'COMPLETED'

                time.sleep(1.0)  # Rate limiting

            except Exception as e:
                print(f"    Error checking {ticker}: {e}")
                continue

        print(f"  Updated {updated} performance checkpoints")
        self._save_recommendations()

    # Una opción ilíquida no cotiza todos los días: de las últimas 20 sesiones,
    # AXP280121C00250000 e ICE280121C00115000 solo tenían 4 cierres. Se admite
    # el primer cierre REAL dentro de esta ventana tras el checkpoint; pasada
    # la ventana se deja vacío en vez de arrastrar un precio de hace un mes.
    VENTANA_LIQUIDEZ_DIAS = 10

    def update_leaps_contracts(self):
        """Mide el CONTRATO recomendado, no solo la acción.

        Son dos preguntas distintas y las dos importan: el subyacente dice si
        la tesis sobre la empresa acertó, el contrato dice si se ganó dinero.
        Con apalancamiento de ~2,5x no se deducen el uno del otro, y hasta hoy
        solo se medía el primero — de la sección que el usuario considera de
        las más lucrativas no se sabía nada.
        """
        if self.recommendations.empty or 'option_symbol' not in self.recommendations.columns:
            return

        today = pd.Timestamp.now().normalize()
        pendientes = self.recommendations[
            self.recommendations['option_symbol'].notna()
            & (self.recommendations['strategy'] == 'LEAPS')
        ]
        if pendientes.empty:
            print("  LEAPS: ninguna señal con contrato registrado todavía")
            return

        checkpoints = [(7, 'option_return_7d', 'option_price_7d'),
                       (14, 'option_return_14d', 'option_price_14d'),
                       (30, 'option_return_30d', 'option_price_30d'),
                       (90, 'option_return_90d', 'option_price_90d'),
                       (180, 'option_return_180d', 'option_price_180d')]

        actualizados = sin_datos = 0
        for simbolo, filas in pendientes.groupby('option_symbol'):
            # ¿le falta algún checkpoint que ya tenga edad para rellenarse?
            def _falta(fila):
                edad = (today - pd.Timestamp(fila['signal_date'])).days
                return any(edad >= d and pd.isna(fila.get(c)) for d, c, _ in checkpoints)
            if not filas.apply(_falta, axis=1).any():
                continue

            try:
                inicio = pd.Timestamp(filas['signal_date'].min()) - timedelta(days=1)
                hist = yf.Ticker(str(simbolo)).history(
                    start=inicio.strftime('%Y-%m-%d'),
                    end=(today + timedelta(days=1)).strftime('%Y-%m-%d'))
            except Exception as exc:
                print(f"    {simbolo}: error al bajar el contrato — {str(exc)[:90]}")
                continue
            if hist.empty:
                sin_datos += 1
                continue
            if hist.index.tz is not None:
                hist.index = hist.index.tz_localize(None)

            for idx, fila in filas.iterrows():
                entrada = pd.to_numeric(fila.get('option_entry_price'), errors='coerce')
                if pd.isna(entrada) or entrada <= 0:
                    continue
                emision = pd.Timestamp(fila['signal_date'])
                edad = (today - emision).days
                for dias, col_ret, col_precio in checkpoints:
                    if edad < dias or pd.notna(fila.get(col_ret)):
                        continue
                    objetivo = emision + timedelta(days=dias)
                    ventana = hist.index[(hist.index >= objetivo) &
                                         (hist.index <= objetivo + timedelta(days=self.VENTANA_LIQUIDEZ_DIAS))]
                    if len(ventana) == 0:
                        continue
                    cierre = float(hist.loc[ventana[0], 'Close'])
                    if cierre <= 0:
                        continue
                    self.recommendations.at[idx, col_ret] = round(((cierre - float(entrada)) / float(entrada)) * 100, 2)
                    self.recommendations.at[idx, col_precio] = round(cierre, 2)
                    actualizados += 1

        print(f"  LEAPS contratos: {actualizados} checkpoints"
              + (f" · {sin_datos} contratos sin cotización" if sin_datos else ""))
        if actualizados:
            self._save_recommendations()

    def generate_summary(self) -> dict:
        """Generate performance summary statistics"""
        if self.recommendations.empty:
            summary = {
                'total_signals': 0,
                'message': 'No recommendations tracked yet',
                'generated_at': datetime.now().isoformat()
            }
            self._save_summary(summary)
            return summary

        df = self.recommendations

        # Core VALUE strategies only — exclude MOMENTUM/Bounce/Entry (different logic, distorts stats)
        VALUE_STRATEGIES = {'VALUE', 'EU_VALUE'} if FUERA_DE_EEUU else {'VALUE'}
        value_core_all = df[df['strategy'].isin(VALUE_STRATEGIES)]

        # ── Clean data cut: ignore contaminated signals before 2026-04-08 ──────
        # Before Apr-8: EU recorded full universe (50/day), US recorded unfiltered (30-80/day).
        # From Apr-8: proper 4-6 filtered signals/day. Stats use clean data only.
        CLEAN_FROM = pd.Timestamp('2026-04-08')
        value_core = value_core_all[value_core_all['signal_date'] >= CLEAN_FROM].copy()

        # ── Y además: POLÍTICA VIGENTE, no solo periodo limpio ────────────────
        # "Desde abril" no basta. En abril todavía se emitían señales con upside
        # >= UPSIDE_ALTO, que hoy el integrator rechaza de plano
        # (value_score = 0). Son 59 de las 120 del periodo limpio, y son las
        # peores con diferencia: 1,7% de acierto a 30d y -8,28% de media.
        # Mezclarlas describe una política MUERTA y hunde el resultado del
        # sistema actual — el resumen publicaba 21,0% / -4,68% a 30d cuando lo
        # que hoy se emite va al 48,8% / +0,51%, y a 90d 66,7% / +3,46%.
        #
        # Es el mismo error que el periodo contaminado, un nivel más abajo: no
        # basta con que la señal sea reciente, tiene que ser una que el sistema
        # emitiría HOY. Al añadir un filtro duro nuevo, añadirlo también aquí.
        _antes = len(value_core)
        value_core = solo_politica_vigente(value_core).copy()
        _obsoletas = _antes - len(value_core)
        if _obsoletas:
            print(f"  Política vigente: fuera {_obsoletas} señales con upside "
                  f">={UPSIDE_ALTO:.0f}% (hoy serían hard-reject, no describen al sistema actual)")

        # For 30d completed stats, clean signals don't have 30d yet (too recent).
        # Golden zone retroactiva: score>=60 y la banda dorada de value_bands,
        # para que el histórico mida la MISMA población que se emite hoy.
        #
        # Dos correcciones (7-ago-2026), ambas medidas:
        #  · El tope pasa de UPSIDE_ALTO (30) a UPSIDE_GOLDEN_MAX (25),
        #    que es lo que `record_signals` registra desde hoy. Además el tramo
        #    25-30 es el que destruye el retorno: con datos LIMPIOS a 90d,
        #    [10,25) da alpha +4,55% y [10,30) da -2,60% (sin filtro: -8,48%).
        #    El orden se repite en el contaminado (+4,54 vs +1,48), así que no
        #    es un artefacto de la muestra pequeña del periodo limpio.
        #  · Fuera el filtro `_rr >= 2.0`: R:R es `analyst_upside_pct / 8.0`
        #    (corr +1.0000 sobre 1479 señales), así que sólo recortaba la banda
        #    a upside>=16 por la puerta de atrás, tirando el tramo 10-16.
        _hist_us = value_core_all[value_core_all['strategy'] == 'VALUE'].copy()
        _score = pd.to_numeric(_hist_us['value_score'], errors='coerce')
        _up    = pd.to_numeric(_hist_us['analyst_upside_pct'], errors='coerce')
        golden_hist = _hist_us[(_score >= 60)
                               & (_up >= UPSIDE_MIN) & (_up < UPSIDE_GOLDEN_MAX)].copy()

        # EU: mismo problema con los horizontes largos — las señales del clean
        # period aún no cumplen 90d. Usamos TODO el histórico EU (no hay zona
        # dorada definida para EU) para que 90d tenga base real ya (~674
        # señales); 180/365d se llenan al envejecer.
        eu_hist = value_core_all[value_core_all['strategy'] == 'EU_VALUE'].copy()

        # Combinado para el win rate global a horizonte largo (overall 90d+)
        long_hist = pd.concat([golden_hist, eu_hist], ignore_index=True)

        # Overall stats (VALUE core only)
        total = len(value_core)
        unique_tickers = value_core['ticker'].nunique()
        date_range = f"{CLEAN_FROM.date()} to {value_core['signal_date'].max().date()}" if not value_core.empty else ''

        # Win rates by period
        def win_stats(col_return, col_win, subset=None):
            d = subset if subset is not None else value_core
            vacio = {'count': 0, 'win_rate': None, 'avg_return': None,
                     'median_return': None, 'best': None, 'worst': None,
                     'ci_low': None, 'ci_high': None}
            if col_return not in d.columns:   # 90/180d aún sin backfillear
                return dict(vacio)
            valid = d[d[col_return].notna()]
            if valid.empty:
                return dict(vacio)
            wins = valid[valid[col_win] == True]
            lo, hi = _wilson(len(wins), len(valid))
            return {
                'count': len(valid),
                'win_rate': round(len(wins) / len(valid) * 100, 1),
                # Intervalo de Wilson al 95%. Sin él, un 100% con n=8 y un
                # 66,7% con n=27 se ven igual en pantalla, y el primero es
                # ruido: su intervalo real va del 67% al 100%. El 9-sep-2026
                # se estuvo a punto de proponer un filtro nuevo basándose en
                # un tramo de n=8 que parecía perfecto.
                'ci_low': lo,
                'ci_high': hi,
                'avg_return': round(valid[col_return].mean(), 2),
                'median_return': round(valid[col_return].median(), 2),
                'best': round(valid[col_return].max(), 2),
                'worst': round(valid[col_return].min(), 2),
            }

        _leaps = df[df['strategy'] == 'LEAPS']

        # Edad de la señal LEAPS más antigua: dice cuándo habrá primera lectura
        # a 90 días. Sin esto, un bloque vacío parece un fallo cuando lo que
        # pasa es que el seguimiento acaba de empezar.
        _edad_leaps = None
        if len(_leaps) and 'signal_date' in _leaps.columns:
            _fechas = pd.to_datetime(_leaps['signal_date'], errors='coerce').dropna()
            if len(_fechas):
                _edad_leaps = (pd.Timestamp(datetime.now().date()) - _fechas.min()).days

        def _stats_contrato(col):
            """Igual que win_stats pero sobre el retorno del CONTRATO, que no
            tiene columna win_* propia: el signo del retorno la define."""
            vacio = {'count': 0, 'win_rate': None, 'avg_return': None,
                     'median_return': None, 'best': None, 'worst': None,
                     'ci_low': None, 'ci_high': None}
            if col not in _leaps.columns:
                return dict(vacio)
            valid = _leaps[_leaps[col].notna()]
            if valid.empty:
                return dict(vacio)
            ganadoras = int((valid[col] > 0).sum())
            lo, hi = _wilson(ganadoras, len(valid))
            return {
                'count': len(valid),
                'win_rate': round(ganadoras / len(valid) * 100, 1),
                'ci_low': lo, 'ci_high': hi,
                'avg_return': round(valid[col].mean(), 2),
                'median_return': round(valid[col].median(), 2),
                'best': round(valid[col].max(), 2),
                'worst': round(valid[col].min(), 2),
            }

        # By strategy (VALUE core only — clean period)
        value_df  = value_core[value_core['strategy'] == 'VALUE']
        eu_df     = value_core[value_core['strategy'] == 'EU_VALUE']
        mom_df    = df[df['strategy'] == 'MOMENTUM']  # kept separate, not mixed in

        # Conviction slice: golden zone historical (126 signals, 73% win rate, +5.1% avg 30d)
        conviction_df = golden_hist

        # Sector analysis — PERIODO LIMPIO, US VALUE.
        #
        # Antes salía de `golden_hist`, que es todo el histórico (79 señales
        # contaminadas + 24 limpias). No es un matiz académico: este dict lo
        # consume `super_score_integrator.py` para sumar o restar hasta 12
        # puntos al value_score de cada ticker, así que un sesgo aquí mueve
        # la lista publicada.
        #
        # Contrastado sector a sector, el periodo contaminado NO predice al
        # limpio: correlación de win-rate entre ambos +0,26 (30d) y +0,41
        # (90d) sobre los únicos 4 sectores con n>=15 en los dos — nada con
        # esa muestra. Y el sesgo es sistemático, no ruido: TODOS los sectores
        # rinden peor en limpio (Communication Services 65,3%→12,5%,
        # Technology 63,0%→24,1% a 90d), porque el periodo contaminado
        # registraba 30-80 señales sin filtrar al día, otra población.
        # Con eso, Financial Services cobraba +5 puntos por un 74,6% que en
        # datos limpios es 42,9%.
        #
        # US VALUE porque es a lo que el integrator aplica el ajuste, y sin el
        # corte golden porque con él ningún sector llega a muestra mínima.
        # Donde no haya muestra limpia suficiente no habrá ajuste, que es la
        # respuesta correcta a "no lo sé".
        sector_perf = {}
        _sector_base = value_core[value_core['strategy'] == 'VALUE']
        for sector in _sector_base['sector'].unique():
            sdf = _sector_base[(_sector_base['sector'] == sector) & _sector_base['return_30d'].notna()]
            if len(sdf) >= 2:
                sector_perf[sector] = {
                    'count': len(sdf),
                    'avg_30d': round(sdf['return_30d'].mean(), 2),
                    'win_rate_30d': round((sdf['return_30d'] > 0).sum() / len(sdf) * 100, 1)
                }

        # Score correlation — golden zone historical (score variance is meaningful here)
        score_corr = None
        if not golden_hist.empty and golden_hist['return_30d'].notna().sum() >= 5:
            valid = golden_hist[golden_hist['return_30d'].notna() & golden_hist['value_score'].notna()]
            if len(valid) >= 5:
                score_corr = round(valid['value_score'].corr(valid['return_30d']), 3)

        # Ensure company_name column exists (backfill from ticker for old rows)
        if 'company_name' not in value_core.columns:
            value_core = value_core.copy()
            value_core['company_name'] = value_core['ticker']
        else:
            value_core = value_core.copy()
            value_core['company_name'] = value_core['company_name'].fillna(value_core['ticker'])

        # Top/Bottom performers — VALUE core only, extreme returns excluded.
        #
        # 9-sep-2026: iban a 14 DÍAS. Una tesis value se juega en trimestres y
        # el propio panel de horizontes lo dice con estas palabras ("el 7-30d
        # mide ruido de corto plazo y no dice nada útil aquí") — mientras el
        # ranking de arriba premiaba justo ese ruido. Un pick que sube un 18%
        # en dos semanas no es el mejor pick: es el más volátil.
        #
        # Se ordena por el horizonte más largo que ya tenga dato, y se publica
        # CUÁL es, para que la pantalla lo etiquete en vez de dar por hecho
        # que son 14d. Sin dato a ningún horizonte, la lista va vacía: no se
        # rellena con 7d para tener algo que enseñar.
        _candidatos = [h for h in ('return_365d', 'return_180d', 'return_90d',
                                   'return_30d', 'return_14d')
                       if h in value_core.columns and value_core[h].notna().any()]
        # El más largo con muestra decente; si ninguno la tiene, el que más
        # datos tenga. Sin el segundo criterio, una única fila suelta a 365d
        # secuestraría el ranking a un horizonte casi vacío — y sin el
        # primero, una muestra pequeña se quedaba sin ranking ninguno.
        horizonte = next(
            (h for h in _candidatos if value_core[h].notna().sum() >= 5),
            max(_candidatos, key=lambda h: value_core[h].notna().sum(), default=None),
        )
        if horizonte is None:
            top5, bottom5, perf_horizon = [], [], None
        else:
            perf_horizon = horizonte.replace('return_', '')
            perf_cols = ['ticker', 'company_name', 'strategy', 'signal_date',
                         'signal_price', horizonte]
            valid_ret = value_core[value_core[horizonte].notna()
                                   & (value_core[horizonte] > -95)
                                   & (value_core[horizonte] < 500)]
            if valid_ret.empty:
                top5, bottom5 = [], []
            else:
                top_by_ticker = valid_ret.loc[valid_ret.groupby('ticker')[horizonte].idxmax()]
                bot_by_ticker = valid_ret.loc[valid_ret.groupby('ticker')[horizonte].idxmin()]
                # `return_pct` normaliza el nombre: la pantalla no debe tener
                # que saber a qué horizonte se ordenó para leer el número.
                # Las mejores, solo las que ganan; las peores, solo las que pierden. Con
                # pocas negativas, «las cinco más bajas» metía a AUTO.L con +4,43 % entre
                # las peores, pintada en rojo (3-dic-2026).
                ganan = top_by_ticker[top_by_ticker[horizonte] > 0]
                pierden = bot_by_ticker[bot_by_ticker[horizonte] < 0]
                top5 = [{**r, 'return_pct': r.pop(horizonte)}
                        for r in ganan.sort_values(horizonte, ascending=False).head(5)[perf_cols].to_dict('records')]
                bottom5 = [{**r, 'return_pct': r.pop(horizonte)}
                           for r in pierden.sort_values(horizonte).head(5)[perf_cols].to_dict('records')]

        # Recent active signals — VALUE core only
        active_df = value_core[value_core['status'] == 'ACTIVE'].sort_values('signal_date', ascending=False)
        signal_cols = ['ticker', 'company_name', 'strategy', 'signal_date', 'signal_price', 'sector', 'value_score']
        recent_signals = active_df.head(20)[
            [c for c in signal_cols if c in active_df.columns]
        ].to_dict('records')
        today_ts = pd.Timestamp.now().normalize()
        for s in recent_signals:
            sig_dt = pd.Timestamp(s['signal_date'])
            s['days_active'] = int((today_ts - sig_dt).days)
            s['first_result_date'] = (sig_dt + pd.Timedelta(days=7)).strftime('%Y-%m-%d')
            s['signal_date'] = sig_dt.strftime('%Y-%m-%d')

        summary = {
            'total_signals': total,
            'unique_tickers': unique_tickers,
            'date_range': date_range,
            'active_signals': int((value_core['status'] == 'ACTIVE').sum()),
            'completed_signals': int((value_core['status'] == 'COMPLETED').sum()),

            # Una sola población: las señales que el filtro de hoy sí emite.
            # Antes 90/180/365d salían de long_hist (golden US + TODO el EU
            # pre-abril, sin filtrar) mientras 7/14/30d salían del clean period:
            # el salto de 30d (23.7%) a 90d (46.6%) no era la tesis madurando,
            # era el gráfico cambiando de muestra por debajo. El histórico sigue
            # publicado aparte, en 'long_hist_reference'.
            # Sin 7/14/30d: esta app no va del corto plazo y a esos plazos el
            # sistema no tiene ventaja medible (29% de aciertos a 7d sobre 1692
            # señales). Publicarlos invitaba a leer "el sistema falla" cuando lo
            # que dicen es "todavía no ha pasado nada". Ver horizontes.py. La
            # excepción, en bounce_strategies, sí es de corto plazo por diseño.
            'overall': {h: win_stats(f'return_{h}', f'win_{h}')
                        for h in ('90d', '180d', '365d')},

            # Histórico largo (golden zone US + EU completo, incluye el periodo
            # contaminado): más muestra, otra población. Sirve de contraste, NO
            # de titular — no es comparable con 'overall'.
            'long_hist_reference': {
                '90d':  win_stats('return_90d', 'win_90d', long_hist),
                '180d': win_stats('return_180d', 'win_180d', long_hist),
                '365d': win_stats('return_365d', 'win_365d', long_hist),
            },

            # Mixed bases below — legend for JSON consumers (counts differ on purpose)
            'stats_basis': {
                'clean_period': (
                    f'señales VALUE+EU_VALUE desde {CLEAN_FROM.date()} (filtrado correcto) Y '
                    f'que el sistema emitiría HOY: fuera las de upside >={UPSIDE_ALTO:.0f}%, '
                    f'que hoy son hard-reject. Eran 59 de 120 y las peores con diferencia '
                    f'(1,7% de acierto a 30d, -8,28% medio): describen una política muerta'),
                'clean_period_us_value': (
                    f'US VALUE desde {CLEAN_FROM.date()} — base del ajuste sectorial del '
                    'integrator. Antes usaba golden_zone_hist (contaminado): su win-rate '
                    'sectorial no predice al limpio (corr +0,26 a 30d) y lo infla en bloque'),
                'golden_zone_hist': (
                    f'histórico US VALUE retroactivo: score>=60 y upside en '
                    f'[{UPSIDE_MIN:.0f}, {UPSIDE_GOLDEN_MAX:.0f}) — misma población que se emite hoy. '
                    f'Incluye el periodo contaminado: es el único con datos 30d/90d suficientes'),
                'long_hist': 'golden zone US + histórico EU completo — incluye el periodo contaminado; más muestra, otra población',
                'sections': {
                    'overall': 'clean_period',
                    'long_hist_reference': 'long_hist',
                    'conviction': 'golden_zone_hist',
                    'value_strategy.7d/14d': 'clean_period',
                    'value_strategy.30d+': (
                        'clean_period en cuanto hay >=30 señales vencidas; '
                        'golden_zone_hist solo mientras no las haya, y entonces '
                        'la propia sección lo dice en "nota"'),
                    'sector_performance': 'clean_period_us_value',
                    'score_correlation': 'golden_zone_hist',
                },
            },

            # Golden zone historical slice (see stats_basis)
            'conviction': {
                '7d': (lambda d: {
                    'count': 0, 'win_rate': None, 'avg_return': None
                } if d.empty or d['return_7d'].notna().sum() == 0 else {
                    'count': int(d['return_7d'].notna().sum()),
                    'win_rate': round((d[d['win_7d'] == True]['return_7d'].notna().sum()) / d['return_7d'].notna().sum() * 100, 1),
                    'avg_return': round(d['return_7d'].dropna().mean(), 2),
                    'basis': 'golden_zone_hist',
                })(conviction_df),
            },

            # La lista por grupos (value_bands.nota_value), desde el 7-nov-2026.
            # Con el S&P al lado: un 74 % de aciertos a 180 días se leía como
            # ventaja, y en EE. UU. era +11,2 % con el S&P en +10,1 %.
            'value_grupos': {
                g: {h: {**win_stats(f'return_{h}', f'win_{h}', value_df[value_df['value_grupo'] == g]),
                        'contra_sp500': _alpha_stats(value_df[value_df['value_grupo'] == g],
                                                     f'alpha_{h}', f'return_{h}')['avg_alpha']}
                    for h in ('90d', '180d', '365d')}
                for g in ('PRIORIDAD', 'OBSERVAR')
            } if 'value_grupo' in value_df.columns else {},
            'value_strategy': {
                'count': len(value_df),
                # Se prefiere el periodo limpio en cuanto tiene muestra, y solo
                # se cae al histórico cuando no la hay — ver _mejor_base.
                **{h: _mejor_base(h, value_df, golden_hist, win_stats)
                   for h in ('90d', '180d', '365d')},
            },

            'eu_value_strategy': {
                'count': len(eu_df),
                # Histórico EU completo (como US con golden_hist) para tener base
                # a horizonte largo desde ya.
                **{h: ({**win_stats(f'return_{h}', f'win_{h}', eu_hist), 'basis': 'eu_full_hist'}
                       if not eu_hist.empty else {})
                   for h in ('90d', '180d', '365d')},
            },

            'momentum_strategy': {
                'count': len(mom_df),
            },

            # Estrategias de corto plazo. Horizonte propio: un rebote es de 1-5
            # días, así que el 7d ya llega tarde y el 30d no dice nada de si el
            # setup funcionó. Se mide a 7d como referencia más cercana que hay,
            # y sobre todo el TARGET/STOP, que es el criterio real del setup.
            'bounce_strategies': {
                nombre: {
                    'count': int(len(sub)),
                    **({'7d': win_stats('return_7d', 'win_7d', sub)} if len(sub) else {}),
                    'nota': ('horizonte real 1-5 días: el 7d es la medida más cercana '
                             'disponible, no el criterio del setup (target vs stop)'),
                }
                for nombre, sub in (
                    ('BOUNCE_BROAD', df[df['strategy'] == 'BOUNCE_BROAD']),
                    ('MEAN_REVERSION', df[df['strategy'] == 'MEAN_REVERSION']),
                )
            },
            'leaps_strategy': {
                'count': int(len(_leaps)),
                # Dos medidas, dos preguntas. El subyacente dice si la tesis
                # sobre la EMPRESA acertó; el contrato, si se habría ganado
                # dinero. Con apalancamiento ~2,5x no se deduce una de la otra.
                # LEAPS son calls a 2028: el horizonte es de años, así que medirlas
                # a 7 días no dice nada. Se publican los plazos largos aunque hoy
                # salgan vacíos — el seguimiento empezó hace pocas semanas — y se
                # dice explícitamente cuándo habrá primera lectura, que es más
                # útil que un número sin significado.
                'subyacente': {h: win_stats(f'return_{h}', f'win_{h}', _leaps)
                               for h in ('90d', '180d')} if len(_leaps) else {},
                'contrato': {h: _stats_contrato(f'option_return_{h}')
                             for h in ('90d', '180d')} if len(_leaps) else {},
                'edad_max_dias': int(_edad_leaps) if _edad_leaps is not None else None,
                'dias_hasta_primera_lectura': (max(0, 90 - int(_edad_leaps))
                                               if _edad_leaps is not None else None),
                'con_contrato': int(_leaps['option_symbol'].notna().sum()) if 'option_symbol' in _leaps else 0,
                'nota': ('el contrato se sigue por su símbolo OCC; son opciones poco '
                         'líquidas, así que un checkpoint sin cotización en 10 días '
                         'se queda vacío en vez de arrastrar un precio viejo'),
            },

            'sector_performance': sector_perf,
            'score_correlation': score_corr,
            'top_performers': top5,
            'worst_performers': bottom5,
            # A qué horizonte están ordenados los dos rankings de arriba, para
            # que la pantalla lo etiquete en vez de dar 14d por supuesto.
            'performers_horizon': perf_horizon,
            'recent_signals': recent_signals,

            'avg_max_drawdown': round(value_core['max_drawdown_30d'].mean(), 2) if value_core['max_drawdown_30d'].notna().sum() > 0 else None,

            # ── Alpha vs benchmark (SPY for VALUE US, VGK for EU_VALUE) ──────
            'alpha': {
                '365d': _alpha_stats(value_core, 'alpha_365d', 'return_365d'),
                '180d': _alpha_stats(value_core, 'alpha_180d', 'return_180d'),
                '90d': _alpha_stats(value_core, 'alpha_90d', 'return_90d'),
                '30d': _alpha_stats(value_core, 'alpha_30d', 'return_30d'),
                '14d': _alpha_stats(value_core, 'alpha_14d', 'return_14d'),
                '7d':  _alpha_stats(value_core, 'alpha_7d',  'return_7d'),
            },
            # Horizontes largos (90/180/365) desde el histórico completo
            # (golden_hist US / eu_hist EU), igual que value_strategy — el clean
            # period aún no cumple 90d. 14/30d desde el clean period (más limpio).
            'alpha_us': {
                '365d': _alpha_stats(golden_hist, 'alpha_365d', 'return_365d'),
                '180d': _alpha_stats(golden_hist, 'alpha_180d', 'return_180d'),
                '90d': _alpha_stats(golden_hist, 'alpha_90d', 'return_90d'),
                '30d': _alpha_stats(value_df, 'alpha_30d', 'return_30d'),
                '14d': _alpha_stats(value_df, 'alpha_14d', 'return_14d'),
            },
            'alpha_eu': {
                '365d': _alpha_stats(eu_hist, 'alpha_365d', 'return_365d'),
                '180d': _alpha_stats(eu_hist, 'alpha_180d', 'return_180d'),
                '90d': _alpha_stats(eu_hist, 'alpha_90d', 'return_90d'),
                '30d': _alpha_stats(eu_df, 'alpha_30d', 'return_30d'),
                '14d': _alpha_stats(eu_df, 'alpha_14d', 'return_14d'),
            },

            'generated_at': datetime.now().isoformat()
        }

        if not FUERA_DE_EEUU:
            # Sin Europa no hay sección de Europa: una tarjeta «VALUE EU» a cero se leía
            # como que Europa no funcionaba, no como que está apagada.
            summary.pop('eu_value_strategy', None)
            summary.pop('alpha_eu', None)
            summary['stats_basis']['clean_period'] = summary['stats_basis']['clean_period'].replace(
                'señales VALUE+EU_VALUE', 'señales VALUE (US)')
        self._save_summary(summary)
        self.generate_calibration()
        return summary

    def generate_exit_stats(self) -> dict:
        """Compute stop/target/time-exit statistics for all completed signals with exit data."""
        df = self.recommendations.copy()
        has_exit = df[df['exit_reason'].notna() & df['exit_price'].notna()].copy()
        if has_exit.empty:
            return {'total': 0, 'note': 'No exit data yet — runs after 30d'}

        has_exit['exit_pnl_pct'] = (
            (has_exit['exit_price'].astype(float) - has_exit['signal_price'].astype(float))
            / has_exit['signal_price'].astype(float) * 100
        )

        def bucket(subset, label):
            if subset.empty:
                return {}
            p = subset['exit_pnl_pct']
            wins = (p > 0).sum()
            return {
                'n': int(len(subset)),
                'win_rate': round(float(wins / len(subset) * 100), 1),
                'avg_pnl': round(float(p.mean()), 2),
                'median_pnl': round(float(p.median()), 2),
                'avg_days': round(float(subset['exit_day'].mean()), 1) if 'exit_day' in subset.columns else None,
            }

        by_reason = {}
        for reason in ['STOP', 'TARGET', 'TIME_30D']:
            sub = has_exit[has_exit['exit_reason'] == reason]
            by_reason[reason] = bucket(sub, reason)

        by_strategy = {}
        for strat in has_exit['strategy'].unique():
            sub = has_exit[has_exit['strategy'] == strat]
            by_strategy[strat] = bucket(sub, strat)

        # R:R buckets
        rr_buckets = {}
        if 'risk_reward_ratio' in has_exit.columns:
            for lo, hi, label in [(0, 2, '<2x'), (2, 3, '2-3x'), (3, 5, '3-5x'), (5, 99, '>=5x')]:
                sub = has_exit[
                    has_exit['risk_reward_ratio'].apply(lambda x: lo <= (float(x) if x and str(x) != 'nan' else -1) < hi)
                ]
                if not sub.empty:
                    rr_buckets[label] = bucket(sub, label)

        return {
            'total': int(len(has_exit)),
            'by_exit_reason': by_reason,
            'by_strategy': by_strategy,
            'by_rr': rr_buckets,
            'generated_at': pd.Timestamp.now().isoformat(),
        }

    def generate_calibration(self):
        """Compute score/regime/sector calibration — does a higher score actually predict better returns?"""
        # SOLO US. Mezclar VALUE con EU_VALUE aqui es lo que hacia que estos
        # graficos mintieran: el 9-sep-2026 la curva de FCF yield salia
        # "31% -> 100%, monotona" y la de score "74% -> 92,7%", y las dos eran
        # un artefacto de promediar dos poblaciones a un horizonte donde EU
        # domina la muestra. Separando US, la de FCF es plana en torno al 50%
        # y la de score no es monotona. Y no se pierde potencia: US tiene MAS
        # muestra que EU a 90d (767 vs 727). El usuario ademas opera casi solo
        # US -- ver la nota de por que el gate EU paso a Groq.
        df = self.recommendations[self.recommendations['strategy'] == 'VALUE']

        # 9-sep-2026: TODA esta calibración se calculaba a 14 DÍAS —
        # "¿el score predice?", "el factor más predictivo", win rate por
        # sector y por régimen. Con un horizonte que el propio panel de
        # arriba declara ruido ("una tesis value se juega en trimestres"),
        # las conclusiones no valían: medían qué rebota en dos semanas, no
        # qué tesis acierta. Se usa el horizonte más largo con muestra
        # suficiente y se publica CUÁL es, para que la pantalla lo rotule.
        HORIZONTES = ('return_365d', 'return_180d', 'return_90d', 'return_30d', 'return_14d')
        MIN_MUESTRA = 10
        col_ret = next(
            (h for h in HORIZONTES
             if h in df.columns and df[h].notna().sum() >= MIN_MUESTRA),
            None,
        )
        if col_ret is None:
            return
        horizonte = col_ret.replace('return_', '')
        col_win = f'win_{horizonte}'

        completed = df[df[col_ret].notna() & (df[col_ret] > -95) & (df[col_ret] < 500)]
        if len(completed) < 10:
            return

        def bucket_stats(subset):
            if subset.empty:
                return None
            # Algunos horizontes largos no tienen columna win_ propia; se
            # deriva del retorno en vez de saltarse la fila.
            if col_win in subset.columns and subset[col_win].notna().any():
                wins = (subset[col_win] == True).sum()
            else:
                wins = (subset[col_ret] > 0).sum()
            lo, hi = _wilson(int(wins), len(subset))
            return {
                'count': int(len(subset)),
                'win_rate': round(wins / len(subset) * 100, 1),
                # Sin el intervalo, el tramo 65-70 de EU salía "100%" con n=8
                # y el 70+ "0%" con n=8, y los dos parecían conclusiones. Son
                # [67,6-100] y [0-32,4]: la misma muestra no dice nada.
                'ci_low': lo,
                'ci_high': hi,
                'avg_return': round(subset[col_ret].mean(), 2),
                'median_return': round(subset[col_ret].median(), 2),
            }

        # Score buckets
        score_buckets = []
        breaks = [(50, 55), (55, 60), (60, 65), (65, 70), (70, 75), (75, 200)]
        for lo, hi in breaks:
            sub = completed[completed['value_score'].notna() &
                            (completed['value_score'] >= lo) & (completed['value_score'] < hi)]
            stats = bucket_stats(sub)
            if stats:
                stats['range'] = f'{lo}-{hi}' if hi < 200 else f'{lo}+'
                score_buckets.append(stats)

        # Market regime
        regime_rows = []
        for regime in completed['market_regime'].dropna().unique():
            sub = completed[completed['market_regime'] == regime]
            stats = bucket_stats(sub)
            if stats:
                stats['regime'] = regime
                regime_rows.append(stats)
        regime_rows.sort(key=lambda x: -x['count'])

        # Sector calibration (min 5 signals)
        sector_rows = []
        for sector in completed['sector'].dropna().unique():
            sub = completed[completed['sector'] == sector]
            if len(sub) < 5:
                continue
            stats = bucket_stats(sub)
            if stats:
                stats['sector'] = sector
                sector_rows.append(stats)
        sector_rows.sort(key=lambda x: -x['win_rate'])

        # FCF yield buckets (only where available)
        fcf_df = completed[completed['fcf_yield_pct'].notna()].copy()
        fcf_buckets = []
        fcf_breaks = [(-99, 0, 'Negative'), (0, 3, '0-3%'), (3, 6, '3-6%'), (6, 12, '6-12%'), (12, 999, '12%+')]
        for lo, hi, label in fcf_breaks:
            sub = fcf_df[(fcf_df['fcf_yield_pct'] >= lo) & (fcf_df['fcf_yield_pct'] < hi)]
            stats = bucket_stats(sub)
            if stats:
                stats['range'] = label
                fcf_buckets.append(stats)

        calibration = {
            'score_buckets': score_buckets,
            'regime_analysis': regime_rows,
            'sector_calibration': sector_rows,
            'fcf_yield_buckets': fcf_buckets,
            'total_completed': int(len(completed)),
            # Que poblacion es. Sin esto, la pantalla no puede avisar de que
            # estos numeros describen SOLO US ni de que incluyen el periodo
            # anterior al filtrado correcto.
            'poblacion': 'VALUE US, todo el historico (incluye el periodo anterior al filtrado correcto)',
            # DE CUANDO son las senales de esta muestra. No es un adorno: a
            # 180d solo pueden tener dato las senales mas VIEJAS, que aqui son
            # justo las del periodo contaminado. Sin este rango, el tramo
            # "FCF>=6% -> 100% de acierto" parece que la tesis madura, cuando
            # lo que pasa es que la muestra cambia debajo -- a 90d ese mismo
            # corte da 62,6% y con la politica de hoy se invierte.
            'muestra_desde': str(completed['signal_date'].min().date()) if not completed.empty else None,
            'muestra_hasta': str(completed['signal_date'].max().date()) if not completed.empty else None,
            # El horizonte al que está medido TODO lo de arriba. Sin esto la
            # pantalla rotulaba "14d" a ciegas y seguía rotulándolo aunque el
            # dato cambiara debajo.
            'horizon': horizonte,
            'generated_at': datetime.now().isoformat(),
        }

        def convert(obj):
            if isinstance(obj, (np.integer, np.floating)):
                return float(obj)
            if isinstance(obj, np.bool_):
                return bool(obj)
            if isinstance(obj, dict):
                return {k: convert(v) for k, v in obj.items()}
            if isinstance(obj, list):
                return [convert(i) for i in obj]
            return obj

        with open(CALIBRATION_FILE, 'w') as f:
            json.dump(convert(calibration), f, indent=2)
        print(f'  Calibration saved: {CALIBRATION_FILE}')

    def print_report(self, summary: dict):
        """Print formatted performance report"""
        print("\n" + "=" * 80)
        print("PORTFOLIO TRACKER — PERFORMANCE REPORT")
        print("=" * 80)

        print(f"\n  Total signals tracked: {summary['total_signals']}")
        print(f"  Unique tickers: {summary.get('unique_tickers', 'N/A')}")
        print(f"  Period: {summary.get('date_range', 'N/A')}")
        print(f"  Active: {summary.get('active_signals', 0)} | Completed: {summary.get('completed_signals', 0)}")

        for label, key in [('OVERALL', 'overall'), ('VALUE', 'value_strategy'), ('MOMENTUM', 'momentum_strategy')]:
            data = summary.get(key, {})
            if not data:
                continue
            print(f"\n  --- {label} ---")
            for period in ['7d', '14d', '30d', '90d', '180d']:
                stats = data.get(period, {})
                if not stats or stats.get('count', 0) == 0:
                    continue
                wr = stats.get('win_rate')
                avg = stats.get('avg_return')
                n = stats.get('count')
                wr_str = f"{wr}%" if wr is not None else "N/A"
                avg_str = f"{avg:+.2f}%" if avg is not None else "N/A"
                print(f"    {period}: Win Rate {wr_str} | Avg {avg_str} | n={n}")

        # Score correlation
        corr = summary.get('score_correlation')
        if corr is not None:
            direction = "POSITIVE" if corr > 0.1 else ("NEGATIVE" if corr < -0.1 else "WEAK")
            print(f"\n  Score → Return correlation: {corr} ({direction})")
            if corr > 0.1:
                print("    Higher scores DO predict better returns")
            elif corr < -0.1:
                print("    WARNING: Higher scores predict WORSE returns!")

        # Top/Bottom. `return_pct` desde el 9-sep-2026: el ranking ya no es a
        # 14 dias fijos sino al horizonte que diga `performers_horizon`. Este
        # print se quedo leyendo `return_14d` y reventaba el paso entero con
        # un KeyError -- que ademas es [CRITICAL] y no lleva `|| echo`, asi
        # que tumbo el pipeline del 10-sep. Se usa .get() en TODOS los campos:
        # un informe por consola no puede tirar el job que lo genera.
        horizonte = summary.get('performers_horizon') or ''
        def _linea(t):
            sig_date = str(t.get('signal_date', ''))[:10]
            ret = t.get('return_pct')
            ret_str = f"{ret:+.1f}%" if isinstance(ret, (int, float)) else "n/d"
            return (f"    {str(t.get('ticker', '?')):6} {str(t.get('strategy', '')):8} "
                    f"{sig_date} ${t.get('signal_price', 0) or 0:>8.2f} -> {ret_str}")

        top = summary.get('top_performers', [])
        if top:
            print(f"\n  TOP 5 PERFORMERS ({horizonte or 'horizonte n/d'}):")
            for t in top:
                print(_linea(t))

        bottom = summary.get('worst_performers', [])
        if bottom:
            print(f"\n  WORST 5 PERFORMERS ({horizonte or 'horizonte n/d'}):")
            for t in bottom:
                print(_linea(t))

        dd = summary.get('avg_max_drawdown')
        if dd is not None:
            print(f"\n  Average Max Drawdown (30d): {dd:.1f}%")

        print("\n" + "=" * 80)

    def _save_recommendations(self):
        """Save recommendations to CSV"""
        self.recommendations.to_csv(RECOMMENDATIONS_FILE, index=False)

    def _save_summary(self, summary: dict):
        """Save summary to JSON"""
        # Convert Timestamps to strings for JSON
        def convert(obj):
            if isinstance(obj, (pd.Timestamp, datetime)):
                return str(obj)
            if isinstance(obj, (np.integer, np.floating)):
                return float(obj)
            if isinstance(obj, np.bool_):
                return bool(obj)
            if isinstance(obj, dict):
                return {k: convert(v) for k, v in obj.items()}
            if isinstance(obj, list):
                return [convert(i) for i in obj]
            if pd.isna(obj) if isinstance(obj, float) else False:
                return None
            return obj

        with open(SUMMARY_FILE, 'w') as f:
            json.dump(convert(summary), f, indent=2, default=str)
        print(f"  Summary saved: {SUMMARY_FILE}")


def backfill_alpha(tracker: 'PortfolioTracker') -> int:
    """
    Backfill alpha_7d / alpha_14d / alpha_30d for COMPLETED signals that have
    return data but no benchmark comparison.

    Downloads SPY (US/MOMENTUM) and VGK (EU_VALUE) history once for the full
    date range, then computes alpha for every row missing it.
    Returns count of rows updated.
    """
    df = tracker.recommendations
    if df.empty:
        return 0

    # Rows that have a return but no alpha yet — en CUALQUIER horizonte
    # (antes solo miraba alpha_7d, así que las filas con alpha corto pero sin
    # alpha_90d/180d/365d no se rellenaban nunca → alpha largo siempre vacío)
    _missing_any = pd.Series(False, index=df.index)
    for _h in ('7d', '14d', '30d', '90d', '180d', '365d'):
        _rc, _ac = f'return_{_h}', f'alpha_{_h}'
        if _rc in df.columns:
            _has_ret = df[_rc].notna()
            _no_alpha = df[_ac].isna() if _ac in df.columns else True
            _missing_any |= _has_ret & _no_alpha
    needs = df[_missing_any].copy()
    if not FUERA_DE_EEUU:
        needs = needs[~needs['strategy'].isin(ESTRATEGIAS_FUERA_DE_EEUU)]

    if needs.empty:
        print("  No rows need alpha backfill.")
        return 0

    print(f"  Backfilling alpha for {len(needs)} rows…")

    # Date range: earliest signal to today
    earliest = pd.Timestamp(needs['signal_date'].min()) - timedelta(days=1)
    end_str   = (pd.Timestamp.now() + timedelta(days=2)).strftime('%Y-%m-%d')
    start_str = earliest.strftime('%Y-%m-%d')

    bench_hists: dict[str, pd.DataFrame] = {}
    for bench in (['SPY', 'VGK'] if FUERA_DE_EEUU else ['SPY']):
        try:
            h = yf.Ticker(bench).history(start=start_str, end=end_str)
            if not h.empty:
                if h.index.tz is not None:
                    h.index = h.index.tz_localize(None)
                bench_hists[bench] = h
                print(f"  Downloaded {bench}: {len(h)} days")
        except Exception as e:
            print(f"  Warning: could not download {bench}: {e}")

    if not bench_hists:
        print("  No benchmark data available — skipping backfill.")
        return 0

    updated = 0
    for idx, row in needs.iterrows():
        signal_date = pd.Timestamp(row['signal_date'])
        strategy    = str(row.get('strategy', 'VALUE'))
        bench_key   = 'VGK' if strategy == 'EU_VALUE' else 'SPY'
        bh = bench_hists.get(bench_key)
        if bh is None:
            continue

        for period, col_ret, col_bench, col_alpha in [
            (7,  'return_7d',  'benchmark_return_7d',  'alpha_7d'),
            (14, 'return_14d', 'benchmark_return_14d', 'alpha_14d'),
            (30, 'return_30d', 'benchmark_return_30d', 'alpha_30d'),
            (90, 'return_90d', 'benchmark_return_90d', 'alpha_90d'),
            (180, 'return_180d', 'benchmark_return_180d', 'alpha_180d'),
            (365, 'return_365d', 'benchmark_return_365d', 'alpha_365d'),
        ]:
            sig_return = row.get(col_ret)
            if pd.isna(sig_return):
                continue
            # Only backfill if not already set
            existing = row.get(col_alpha)
            if not pd.isna(existing) and existing != '':
                continue

            check_date = signal_date + timedelta(days=period)
            b_sig_mask   = bh.index >= signal_date
            b_check_mask = bh.index >= check_date
            if not b_sig_mask.any() or not b_check_mask.any():
                continue

            b_sig_price   = float(bh.loc[b_sig_mask,   'Close'].iloc[0])
            b_check_price = float(bh.loc[b_check_mask, 'Close'].iloc[0])
            if b_sig_price <= 0:
                continue

            bench_ret = (b_check_price - b_sig_price) / b_sig_price * 100
            alpha     = float(sig_return) - bench_ret

            df.at[idx, col_bench] = round(bench_ret, 2)
            df.at[idx, col_alpha] = round(alpha, 2)
            updated += 1

    tracker._save_recommendations()
    print(f"  ✓ Backfilled {updated} alpha values across {len(needs)} rows.")
    return updated


def main():
    parser = argparse.ArgumentParser(description='Portfolio Tracker')
    parser.add_argument('--record',         action='store_true', help='Record today\'s signals')
    parser.add_argument('--update',         action='store_true', help='Update performance for past signals')
    parser.add_argument('--report',         action='store_true', help='Generate and print performance report')
    parser.add_argument('--all',            action='store_true', help='Record + Update + Report')
    parser.add_argument('--backfill-alpha', action='store_true', help='Backfill alpha vs SPY/VGK for completed signals')
    args = parser.parse_args()

    if not any([args.record, args.update, args.report, args.all, args.backfill_alpha]):
        args.all = True

    tracker = PortfolioTracker()

    print("\n" + "=" * 80)
    print("PORTFOLIO TRACKER")
    print("=" * 80)

    if args.record or args.all:
        print("\n1. RECORDING TODAY'S SIGNALS")
        print("-" * 40)
        tracker.record_signals()
        if tracker.cerrar_prioridades():
            tracker._save_recommendations()

    if args.update or args.all:
        print("\n2. UPDATING PERFORMANCE")
        print("-" * 40)
        tracker.update_performance()
        tracker.update_leaps_contracts()

    if args.backfill_alpha:
        print("\n[BACKFILL] ALPHA VS BENCHMARK")
        print("-" * 40)
        backfill_alpha(tracker)

    if args.report or args.all:
        print("\n3. GENERATING REPORT")
        print("-" * 40)
        summary = tracker.generate_summary()
        # Salida secundaria: si falla, se dice en el log y el paso crítico sigue (el 4-dic-2026 un
        # NaN aquí cortó el cálculo principal entero).
        try:
            historial = tracker.historial_ideas()
            if historial:
                Path('docs/historial_ideas.json').write_text(json.dumps(historial, ensure_ascii=False, indent=1, allow_nan=False))
        except Exception as e:
            print(f"  ⚠️ No se pudo escribir docs/historial_ideas.json: {e}")
        tracker.print_report(summary)

    print("\nDone!")


if __name__ == '__main__':
    main()
