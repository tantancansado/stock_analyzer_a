"""Las ideas del usuario, sacadas de sus compras en IBKR (31-dic-2026). Él: «si tengo que
rellenarlo yo, no; si lo sacas de mis compras en IBKR, sí».

Una idea es una racha en la misma empresa: varias compras y ventas con menos de
`PAUSA_DIAS` días entre medias son la misma. De cada una se miden dos cosas distintas:

- la elección: comprarla el primer día y no tocarla `HORIZONTE_DIAS` días (el mínimo de
  `horizontes.py`), contra el S&P en los mismos días;
- lo sacado: lo ganado de verdad operándola, sobre lo más que tuvo invertido.

Y cómo estaba al comprarla (la caída desde su máximo de un año, los tres meses de antes,
si la app la tenía en Prioridad), para ver qué clase de compras le funciona.

Solo acciones compradas en dólares: las opciones no se pueden medir así. Son datos
privados: van a `ibkr_movimientos` (Supabase, solo su dueño), nunca a `docs/` ni al log.
"""
from __future__ import annotations

import json
import logging
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

import pandas as pd

from horizontes import PRINCIPAL

HORIZONTE_DIAS = int(PRINCIPAL.rstrip('d'))
PAUSA_DIAS = 30
SESIONES_ANO, SESIONES_TRIMESTRE = 252, 63
CAIDA_GRANDE = -20.0
TIPO_IDEA, TIPO_RESUMEN = 'Idea propia', 'Resumen de ideas'
CAMPOS = ('symbol', 'tradeDate', 'quantity', 'tradePrice', 'ibCommission', 'currency', 'assetCategory')
MINIMO_PARA_HABLAR = 10        # con menos ideas en un grupo no se saca nada en claro


def ideas(operaciones: list[dict]) -> list[dict]:
    """`operaciones`: [{fecha, simbolo, acciones (+ compra, − venta), precio, comision}],
    en orden. Lo que empieza vendiendo (un corto, o algo comprado antes del informe) no es
    una idea de compra que se pueda medir."""
    por_empresa: dict[str, list[dict]] = defaultdict(list)
    for o in sorted(operaciones, key=lambda o: o['fecha']):
        por_empresa[o['simbolo']].append(o)
    salida = []
    for simbolo, ops in por_empresa.items():
        idea, tiene = None, 0.0
        for o in ops:
            dia = pd.Timestamp(o['fecha'][:10])
            if abs(tiene) < 1e-6 and (idea is None or (dia - pd.Timestamp(idea['ultima'])).days > PAUSA_DIAS):
                if idea:
                    salida.append(idea)
                idea = {'simbolo': simbolo, 'entra': o['fecha'][:10], 'ultima': o['fecha'][:10], 'ordenes': 0,
                        'caja': 0.0, 'maximo': 0.0, 'corta': o['acciones'] < 0, 'acciones': 0.0}
            idea['ordenes'] += 1
            idea['ultima'] = o['fecha'][:10]
            idea['caja'] -= o['acciones'] * o['precio'] + o['comision']
            idea['maximo'] = max(idea['maximo'], -idea['caja'])
            tiene += o['acciones']
            idea['corta'] = idea['corta'] or tiene < -1e-6
            idea['acciones'] = 0.0 if abs(tiene) < 1e-6 else tiene
        if idea:
            salida.append(idea)
    return sorted((i for i in salida if not i['corta']), key=lambda i: (i['entra'], i['simbolo']))


def _en(serie: pd.Series, dia: pd.Timestamp) -> float | None:
    v = serie.asof(dia) if len(serie) and dia >= serie.index[0] else float('nan')
    return float(v) if v == v and v > 0 else None


def medir(lista: list[dict], cierres: dict[str, pd.Series], sp500: pd.Series, en_app, hoy: pd.Timestamp) -> list[dict]:
    """Cada idea con su elección a 90 días, lo sacado y cómo estaba al comprarla.
    `cierres`: ajustados y diarios. `en_app(simbolo, dia) -> bool`."""
    salida = []
    for i in lista:
        s = cierres.get(i['simbolo'])
        dia = pd.Timestamp(i['entra'])
        f = {'simbolo': i['simbolo'], 'entra': i['entra'], 'ordenes': i['ordenes'], 'abierta': i['acciones'] > 0,
             'ultima': i['ultima'], 'app': bool(en_app(i['simbolo'], dia)), 'eleccion': None, 'eleccion_sp': None,
             'sacado': None, 'ganado': None, 'caida': None, 'trimestre': None}
        # La caja no lleva lo que aún tiene: una idea abierta no ha sacado nada todavía.
        if not f['abierta'] and i['maximo'] > 0:
            f['ganado'] = round(i['caja'], 2)
            f['sacado'] = round(i['caja'] / i['maximo'] * 100, 2)
        if s is not None:
            antes = s[s.index < dia]             # lo que se sabía al comprar: hasta el cierre de la víspera
            if len(antes) >= SESIONES_TRIMESTRE + 1:
                f['caida'] = round((antes.iloc[-1] / antes.iloc[-SESIONES_ANO:].max() - 1) * 100, 1)
                f['trimestre'] = round((antes.iloc[-1] / antes.iloc[-1 - SESIONES_TRIMESTRE] - 1) * 100, 1)
            fin = dia + pd.Timedelta(days=HORIZONTE_DIAS)
            if fin <= hoy:
                a, b, c, d = _en(s, dia), _en(s, fin), _en(sp500, dia), _en(sp500, fin)
                if a and b and c and d:
                    f['eleccion'], f['eleccion_sp'] = round((b / a - 1) * 100, 2), round((d / c - 1) * 100, 2)
        salida.append(f)
    return salida


GRUPOS = (
    ('La app también la tenía en Prioridad', lambda f: f['app']),
    ('La app no la tenía', lambda f: not f['app']),
    ('Había caído más de un 20 %', lambda f: f['caida'] is not None and f['caida'] <= CAIDA_GRANDE),
    ('Estaba a menos de un 20 % de su máximo', lambda f: f['caida'] is not None and f['caida'] > CAIDA_GRANDE),
    ('Venía subiendo en tres meses', lambda f: f['trimestre'] is not None and f['trimestre'] > 0),
    ('Venía cayendo en tres meses', lambda f: f['trimestre'] is not None and f['trimestre'] <= 0),
)


def que_funciona(medidas: list[dict]) -> list[dict]:
    """Por clase de compra: cuántas, la mediana contra el S&P a 90 días y cuántas le ganan."""
    salida = []
    for nombre, es in (('Todas', lambda f: True), *GRUPOS):
        v = [f['eleccion'] - f['eleccion_sp'] for f in medidas if f['eleccion'] is not None and es(f)]
        salida.append({'grupo': nombre, 'ideas': len(v), 'basta': len(v) >= MINIMO_PARA_HABLAR,
                       'mediana': round(float(pd.Series(v).median()), 1) if v else None,
                       'le_ganan': sum(x > 0 for x in v)})
    return salida


def leer_operaciones(xml: str) -> tuple[list[dict], str | None]:
    """Las compras y ventas de acciones en dólares del informe Flex y su primer día."""
    raiz = ET.fromstring(xml)
    filas = [e for e in raiz.iter('Trade') if (e.get('levelOfDetail') or 'EXECUTION').upper() == 'EXECUTION'
             and (e.get('assetCategory') or '').upper() == 'STK' and (e.get('currency') or '').upper() == 'USD']
    if not filas or any(filas[0].get(c) is None for c in CAMPOS):
        return [], None
    salida = []
    for e in filas:
        dia = e.get('tradeDate').replace('-', '')
        hora = (e.get('dateTime') or '').replace(':', '')[-6:]
        salida.append({'fecha': f'{dia[:4]}-{dia[4:6]}-{dia[6:8]}T{hora}', 'simbolo': e.get('symbol').strip(),
                       'acciones': float(e.get('quantity')), 'precio': float(e.get('tradePrice')),
                       'comision': -float(e.get('ibCommission') or 0)})
    desde = min((d.replace('-', '') for d in (e.get('fromDate') for e in raiz.iter('FlexStatement')) if d), default=None)
    return salida, desde and f'{desde[:4]}-{desde[4:6]}-{desde[6:8]}'


def _cierres(simbolos: list[str], desde: str) -> dict[str, pd.Series]:
    import yfinance as yf
    # yfinance escribe en el log los tickers que no encuentra, y el log es público.
    logging.getLogger('yfinance').disabled = True
    c = yf.download([s.replace(' ', '-') for s in simbolos], start=desde, progress=False, auto_adjust=True)['Close']
    c.index = pd.to_datetime(c.index).tz_localize(None).normalize()
    return {s: c[s.replace(' ', '-')].dropna() for s in simbolos
            if s.replace(' ', '-') in c.columns and c[s.replace(' ', '-')].notna().any()}


def en_prioridad(docs: Path = Path('docs')):
    """¿La tenía la app en Prioridad ese día? Desde el 9-nov-2026, lo publicado; antes, lo
    que habría dicho la regla de hoy (la simulación, por meses)."""
    tramos = []
    try:
        vivo = json.loads((docs / 'historial_ideas.json').read_text())['ideas']
        tramos += [(i['ticker'], pd.Timestamp(i['entrada']), pd.Timestamp(i['salida'] or '2100-01-01')) for i in vivo]
        inicio = min(t[1] for t in tramos)
        for o in json.loads((docs / 'simulacion_value.json').read_text())['operaciones']:
            fin = pd.Timestamp(o['sale'] or '2100-01-01') + pd.offsets.MonthEnd(0)
            tramos.append((o['ticker'], pd.Timestamp(o['entra']), min(fin, inicio - pd.Timedelta(days=1))))
    except (OSError, ValueError, KeyError):
        return lambda simbolo, dia: False
    return lambda simbolo, dia: any(t == simbolo and a <= dia <= b for t, a, b in tramos)


def filas_para_guardar(xml: str, cierres=_cierres, hoy: pd.Timestamp | None = None) -> list[dict]:
    """Una fila por idea y otra con lo que funciona. Lo que ya estaba en marcha cuando
    empieza el informe no se da: no se sabe cuándo ni a cuánto se compró."""
    ops, desde = leer_operaciones(xml)
    lista = ideas(ops)
    if desde and any(o['fecha'][:10] <= desde for o in ops):
        lista = [i for i in lista if pd.Timestamp(i['entra']) > pd.Timestamp(desde) + pd.Timedelta(days=PAUSA_DIAS)]
    if not lista:
        return []
    hoy = hoy or pd.Timestamp.now().normalize()
    inicio = (pd.Timestamp(lista[0]['entra']) - pd.Timedelta(days=400)).date().isoformat()
    precios = cierres(sorted({i['simbolo'] for i in lista} | {'SPY'}), inicio)
    if 'SPY' not in precios:
        return []
    medidas = medir(lista, precios, precios['SPY'], en_prioridad(), min(hoy, precios['SPY'].index[-1]))
    comun = {'moneda': 'USD', 'cambio_a_base': None}
    filas = [{'id': f"idea-{f['simbolo']}-{f['entra']}", 'fecha': f['entra'], 'tipo': TIPO_IDEA, 'simbolo': f['simbolo'],
              'descripcion': json.dumps(f), 'importe': f['ganado'] or 0.0, **comun} for f in medidas]
    return [*filas, {'id': 'ideas-resumen', 'fecha': hoy.date().isoformat(), 'tipo': TIPO_RESUMEN, 'simbolo': None,
                     'descripcion': json.dumps(que_funciona(medidas), ensure_ascii=False), 'importe': 0.0, **comun}]
