"""«¿Y esta?» (4-dic-2026): la regla de Value US aplicada hoy a una empresa que no está en el
universo. El usuario compra cosas que no salen en la app; así puede ver qué diría la regla.

Cuentas de la SEC (cuentas_sec, beneficio contable) y precios de yfinance. La lista usa TIKR
(beneficio normalizado) y el estudio de noticias, así que el veredicto de aquí es el de la
regla sin ese estudio: lo que sería Prioridad se dice «a falta del estudio de las noticias»,
igual que hace la lista (value_bands.sin_estudio_a_observar). Las del universo no pasan por
aquí: la página enseña lo publicado.

Lo que no se sabe no se rellena: sin el trimestre, sin historia de PER o sin valoración
propia, la regla no la deja entrar, y se dice por qué.
"""
from __future__ import annotations

import json
import math
from datetime import date
from pathlib import Path

import pandas as pd

from bandas_per import bandas_de_ticker, cierre_conocido, ventas_anuales
from value_bands import (BENEFICIO_DE_PICO, CRECIMIENTO_QUE_JUSTIFICA, MARGEN_ANALISTAS_PARA_ENTRAR,
                         PER_BAJO_SU_MEDIA, RECORRIDO_DE_DOBLAR, UPSIDE_MIN, VENTAS_MINIMAS)

CIKS = Path(__file__).parent / 'data' / 'cik_por_ticker.json'
MULTIPLO_FCF = 21.8             # el DCF de la casa es un múltiplo de la caja libre (simulacion_value)
CORDURA = 200.0
UA = {'User-Agent': 'stock-research-script/1.0'}


def _pct(v):
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else round(float(v), 1)


def _num(v: float, dec: int = 1) -> str:
    return f'{v:,.{dec}f}'.replace(',', 'X').replace('.', ',').replace('X', '.')


def ingredientes(td: dict, mes: int, cierres: pd.Series, precio: float, hoy: pd.Timestamp,
                 financiero: bool) -> dict:
    """Lo que la regla mira, con el precio de hoy: ventas del último año, PER contra su
    historia, nuestro recorrido (P/E y caja libre) y el beneficio contra su tendencia."""
    b = bandas_de_ticker(td, cierres, mes, hoy)
    out = {'ventas_anual_pct': ventas_anuales(td, mes, hoy).get('ventas_anual_pct'),
           'tendencia_pct': b.get('tendencia_pct'), 'per_hoy': None, 'per_media': None, 'per_entrada': None,
           'z': None, 'pe_up': None, 'dcf_up': None, 'sin_historia': b.get('motivo')}
    if b.get('bpa'):
        out['per_hoy'] = round(precio / b['bpa'], 1) if b['bpa'] > 0 else None
    if 'mu' in b:
        out['z'] = (math.log(precio / b['bpa']) - b['mu']) / b['sd']
        out['per_media'] = round(math.exp(b['mu']), 1)
        out['per_entrada'] = round(math.exp(b['mu'] + PER_BAJO_SU_MEDIA * b['sd']), 1)
        out['pe_up'] = (b['mediana'] * b['bpa'] / precio - 1) * 100
        out['sin_historia'] = None
    m = td['financials_history']['metrics']
    cfo, capex, acc = m.get('cash_from_operations', {}), m.get('capex', {}), m.get('shares_diluted', {})
    conocidos = [y for y in sorted(set(cfo) & set(capex) & set(acc)) if cierre_conocido(int(y), mes) <= hoy]
    if conocidos and not financiero and acc[conocidos[-1]]:
        y = conocidos[-1]
        out['dcf_up'] = (MULTIPLO_FCF * (cfo[y] + capex[y]) / acc[y] / precio - 1) * 100
    return out


def clasificar_hoy(i: dict, trimestre_pct: float | None, analistas_pct: float | None,
                   roe_negativo: bool) -> dict:
    """{grupo: PRIORIDAD|OBSERVAR|FUERA, porque, falta: [...]} con las mismas cifras que la lista."""
    pe = i['pe_up'] if i['pe_up'] is not None and abs(i['pe_up']) <= CORDURA else None
    dcf = i['dcf_up'] if i['dcf_up'] is not None and abs(i['dcf_up']) <= CORDURA else None
    modelos = [v for v in (pe, dcf) if v is not None]
    contradicen = len(modelos) == 2 and (pe > 0) != (dcf > 0)
    recorrido = None if not modelos or contradicen else sum(modelos) / len(modelos)
    ventas, tend = i['ventas_anual_pct'], i['tendencia_pct']

    def fuera(porque: str) -> dict:
        return {'grupo': 'FUERA', 'porque': porque, 'falta': [], 'recorrido_pct': _pct(recorrido)}

    if roe_negativo:
        return fuera('tiene el ROE negativo: la regla la descarta')
    if analistas_pct is not None and analistas_pct < 0:
        return fuera(f'los analistas la ven por debajo de su precio ({_num(analistas_pct)} %)')
    if ventas is None:
        return fuera('no hay ventas de dos ejercicios seguidos con las que ver si el negocio crece')
    if ventas < VENTAS_MINIMAS:
        return fuera(f'las ventas cayeron en el último ejercicio ({_num(ventas)} %): el negocio empeora')
    if trimestre_pct is None:
        return fuera('sin las ventas del último trimestre frente al mismo de hace un año no se puede ver si empeora')
    if trimestre_pct < VENTAS_MINIMAS:
        return fuera(f'las ventas del último trimestre cayeron un {_num(abs(trimestre_pct))} % frente al de hace un año')
    if tend is not None and tend > BENEFICIO_DE_PICO:
        return fuera(f'el beneficio está un {_num(tend, 0)} % por encima de su tendencia: es de pico, no de siempre')
    if recorrido is None:
        return fuera('nuestra valoración no la respalda: el P/E y la caja libre dicen cosas opuestas o no hay con qué calcularlas'
                     if contradicen else 'sin valoración propia con la que medirla')
    if recorrido < UPSIDE_MIN:
        return fuera(f'nuestra valoración solo le ve un {_num(recorrido, 0)} % de recorrido; hace falta un {_num(UPSIDE_MIN, 0)} %')

    dobla = recorrido >= RECORRIDO_DE_DOBLAR and tend is not None
    barata = i['z'] is not None and i['z'] < PER_BAJO_SU_MEDIA
    crece = ventas >= CRECIMIENTO_QUE_JUSTIFICA
    falta = []
    if not dobla:
        if not crece:
            falta.append(f'crecer al {_num(CRECIMIENTO_QUE_JUSTIFICA, 0)} %: sus ventas crecieron un {_num(ventas)} % el último ejercicio')
        if i['z'] is None:
            falta.append('historia de PER con la que compararla (' + (i['sin_historia'] or 'sin datos') + ')')
        elif not barata:
            falta.append(f"que el PER baje de {_num(i['per_entrada'])}: está en {_num(i['per_hoy'])} con una media de "
                         f"{_num(i['per_media'])} en sus últimos años")
    if analistas_pct is not None and analistas_pct < MARGEN_ANALISTAS_PARA_ENTRAR:
        falta.append(f'que los analistas le vean al menos un {_num(MARGEN_ANALISTAS_PARA_ENTRAR, 0)} % hasta su objetivo '
                     f'(le ven un {_num(analistas_pct)} %)')
    if falta:
        return {'grupo': 'OBSERVAR', 'porque': 'pasa la puerta (crece, sin beneficio de pico y nuestra valoración le ve '
                f'un {_num(recorrido, 0)} %), pero le falta algo', 'falta': falta, 'recorrido_pct': _pct(recorrido)}
    porque = (f'nuestra valoración le ve un {_num(recorrido, 0)} % con el beneficio en su tendencia: puede doblar' if dobla
              else f"barata frente a su historia (PER {_num(i['per_hoy'])} con una media de {_num(i['per_media'])}) y "
                   f'creciendo un {_num(ventas)} %')
    return {'grupo': 'PRIORIDAD', 'porque': porque, 'falta': [], 'recorrido_pct': _pct(recorrido),
            'a_falta_del_estudio': True}


def trimestre_yoy(ventas_trimestrales: pd.Series) -> float | None:
    """Ventas del último trimestre frente al mismo de hace un año, emparejadas por fecha."""
    from financial_cross_check import mismo_periodo_hace
    par = mismo_periodo_hace(ventas_trimestrales)
    if not par or not par[1] or par[1] <= 0:
        return None
    return (par[0] / par[1] - 1) * 100


def veredicto(ticker: str) -> dict:
    import requests
    import yfinance as yf
    from cuentas_sec import hechos_de_companyfacts, td_desde_hechos, ventas_al_dia

    t = ticker.upper().strip()
    ciks = json.loads(CIKS.read_text())
    ficha = ciks.get(t)
    if not ficha:
        return {'ticker': t, 'grupo': None,
                'porque': 'no está entre las empresas de EE. UU. que podemos leer en la SEC (en NYSE o Nasdaq y con '
                          'ventas de 500 M$ o más algún año)'}
    r = requests.get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{int(ficha['cik']):010d}.json", headers=UA, timeout=30)
    r.raise_for_status()
    cf = r.json()
    hechos = hechos_de_companyfacts(cf)
    yt = yf.Ticker(t)
    res = td_desde_hechos(hechos, yt.splits)
    if not res:
        return {'ticker': t, 'grupo': None, 'porque': 'la SEC no tiene su beneficio anual'}
    td, mes = res
    hist = yt.history(start='2008-01-01', interval='1mo', auto_adjust=False)
    hist.index = pd.to_datetime(hist.index).tz_localize(None)
    hoy = pd.Timestamp(date.today())
    cierres = hist['Close'].dropna()
    cierres = cierres[cierres.index < hoy.replace(day=1)]
    info = yt.info or {}
    precio = float(info.get('currentPrice') or info.get('regularMarketPrice') or 0) or float(yt.fast_info.last_price)
    financiero = 6000 <= int(ficha.get('sic') or 0) <= 6799
    i = ingredientes(td, mes, cierres, precio, hoy, financiero)
    try:
        from financial_cross_check import con_ventas
        q = con_ventas(yt.quarterly_income_stmt)
        fila = q.loc['Total Revenue'].dropna() if q is not None and 'Total Revenue' in q.index else pd.Series(dtype=float)
        trimestre, fin = trimestre_yoy(fila), max(fila.index, default=None)
    except Exception:
        trimestre = fin = None
    nuevas = ventas_al_dia(t, trimestre, fin, hoy, cuentas=lambda _: cf)
    if nuevas:
        trimestre = nuevas[0]
    objetivo = info.get('targetMeanPrice')
    analistas = (float(objetivo) / precio - 1) * 100 if objetivo and (info.get('numberOfAnalystOpinions') or 0) > 0 else None
    roe = info.get('returnOnEquity')
    c = clasificar_hoy(i, trimestre, analistas, roe is not None and roe < 0)
    return {'ticker': t, 'nombre': info.get('longName') or ficha.get('name'), 'precio': round(precio, 2),
            'divisa': info.get('currency'), **c,
            'datos': {'ventas_anual_pct': _pct(i['ventas_anual_pct']), 'ventas_trimestre_pct': _pct(trimestre),
                      'per_hoy': i['per_hoy'], 'per_media': i['per_media'], 'per_entrada': i['per_entrada'],
                      'analistas_pct': _pct(analistas), 'beneficio_sobre_tendencia_pct': _pct(i['tendencia_pct'])},
            'fuente': 'Cuentas de la SEC (beneficio contable) y precios de Yahoo, a día de hoy. La lista usa TIKR y el '
                      'estudio de las noticias: para las del universo, manda lo publicado.'}
