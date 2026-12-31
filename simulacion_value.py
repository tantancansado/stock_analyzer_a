"""La regla de Value US hacia atrás: qué habría comprado cada mes desde 2021 y con cuánto
habría vendido (docs/simulacion_value.json, la segunda parte de la página de Resultados).

Cada mes, con lo que se sabía entonces: el BPA y las ventas ya publicados
(`bandas_per.cierre_conocido`) y los precios hasta el mes anterior. Prioridad igual
que hoy (ventas del último año >= 10 % y PER a más de 1σ bajo su historia, o que
pueda doblar con el beneficio en su tendencia; dentro de la puerta y sin beneficio de
pico), y se vende con `value_bands.motivo_de_venta`: PER por encima de -0,75σ, ventas
bajo el 10 %, fuera de la puerta o pico.

Lo que NO puede reconstruir, y la página lo dice: el universo es el de hoy (empresas
que siguen vivas), no hay analistas ni estudio de noticias (no hay historia), y la
puerta usa nuestro P/E y un DCF como múltiplo de la caja libre (21,8x, el del scorer).
Auditoría del 3-dic-2026: el PER contra su historia y las ventas cuadran con producción
(correlación 0,997 y 99 %).
"""
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from bandas_per import _mes_fiscal, bandas_de_ticker, cierre_conocido, ventas_anuales
from value_bands import (BENEFICIO_DE_PICO, CRECIMIENTO_QUE_JUSTIFICA, PER_BAJO_SU_MEDIA, PER_DE_SALIDA,
                         RECORRIDO_DE_DOBLAR, UPSIDE_MIN)

DOCS = Path('docs')
SALIDA = DOCS / 'simulacion_value.json'
DESDE = '2021-01-01'            # TIKR trae las ventas desde 2019: el primer año con crecimiento conocido
MULTIPLO_FCF = 21.8             # fundamental_scorer: el DCF es un múltiplo de la caja libre
CORTE_PERIODOS = '2024-01-01'


def _metrica(td: dict, k: str) -> dict[int, float]:
    m = ((td.get('financials_history') or {}).get('metrics') or {}).get(k) or {}
    return {int(y): float(v) for y, v in m.items() if v is not None}


def fila_del_mes(td: dict, cierres: pd.Series, mes_fiscal: int, hoy: pd.Timestamp, financiero: bool) -> dict | None:
    """Lo que la regla veía de una empresa el día `hoy` (primero de mes)."""
    ant = hoy - pd.DateOffset(months=1)
    if ant not in cierres.index or pd.isna(cierres.get(ant)):
        return None
    precio = float(cierres[ant])
    b = bandas_de_ticker(td, cierres, mes_fiscal, hoy)
    f = {'mes': hoy, 'ventas': ventas_anuales(td, mes_fiscal, hoy).get('ventas_anual_pct'),
         'tend': b.get('tendencia_pct'), 'z': np.nan, 'pe_up': np.nan, 'dcf_up': np.nan}
    if 'mu' in b:
        f['z'] = (math.log(precio / b['bpa']) - b['mu']) / b['sd']
        f['pe_up'] = (b['mediana'] * b['bpa'] / precio - 1) * 100
    cfo, capex, acciones = _metrica(td, 'cash_from_operations'), _metrica(td, 'capex'), _metrica(td, 'shares_diluted')
    conocidos = [y for y in sorted(set(cfo) & set(capex) & set(acciones)) if cierre_conocido(y, mes_fiscal) <= hoy]
    if conocidos and not financiero and acciones[conocidos[-1]]:
        y = conocidos[-1]
        f['dcf_up'] = (MULTIPLO_FCF * (cfo[y] + capex[y]) / acciones[y] / precio - 1) * 100
    return f


def clasificar(panel: pd.DataFrame, solo_entra_si=None) -> pd.DataFrame:
    """Añade puerta, entra (cumple la entrada) y prio (en Prioridad, con la histéresis de hoy).
    `solo_entra_si(p)`: la condición de más de una candidata del laboratorio."""
    p = panel.sort_values(['ticker', 'mes']).reset_index(drop=True).copy()
    # Sin tope de cordura: el universo es de misma divisa (ver `main`), y ahí un modelo
    # muy alto es lo barata que está, no un dato roto (17-dic-2026).
    pe, dcf = p['pe_up'], p['dcf_up']
    contradicen = pe.notna() & dcf.notna() & (np.sign(pe) != np.sign(dcf))
    p['recorrido'] = pd.concat([pe, dcf], axis=1).median(axis=1).where(~contradicen)
    p['pico'] = p['tend'] > BENEFICIO_DE_PICO
    p['puerta'] = (p['ventas'] >= 0) & (p['recorrido'] >= UPSIDE_MIN) & ~p['pico']
    dobla = p['puerta'] & (p['recorrido'] >= RECORRIDO_DE_DOBLAR) & p['tend'].notna()
    p['entra'] = p['puerta'] & (((p['ventas'] >= CRECIMIENTO_QUE_JUSTIFICA) & (p['z'] < PER_BAJO_SU_MEDIA)) | dobla)
    if solo_entra_si is not None:
        p['entra'] &= solo_entra_si(p)
    se_queda = p['puerta'] & (p['z'] < PER_DE_SALIDA) & (p['ventas'] >= CRECIMIENTO_QUE_JUSTIFICA)
    prio = []
    for _, g in p.groupby('ticker', sort=False):
        dentro = False
        for i in g.index:
            dentro = bool(p.at[i, 'entra'] or (dentro and se_queda[i]))
            prio.append(dentro)
    p['prio'] = prio
    return p


def motivo(r) -> str:
    if r is None:
        return 'sin datos ese mes'
    if r['pico']:
        return 'el beneficio pasó a ser de pico'
    if not r['puerta']:
        return 'salió de la puerta (dejó de estar barata o de crecer)'
    if r['z'] >= PER_DE_SALIDA:
        return 'su PER ya no estaba barato contra su historia'
    if r['ventas'] < CRECIMIENTO_QUE_JUSTIFICA:
        return 'las ventas bajaron del 10 %'
    return 'otro'


def operaciones(p: pd.DataFrame, ajustado: dict[str, pd.Series], sp500: pd.Series) -> list[dict]:
    """Cada paso por Prioridad: compra al cierre del mes anterior a entrar, vende al cierre
    del último mes dentro (la decisión es a primero de mes, con el cierre de antes)."""
    ops = []
    for t, g in p.groupby('ticker', sort=False):
        g = g.reset_index(drop=True)
        precios = ajustado.get(t)
        if precios is None:
            continue
        ini = None
        for i, r in g.iterrows():
            if r['prio'] and ini is None:
                ini = r['mes']
            sigue = i + 1 < len(g) and g.at[i + 1, 'prio']
            if ini is None or not r['prio'] or sigue:
                continue
            abierta = i + 1 >= len(g)
            # La abierta vale lo del último cierre, que es el precio con que se decidió este mes.
            compra = ini - pd.DateOffset(months=1)
            venta = r['mes'] - pd.DateOffset(months=1) if abierta else r['mes']
            if compra not in precios.index or venta not in precios.index or compra not in sp500.index or venta not in sp500.index:
                ini = None
                continue
            res = (precios[venta] / precios[compra] - 1) * 100
            spy = (sp500[venta] / sp500[compra] - 1) * 100
            ops.append({'ticker': t, 'entra': ini.strftime('%Y-%m'), 'sale': None if abierta else venta.strftime('%Y-%m'),
                        'meses': (venta.year - ini.year) * 12 + venta.month - ini.month + 1,
                        'resultado_pct': round(float(res), 2), 'sp500_pct': round(float(spy), 2),
                        'motivo': None if abierta else motivo(g.loc[i + 1]), 'abierta': abierta})
            ini = None
    return sorted(ops, key=lambda o: (o['entra'], o['ticker']))


MAX_POR_TEMA = 2               # position_sizer: dos ideas como mucho del mismo sector de actividad
TIPO_IMPUESTO = 0.21           # aproximado: tramo del ahorro de 6.000 a 50.000 € en España


def _vol_anual(precios: pd.Series, hasta: pd.Timestamp) -> float | None:
    """Volatilidad anual (%) de los 12 meses anteriores, con cierres mensuales."""
    r = precios[precios.index <= hasta].pct_change().dropna().iloc[-12:]
    return float(r.std(ddof=1) * math.sqrt(12) * 100) if len(r) >= 6 else None


def cartera(p: pd.DataFrame, ajustado: dict[str, pd.Series], sp500: pd.Series, temas: dict[str, str],
            oro: pd.Series | None = None) -> list[dict]:
    """La cartera entera siguiendo la app: cada mes, el peso de la app para cada idea en
    Prioridad (position_sizer.peso_completo con su volatilidad, dos como mucho por tema,
    las más baratas contra su historia), entre todas la mitad como mucho (TOPE_IDEAS_PCT), y el
    resto en la base. Rebalanceo mensual.

    Devuelve [{mes, app, sp500, universo, app_neto, invertido, ideas}], índices desde 100:
    «¿me compensa usar la app frente a comprar el S&P?», que es la pregunta de verdad.
    `universo` es comprar todas las empresas por igual: arrastra el mismo sesgo de
    supervivencia, así que la distancia entre la app y él es lo que añade la regla.
    `app_neto` descuenta, de forma aproximada, el impuesto del 21 % sobre lo ganado al
    vender cada idea (con pérdidas compensadas); el S&P comprado no tributa hasta venderse."""
    from position_sizer import TOPE_IDEAS_PCT, peso_completo
    serie, app, spy, universo, neto = [], 100.0, 100.0, 100.0, 100.0
    posiciones: dict[str, list[float]] = {}          # ticker → [coste, valor], en la cartera bruta
    realizado, arrastre = 0.0, 0.0
    en_prioridad = p[p['prio']]
    for mes in sorted(p['mes'].unique()):
        mes = pd.Timestamp(mes)
        g = en_prioridad[en_prioridad['mes'] == mes]     # sin ideas, el mes entero va al S&P
        compra, fin = mes - pd.DateOffset(months=1), mes
        if compra not in sp500.index or fin not in sp500.index:
            continue
        pesos: dict[str, float] = {}
        por_tema: dict[str, int] = {}
        for _, r in g.sort_values('z').iterrows():
            t = r['ticker']
            precios = ajustado.get(t)
            if precios is None or compra not in precios.index or fin not in precios.index:
                continue
            tema = temas.get(t) or t
            if por_tema.get(tema, 0) >= MAX_POR_TEMA:
                continue
            w = peso_completo(_vol_anual(precios, compra))
            if w:
                pesos[t] = w
                por_tema[tema] = por_tema.get(tema, 0) + 1
        total = sum(pesos.values())
        escala = TOPE_IDEAS_PCT / total if total > TOPE_IDEAS_PCT else 1.0
        # Lo que deja de estar se vendió al cierre de antes: esa ganancia tributa este año.
        for t in [t for t in posiciones if t not in pesos]:
            coste, valor = posiciones.pop(t)
            realizado += valor - coste
        for t, w in pesos.items():
            posiciones.setdefault(t, [w * escala / 100 * app] * 2)
        r_spy = sp500[fin] / sp500[compra] - 1
        # La base (lo que no está en ideas): 80 % S&P y 20 % oro desde el 3-dic-2026
        # (position_sizer.BASE). Sin precio del oro ese mes, toda al S&P.
        r_oro = (oro[fin] / oro[compra] - 1) if oro is not None and compra in oro.index and fin in oro.index else None
        from position_sizer import BASE_ORO_PCT
        r_base = r_spy if r_oro is None else (1 - BASE_ORO_PCT / 100) * r_spy + BASE_ORO_PCT / 100 * r_oro
        r_ideas = {t: ajustado[t][fin] / ajustado[t][compra] - 1 for t in pesos}
        r_app = sum(w * escala / 100 * r_ideas[t] for t, w in pesos.items())
        r_app += (1 - total * escala / 100) * r_base
        for t in pesos:
            posiciones[t][1] *= 1 + r_ideas[t]
        todas = [ajustado[t][fin] / ajustado[t][compra] - 1 for t in ajustado
                 if compra in ajustado[t].index and fin in ajustado[t].index]
        universo *= 1 + (float(np.mean(todas)) if todas else r_spy)
        app, spy, neto = app * (1 + r_app), spy * (1 + r_spy), neto * (1 + r_app)
        if fin.month == 12:
            base = realizado - arrastre
            if base > 0:
                neto -= TIPO_IMPUESTO * base * neto / app
                arrastre = 0.0
            else:
                arrastre = -base
            realizado = 0.0
        serie.append({'mes': fin.strftime('%Y-%m'), 'app': round(app, 2), 'sp500': round(spy, 2),
                      'universo': round(universo, 2), 'app_neto': round(neto, 2),
                      'invertido': round(total * escala, 1), 'ideas': len(pesos)})
    return serie


def resumen_cartera(serie: list[dict]) -> dict | None:
    """Lo ganado por la cartera de la app y por el S&P, entero y por periodos."""
    if len(serie) < 2:
        return None
    df = pd.DataFrame(serie)
    columnas = [c for c in ('app', 'sp500', 'universo', 'app_neto') if c in df.columns]
    for c in columnas:
        df[f'r_{c}'] = df[c].pct_change().fillna(df[c].iloc[0] / 100 - 1)

    def tramo(sel: pd.DataFrame) -> dict | None:
        if sel.empty:
            return None
        anios = len(sel) / 12
        out = {}
        for c in columnas:
            idx = (1 + sel[f'r_{c}']).cumprod()
            out[c] = {'total_pct': round(float(idx.iloc[-1] - 1) * 100, 1),
                      'anual_pct': round(float(idx.iloc[-1] ** (1 / anios) - 1) * 100, 1),
                      'peor_caida_pct': round(float((idx / idx.cummax() - 1).min()) * 100, 1)}
        return {**out, 'meses': len(sel)}
    corte = CORTE_PERIODOS[:7]
    ult = df.iloc[-12:]
    return {'todo': tramo(df), '2021-23': tramo(df[df['mes'] < corte]), '2024-26': tramo(df[df['mes'] >= corte]),
            'ultimos_12_meses': tramo(ult) if len(df) >= 12 else None,
            'invertido_medio_pct': round(float(df['invertido'].mean()), 1),
            'meses_sin_ideas': int((df['ideas'] == 0).sum())}


# ── El laboratorio (31-dic-2026) ─────────────────────────────────────────────
# El usuario: «investigar e intentar mejorar la app aprendiendo de todo lo que puedas y
# seguir automejorándola todo el tiempo». Hacia atrás, probando lo bastante, algo gana por
# azar: ese día 25 variantes, y la mejor (+5 puntos al año en 2024-26) no ganó nada en 736
# empresas que no son de la app. Así que una candidata compite con la regla de hoy en los
# meses que aún no han pasado, con la meta puesta antes. Si llega, el revisor abre una
# incidencia (`revisor_nocturno.candidatas_que_ganan`); la regla no se cambia sola.
LAB_DESDE = '2027-01'
LAB_MESES, LAB_VENTAJA_PTS, LAB_DISTINTAS = 12, 3.0, 5
CANDIDATAS = {
    'no_comprar_cayendo': ('No comprar mientras la acción siga cayendo en los últimos tres meses',
                           lambda p: p['r3'] > 0),
}


def subida_3m(precios: pd.Series, mes: pd.Timestamp) -> float:
    """Lo que había subido (%) en los tres meses hasta el cierre con que se decide."""
    a, b = (precios.get(mes - pd.DateOffset(months=n)) for n in (4, 1))
    return (b / a - 1) * 100 if a and b else np.nan


def laboratorio(panel: pd.DataFrame, regla: pd.DataFrame, serie: list[dict], ajustado, sp500, temas, oro) -> list[dict]:
    """Cada candidata frente a la regla de hoy, tras impuestos, desde LAB_DESDE."""
    def vivo(s: list[dict]) -> float | None:
        v = {f['mes']: f['app_neto'] for f in s}
        previos = [m for m in v if m < LAB_DESDE]
        return (v[max(v)] / v[max(previos)] - 1) * 100 if previos and max(v) >= LAB_DESDE else None

    def compras(p: pd.DataFrame) -> set:
        antes = p.groupby('ticker')['prio'].shift(fill_value=False)
        n = p[p['prio'] & ~antes & (p['mes'] >= LAB_DESDE)]
        return set(zip(n['ticker'], n['mes']))

    meses = len([f for f in serie if f['mes'] >= LAB_DESDE])
    salida = []
    for clave, (texto, condicion) in CANDIDATAS.items():
        p = clasificar(panel, condicion)
        suya, hoy = vivo(cartera(p, ajustado, sp500, temas, oro)), vivo(serie)
        distintas = len(compras(p) ^ compras(regla))
        ventaja = None if suya is None or hoy is None else round(suya - hoy, 1)
        salida.append({'clave': clave, 'texto': texto, 'desde': LAB_DESDE, 'meses': meses, 'ventaja_pts': ventaja,
                       'compras_distintas': distintas,
                       'gana': bool(meses >= LAB_MESES and ventaja is not None and ventaja >= LAB_VENTAJA_PTS
                                    and distintas >= LAB_DISTINTAS)})
    return salida


def cambio_de_ventaja(antes: dict | None, ahora: dict | None) -> str | None:
    """El aviso del día en que la cartera de la app pasa a ir por detrás del S&P en los
    últimos 12 meses, o vuelve a ir por delante. Solo el día del cambio: mientras dure
    no se repite (podría durar meses y el canal acabaría ignorándose)."""
    def diferencia(r):
        u = (r or {}).get('ultimos_12_meses')
        return None if not u else u['app']['total_pct'] - u['sp500']['total_pct']
    a, h = diferencia(antes), diferencia(ahora)
    if a is None or h is None or (a >= 0) == (h >= 0):
        return None
    u = ahora['ultimos_12_meses']
    cifras = (f"siguiendo la app, {u['app']['total_pct']:+.1f} %; solo el S&P, {u['sp500']['total_pct']:+.1f} %"
              .replace('.', ','))
    if h < 0:
        return (f"⚠️ <b>Value US va por detrás del S&P en los últimos 12 meses</b>: {cifras}. "
                "Es una simulación de la cartera entera con la regla de hoy. No es una orden: la regla se "
                "mide a años, y esto es para que lo sepas.")
    return f"✅ <b>Value US vuelve a ir por delante del S&P en los últimos 12 meses</b>: {cifras}."


def resumen(ops: list[dict]) -> dict:
    def tramo(sel):
        x = [o['resultado_pct'] - o['sp500_pct'] for o in sel]
        if not x:
            return None
        return {'operaciones': len(x), 'le_ganan_al_sp500': sum(v > 0 for v in x),
                'ganadoras': sum(o['resultado_pct'] > 0 for o in sel),
                'frente_al_sp500_mediana': round(float(np.median(x)), 1),
                'frente_al_sp500_media': round(float(np.mean(x)), 1),
                'resultado_mediana': round(float(np.median([o['resultado_pct'] for o in sel])), 1),
                'meses_mediana': float(np.median([o['meses'] for o in sel]))}
    cerradas = [o for o in ops if not o['abierta']]
    # Las abiertas no caben en «con cuánto se cerró», pero dejarlas fuera escondería
    # pérdidas (ADBE -37 % desde agosto de 2025): van aparte, con su resultado de hoy.
    abiertas = [o for o in ops if o['abierta'] and o['meses'] > 0]
    corte = CORTE_PERIODOS[:7]
    return {'todas': tramo(cerradas), '2021-23': tramo([o for o in cerradas if o['entra'] < corte]),
            '2024-26': tramo([o for o in cerradas if o['entra'] >= corte]), 'abiertas': tramo(abiertas)}


def main() -> None:
    import yfinance as yf
    datos = json.loads((DOCS / 'tikr_earnings_data.json').read_text()).get('data') or {}
    fund = pd.read_csv(DOCS / 'fundamental_scores.csv', low_memory=False).drop_duplicates('ticker').set_index('ticker')
    uni = [t for t in fund.index if '.' not in str(t) and t in datos
           and fund.at[t, 'price_currency'] == fund.at[t, 'financial_currency']]
    crudo = yf.download(uni + ['SPY', 'GLD'], start='2009-01-01', interval='1mo', auto_adjust=False, group_by='ticker',
                        threads=True, progress=False)
    if crudo is None or crudo.empty:
        print('  ⚠️ Sin precios: no se reescribe la simulación')
        return
    crudo.index = pd.to_datetime(crudo.index).tz_localize(None)
    hoy = pd.Timestamp.now().normalize().replace(day=1)
    meses = pd.date_range(DESDE, hoy, freq='MS')
    filas, ajustado = [], {}
    for t in uni:
        try:
            cierres, aj = crudo[t]['Close'], crudo[t]['Adj Close']
        except KeyError:
            continue
        if cierres.dropna().empty:
            continue
        # El mes en curso aún no ha cerrado: su barra no es un cierre mensual.
        cierres, aj = cierres[cierres.index < hoy], aj[aj.index < hoy]
        ajustado[t] = aj.dropna()
        financiero = str(fund.at[t, 'sector']) == 'Financial Services'
        mes_fiscal = _mes_fiscal(fund.at[t, 'mes_cierre_fiscal'])
        for m in meses:
            f = fila_del_mes(datos[t], cierres, mes_fiscal, m, financiero)
            if f:
                filas.append({'ticker': t, **f, 'r3': subida_3m(ajustado[t], m)})
    if not filas:
        print('  ⚠️ Simulación vacía: no se reescribe')
        return
    spy = crudo['SPY']['Adj Close'].dropna()
    spy = spy[spy.index < hoy]
    try:
        antes = json.loads(SALIDA.read_text()).get('resumen_cartera')
    except (OSError, ValueError):
        antes = None
    panel = pd.DataFrame(filas)
    clasif = clasificar(panel)
    ops = operaciones(clasif, ajustado, spy)
    temas = {t: str(fund.at[t, 'industry']) for t in ajustado if 'industry' in fund.columns and pd.notna(fund.at[t, 'industry'])}
    oro = crudo['GLD']['Adj Close'].dropna()
    oro = oro[oro.index < hoy]
    serie = cartera(clasif, ajustado, spy, temas, oro)
    SALIDA.write_text(json.dumps({'generado': pd.Timestamp.now().strftime('%Y-%m-%d'), 'desde': DESDE[:7],
                                  'empresas': len(ajustado), 'operaciones': ops, 'resumen': resumen(ops),
                                  'cartera': serie, 'resumen_cartera': resumen_cartera(serie),
                                  'laboratorio': laboratorio(panel, clasif, serie, ajustado, spy, temas, oro)},
                                 ensure_ascii=False, indent=1, allow_nan=False))
    aviso = cambio_de_ventaja(antes, resumen_cartera(serie))
    if aviso:
        from data_freshness_watchdog import send_telegram
        print(f'  {aviso}')
        send_telegram(aviso)
    r = resumen(ops)['todas'] or {}
    print(f"  {len(ops)} operaciones · {r.get('le_ganan_al_sp500')} de {r.get('operaciones')} cerradas le ganan al S&P "
          f"· mediana {r.get('frente_al_sp500_mediana')} puntos")


if __name__ == '__main__':
    main()
