"""Las cuentas anuales de la SEC en la forma que leen bandas_per y simulacion_value (la de
TIKR), para poder pasar por la regla de Value US una empresa que no está en el universo
(«¿Y esta?», 4-dic-2026) y para medir la regla sobre universos distintos del de hoy.

Diferencias con TIKR, dichas donde se use:
- El beneficio es el contable (NetIncomeLoss), no el normalizado: un deterioro o una
  plusvalía de un año mueven el PER de ese año.
- El BPA es el diluido que publica la empresa, que cuenta todas las clases de acciones (con
  las de la portada, V, MA o META salían con la mitad). La SEC no lo reajusta con un split
  posterior a cuando se publicó: se pasa a la base de hoy con los splits de después de esa
  fecha, la misma base que el precio ajustado de yfinance.
- La etiqueta del año es la de TIKR: el año en que acaba el ejercicio, salvo los que acaban
  en enero, que son del anterior (bandas_per.cierre_conocido). Con quince días de margen:
  los ejercicios de 52 o 53 semanas de LULU acaban unos años a final de enero y otros a
  primeros de febrero, y la etiqueta bailaba.
"""
from __future__ import annotations

import json
import time
import urllib.request
from functools import lru_cache
from pathlib import Path

import pandas as pd

VENTAS = ('Revenues', 'RevenueFromContractWithCustomerExcludingAssessedTax', 'SalesRevenueNet',
          'RevenueFromContractWithCustomerIncludingAssessedTax')
# Ventas: la mayor de sus etiquetas (una parcial no es el total). El resto: la primera que
# tenga el periodo, por orden. PAYX no usa NetIncomeLoss entre 2016 y 2021.
CONCEPTOS = {
    'ventas': VENTAS,
    'beneficio': ('NetIncomeLoss', 'NetIncomeLossAvailableToCommonStockholdersBasic', 'ProfitLoss'),
    'flujo': ('NetCashProvidedByUsedInOperatingActivities',),
    'capex': ('PaymentsToAcquirePropertyPlantAndEquipment',),
    'operativo': ('OperatingIncomeLoss',),
}
BPA, ACCIONES = 'EarningsPerShareDiluted', 'WeightedAverageNumberOfDilutedSharesOutstanding'
UNIDADES = {BPA: 'USD/shares', ACCIONES: 'shares'}
DIAS_ANUAL = (340, 390)
MARGEN_ETIQUETA = pd.Timedelta(days=15)
# Solo los informes anuales. El de retribuciones (DEF 14A) también etiqueta el beneficio de
# cinco años, a veces mal y publicado después: PAYX salía con un beneficio de 0 en 2024.
FORMAS_ANUALES = {'10-K', '10-K/A', '10-KT', '10-KT/A'}


def etiqueta(fin: pd.Timestamp) -> int:
    d = fin - MARGEN_ETIQUETA
    return d.year if d.month >= 2 else d.year - 1


def mes_fiscal(fin: pd.Timestamp) -> int:
    return (fin - MARGEN_ETIQUETA).month


def publicado(h: dict, fin: pd.Timestamp) -> pd.Timestamp:
    """Cuándo se publicó un dato: `filed` en companyfacts. En frames solo está el año, en
    el número de registro (0000320193-21-000105): se toma el aniversario del cierre más
    dos meses y medio dentro de ese año, que es cuando sale el 10-K."""
    if h.get('filed'):
        return pd.Timestamp(h['filed'])
    try:
        yy = int(str(h.get('accn', '')).split('-')[1])
        anio = 2000 + yy if yy < 90 else 1900 + yy
    except (IndexError, ValueError):
        return fin + pd.Timedelta(days=75)
    est = pd.Timestamp(anio, fin.month, min(fin.day, 28)) + pd.Timedelta(days=75)
    est = min(max(est, pd.Timestamp(anio, 1, 1)), pd.Timestamp(anio, 12, 31))
    return max(est, fin + pd.Timedelta(days=30))


def anuales(hechos: list[dict]) -> dict[pd.Timestamp, tuple[float, pd.Timestamp]]:
    """{fin del ejercicio: (valor, publicado)} de los hechos de un año. Con varios para el
    mismo cierre, el mayor (en ventas, una etiqueta parcial no es el total)."""
    out: dict[pd.Timestamp, tuple[float, pd.Timestamp]] = {}
    for h in hechos:
        try:
            ini, fin = pd.Timestamp(h['start']), pd.Timestamp(h['end'])
            v = float(h['val'])
        except (KeyError, TypeError, ValueError):
            continue
        # Un cero en una cuenta anual de una empresa cotizada no es un dato: es un hueco.
        if v != 0 and DIAS_ANUAL[0] <= (fin - ini).days <= DIAS_ANUAL[1]:
            if fin not in out or v > out[fin][0]:
                out[fin] = (v, publicado(h, fin))
    return out


def factor_split(splits: pd.Series, desde: pd.Timestamp) -> float:
    """Cuántas acciones de hoy es una acción del día `desde` (splits posteriores)."""
    if splits is None or splits.empty:
        return 1.0
    f = 1.0
    for d, r in splits.items():
        d = pd.Timestamp(d)
        if (d.tz_localize(None) if d.tzinfo else d) > desde and r and r > 0:
            f *= float(r)
    return f


def td_desde_hechos(hechos: dict[str, list[dict]], splits: pd.Series) -> tuple[dict, int] | None:
    """(td con la forma de TIKR, mes del cierre fiscal), o None sin beneficio anual.

    `hechos`: etiqueta us-gaap → [{start, end, val, filed o accn}]. `splits`: la serie de
    yfinance (fecha → proporción)."""
    por_concepto: dict[str, dict[pd.Timestamp, float]] = {}
    for c, etiquetas in CONCEPTOS.items():
        junto: dict[pd.Timestamp, float] = {}
        for e in etiquetas:
            for fin, (v, _) in anuales(hechos.get(e) or []).items():
                if c == 'ventas':
                    junto[fin] = max(junto.get(fin, v), v)
                else:
                    junto.setdefault(fin, v)
        por_concepto[c] = junto
    beneficio = por_concepto['beneficio']
    if not beneficio:
        return None
    bpa, acc = anuales(hechos.get(BPA) or []), anuales(hechos.get(ACCIONES) or [])
    historico, acciones = {}, {}
    for fin, ni in sorted(beneficio.items()):
        y = str(etiqueta(fin))
        if fin in bpa:
            e = bpa[fin][0] / factor_split(splits, bpa[fin][1])
            historico[y] = {'eps_norm': e, 'net_income_norm': ni}
            acciones[y] = ni / e
        elif fin in acc:
            n = acc[fin][0] * factor_split(splits, acc[fin][1])
            historico[y] = {'eps_norm': ni / n, 'net_income_norm': ni}
            acciones[y] = n

    def por_anio(serie: dict[pd.Timestamp, float], signo: float = 1.0) -> dict[str, float]:
        return {str(etiqueta(f)): signo * v for f, v in sorted(serie.items())}

    td = {
        'analyst_estimates': {'historico_norm': historico},
        'financials_history': {'metrics': {
            'total_revenue': por_anio(por_concepto['ventas']),
            'net_income': por_anio(beneficio),
            'operating_income': por_anio(por_concepto['operativo']),
            'cash_from_operations': por_anio(por_concepto['flujo']),
            'capex': por_anio(por_concepto['capex'], -1.0),       # en TIKR el capex va en negativo
            'shares_diluted': acciones,
        }},
    }
    return td, mes_fiscal(max(beneficio))


def hechos_de_companyfacts(cf: dict) -> dict[str, list[dict]]:
    """Hechos us-gaap del JSON de companyfacts de una empresa. Para cada periodo, el último
    informe anual que lo trae (las cifras reexpresadas sustituyen a las de entonces)."""
    gaap = (cf.get('facts') or {}).get('us-gaap') or {}
    hechos: dict[str, list[dict]] = {}
    etiquetas = [e for es in CONCEPTOS.values() for e in es] + [BPA, ACCIONES]
    for e in etiquetas:
        unidades = (gaap.get(e) or {}).get('units') or {}
        ultimo: dict[tuple, dict] = {}
        for h in unidades.get(UNIDADES.get(e, 'USD')) or []:
            if 'start' not in h or h.get('form') not in FORMAS_ANUALES:
                continue
            k = (h['start'], h['end'])
            if k not in ultimo or str(h.get('filed', '')) >= str(ultimo[k].get('filed', '')):
                ultimo[k] = h
        if ultimo:
            hechos[e] = list(ultimo.values())
    return hechos


# ── Las ventas de los bancos en TIKR (31-dic-2026) ───────────────────────────
# En bancos y prestamistas, lo que TIKR llama ventas totales son solo las comisiones, sin
# los intereses: COF 10.556 M$ de 53.434. El crecimiento salía de esa parte: FCNCA +4,5 %
# con las ventas cayendo un 2,2 %, y FHN +17,4 % en vez de +7,2 %. Se reconocen porque no
# llegan al 60 % de lo que los analistas esperan para los próximos doce meses.
VENTAS_PARCIALES = 0.6
UA = {'User-Agent': 'stock-research-script/1.0'}


def _companyfacts(cik: int) -> dict | None:
    for _ in range(3):
        try:
            url = f'https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json'
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=45) as r:
                return json.load(r)
        except Exception:
            time.sleep(2)
    return None


def _son_parciales(ventas: dict[str, float], esperadas: float) -> bool:
    return bool(ventas) and esperadas > 0 and ventas[max(ventas)] < VENTAS_PARCIALES * esperadas


def corregir_ventas_financieras(datos: dict, sectores: dict, ciks: dict, bajar=_companyfacts) -> tuple[list, list]:
    """Pone las ventas totales de la SEC donde las de TIKR son una parte. Si no se
    consiguen, las quita: sin dato antes que uno que engaña. Devuelve (corregidas, quitadas)."""
    corregidas, quitadas = [], []
    for t, td in datos.items():
        fh = (td or {}).get('financials_history') or {}
        m = fh.get('metrics') or {}
        ventas = {y: v for y, v in (m.get('total_revenue') or {}).items() if v}
        esperadas = float(((td or {}).get('ntm') or {}).get('ntm_revenue') or 0)
        if sectores.get(t) != 'Financial Services' or not _son_parciales(ventas, esperadas):
            continue
        cf = bajar(int(ciks[t]['cik'])) if t in ciks else None
        sec = {str(etiqueta(fin)): round(v / 1e6, 1)
               for fin, (v, _) in sorted(anuales(hechos_de_companyfacts(cf or {}).get('Revenues') or []).items())}
        sec = {y: v for y, v in sec.items() if y in (m.get('total_revenue') or {})}
        if max(ventas) not in sec or _son_parciales(sec, esperadas):
            m.pop('total_revenue')
            fh['revenue_cagr'] = {}
            quitadas.append(t)
            continue
        m['total_revenue'] = sec
        ultimo = max(sec)
        fh['revenue_cagr'] = {f'{n}y': round(((sec[ultimo] / sec[str(int(ultimo) - n)]) ** (1 / n) - 1) * 100, 2)
                              for n in (3, 5, 7) if str(int(ultimo) - n) in sec}
        corregidas.append(t)
    return corregidas, quitadas


# ── Lo último publicado, cuando Yahoo no lo tiene (31-dic-2026) ──────────────
# Yahoo deja a veces el último trimestre vacío semanas después de publicarse, y la app
# seguía con lo anterior sin decirlo. Ese día: STZ «ventas cayendo -3,3 %» con el trimestre
# de agosto en +6,1; AMZN con la caja libre del ejercicio 2025 (+7.700 M$) cuando la de doce
# meses era de -46.900; y 26 de 144 con la caja libre de hace un trimestre o más. Pasados
# estos días puede haber uno nuevo, y se mira. Solo se usa la SEC si en el periodo que los
# dos tienen dicen lo mismo: JKHY capitaliza software que la SEC pone en otra partida.
DIAS_SIN_TRIMESTRE = 110
FORMAS_DE_PERIODO = FORMAS_ANUALES | {'10-Q', '10-Q/A', '10-QT', '10-QT/A'}
FLUJO = 'NetCashProvidedByUsedInOperatingActivities'
CAPEX = ('PaymentsToAcquirePropertyPlantAndEquipment', 'PaymentsToAcquireProductiveAssets',
         'PaymentsToAcquireOtherPropertyPlantAndEquipment', 'PaymentsForCapitalImprovements')
MISMA_CLASE = {'GOOG': 'GOOGL'}
CIKS = Path(__file__).parent / 'data' / 'cik_por_ticker.json'
UN_TRIMESTRE = (75, 125)        # KR y PEP tienen uno de 16 semanas
TODAS_LAS_VENTAS = VENTAS + ('RevenuesNetOfInterestExpense',)       # la de AXP


@lru_cache(maxsize=2)
def _cuentas(ticker: str) -> dict | None:
    ficha = json.loads(CIKS.read_text()).get(MISMA_CLASE.get(ticker, ticker))
    return _companyfacts(int(ficha['cik'])) if ficha else None


def _periodos(cf: dict, etiqueta_: str) -> dict[tuple, float]:
    """{(inicio, fin): valor} de los informes trimestrales y anuales; lo último publicado."""
    unidades = (((cf.get('facts') or {}).get('us-gaap') or {}).get(etiqueta_) or {}).get('units') or {}
    ultimo: dict[tuple, dict] = {}
    for h in unidades.get('USD') or []:
        if 'start' in h and h.get('form') in FORMAS_DE_PERIODO:
            k = (h['start'], h['end'])
            if k not in ultimo or str(h.get('filed', '')) >= str(ultimo[k].get('filed', '')):
                ultimo[k] = h
    return {(pd.Timestamp(i), pd.Timestamp(f)): float(h['val']) for (i, f), h in ultimo.items()}


def _hace_un_anio(serie: dict[pd.Timestamp, float], fin: pd.Timestamp) -> float | None:
    cerca = [f for f in serie if abs((fin - f).days - 365) <= 12]
    return serie[cerca[0]] if cerca else None


def _trimestres(periodos: dict[tuple, float]) -> dict[pd.Timestamp, float]:
    """{fin: valor del trimestre}. El cuarto no se publica suelto: el año menos nueve meses."""
    out = {f: v for (i, f), v in periodos.items() if UN_TRIMESTRE[0] <= (f - i).days <= UN_TRIMESTRE[1]}
    for (i, f), v in periodos.items():
        if DIAS_ANUAL[0] <= (f - i).days <= DIAS_ANUAL[1] and f not in out:
            for (i2, f2), v2 in periodos.items():
                if i2 == i and UN_TRIMESTRE[0] <= (f - f2).days <= UN_TRIMESTRE[1]:
                    out[f] = v - v2
    return out


def _doce_meses(periodos: dict[tuple, float]) -> dict[pd.Timestamp, float]:
    """{fin: doce meses}: el ejercicio, más lo que va del siguiente, menos lo mismo del anterior."""
    anios = {(i, f): v for (i, f), v in periodos.items() if DIAS_ANUAL[0] <= (f - i).days <= DIAS_ANUAL[1]}
    out = {f: v for (_, f), v in anios.items()}
    for (i, f), v in anios.items():
        for (i2, f2), v2 in periodos.items():
            if 0 <= (i2 - f).days <= 7 and (f2 - i2).days < DIAS_ANUAL[0] and f2 not in out:
                antes = [v3 for (i3, f3), v3 in periodos.items()
                         if abs((i3 - i).days) <= 7 and abs((f2 - f3).days - 365) <= 12]
                if antes:
                    out[f2] = v + v2 - antes[0]
    return out


def _el_de(serie: dict[pd.Timestamp, float], dia) -> float | None:
    """El valor del periodo que acaba ese día: Yahoo lo lleva a fin de mes y la SEC no."""
    cerca = [f for f in serie if dia is not None and abs((f - pd.Timestamp(dia)).days) <= 20]
    return serie[min(cerca, key=lambda f: abs((f - pd.Timestamp(dia)).days))] if cerca else None


def crecimiento_por_trimestre(cf: dict) -> dict[pd.Timestamp, float]:
    """{fin: % de ventas frente al trimestre de hace un año}, con la etiqueta que tenga el
    último trimestre; con varias, la mayor (una parcial no es el total)."""
    series = [s for s in (_trimestres(_periodos(cf, e)) for e in TODAS_LAS_VENTAS) if s]
    if not series:
        return {}
    ultimo = max(max(s) for s in series)
    s = max((s for s in series if ultimo in s), key=lambda s: s[ultimo])
    pares = {f: (v, _hace_un_anio(s, f)) for f, v in s.items()}
    return {f: round((v / a - 1) * 100, 1) for f, (v, a) in pares.items() if a and a > 0}


def _toca_mirar(dia, hoy) -> bool:
    return dia is None or (pd.Timestamp(hoy) - pd.Timestamp(dia)).days > DIAS_SIN_TRIMESTRE


def ventas_al_dia(ticker: str, crecimiento: float | None, trimestre, hoy, cuentas=_cuentas) -> tuple | None:
    """(crecimiento, fin) del último trimestre según la SEC, si es más nuevo que el de Yahoo."""
    if crecimiento is not None and not _toca_mirar(trimestre, hoy):
        return None
    sec = crecimiento_por_trimestre(cuentas(ticker) or {})
    if not sec or (pd.Timestamp(hoy) - max(sec)).days > 2 * DIAS_SIN_TRIMESTRE:
        return None
    fin = max(sec)
    if crecimiento is not None:
        mismo = _el_de(sec, trimestre)
        if (fin - pd.Timestamp(trimestre)).days <= 20 or mismo is None or abs(mismo - crecimiento) > 1:
            return None
    return sec[fin], fin.date()


def flujo_al_dia(ticker: str, flujo: float, capex: float, hasta, hoy, cuentas=_cuentas) -> tuple | None:
    """(flujo operativo, capex, fin) de doce meses según la SEC, si son más nuevos que los de Yahoo."""
    if hasta is None or not _toca_mirar(hasta, hoy):
        return None
    cf = cuentas(ticker) or {}
    flujos = _doce_meses(_periodos(cf, FLUJO))
    for e in CAPEX:
        inversion = _doce_meses(_periodos(cf, e))
        f0, c0 = _el_de(flujos, hasta), _el_de(inversion, hasta)
        nuevos = [f for f in flujos if f in inversion and (f - pd.Timestamp(hasta)).days > 20]
        if f0 is None or c0 is None or not nuevos:
            continue
        if abs((f0 - c0) - (flujo - abs(capex))) <= 0.02 * abs(flujo) and abs(f0 - flujo) <= 0.02 * abs(flujo):
            fin = max(nuevos)
            return flujos[fin], -inversion[fin], fin.date()
    return None


def contraste(ventas: dict[str, dict], hoy, cuentas=_cuentas) -> list[dict]:
    """Donde la SEC le daría a la regla una respuesta distinta: ventas del año o del trimestre
    con otro signo, o el año al otro lado del 10 %.

    `ventas`: {ticker: {'anual', 'anio', 'trimestre', 'fin'}}, lo publicado."""
    def cambia(app, sec, cortes) -> bool:
        return abs(app - sec) > 1.5 and any((app < c) != (sec < c) for c in cortes)

    out = []
    for t, v in ventas.items():
        cf = cuentas(t)
        if not cf:
            continue
        if v.get('anual') is not None:
            anios = [{etiqueta(f): x for (i, f), x in _periodos(cf, e).items()
                      if DIAS_ANUAL[0] <= (f - i).days <= DIAS_ANUAL[1]} for e in TODAS_LAS_VENTAS]
            pares = [(s[v['anio']], s[v['anio'] - 1]) for s in anios if v['anio'] in s and s.get(v['anio'] - 1)]
            sec = round((max(pares)[0] / max(pares)[1] - 1) * 100, 1) if pares else v['anual']
            if cambia(v['anual'], sec, (0, 10)):
                out.append({'ticker': t, 'dato': 'año', 'periodo': str(v['anio']), 'app': v['anual'], 'sec': sec})
        sec = crecimiento_por_trimestre(cf)
        if v.get('trimestre') is not None and sec:
            fin = max(sec)
            if (pd.Timestamp(hoy) - fin).days <= 2 * DIAS_SIN_TRIMESTRE and \
                    (fin - pd.Timestamp(v['fin'])).days > -20 and cambia(v['trimestre'], sec[fin], (0,)):
                out.append({'ticker': t, 'dato': 'trimestre', 'periodo': fin.date().isoformat(),
                            'app': v['trimestre'], 'sec': sec[fin]})
    return out


def main() -> None:
    ruta = Path('docs/tikr_earnings_data.json')
    salida = json.loads(ruta.read_text())
    fund = pd.read_csv('docs/fundamental_scores.csv', usecols=['ticker', 'sector']).drop_duplicates('ticker')
    corregidas, quitadas = corregir_ventas_financieras(
        salida['data'], dict(zip(fund['ticker'], fund['sector'])), json.loads(Path('data/cik_por_ticker.json').read_text()))
    if corregidas or quitadas:
        ruta.write_text(json.dumps(salida, indent=2, ensure_ascii=False))
    print(f"Ventas de financieras: con las de la SEC {', '.join(corregidas) or 'ninguna'}; "
          f"sin dato {', '.join(quitadas) or 'ninguna'}")


if __name__ == '__main__':
    main()
