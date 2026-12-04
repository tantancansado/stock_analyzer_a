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
