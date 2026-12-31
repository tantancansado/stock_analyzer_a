#!/usr/bin/env python3
"""El historial de la cuenta de IBKR: lo que vale cada día y cada movimiento de
dinero, para ver lo ganado en el año día a día y los dividendos (Mi cartera →
«Tu cuenta en IBKR»).

La cartera de `ibkr_flex_sync.py` es la foto del último día: cambia con cada
compra y venta, y con ella no se puede saber cuánto se ha ganado en el año. Eso
lo da otra consulta Flex, de solo lectura como la primera, con periodo de 365
días y tres secciones:
- «Net Asset Value (NAV) in Base»: el valor de la cuenta al cierre de cada día.
- «Cash Transactions»: ingresos y retiradas, dividendos, retenciones, intereses
  y comisiones, cada uno con su fecha.
- «Change in NAV»: el resumen del periodo, solo para comprobar que todo cuadra.
- «Trades» (30-dic-2026, para operar menos): cada ejecución, de donde sale una fila por
  mes con órdenes, comisiones y cuánto se trocea. Se guarda en `ibkr_movimientos` con
  tipo `TIPO_ORDENES` y las cuentas en `descripcion`, en JSON; las órdenes, no.
Cada pasada reescribe los días y movimientos que trae; lo de hace más de un año
sigue guardado en Supabase.

Lo ganado un día es lo que sube el valor de la cuenta menos lo que se ingresó
(o más lo que se retiró). La cuenta lo hace el navegador (`lib/cuentaIbkr.ts`).

PRIVACIDAD: como en `ibkr_flex_sync.py`, el repo y sus logs son públicos. Solo
se imprimen recuentos y si cuadra o no; nunca importes, tickers ni la cuenta.
Nada va a `docs/`.

Tablas de Supabase (creadas el 30-dic-2026; las lee solo su dueño y las escribe
solo la clave de servicio):

  create table public.ibkr_valor_diario (
    user_id uuid not null references auth.users(id) on delete cascade,
    fecha date not null,
    total numeric not null,       -- valor de la cuenta al cierre, en su divisa base
    efectivo numeric, acciones numeric, opciones numeric,
    moneda text not null,
    sp500 numeric,                -- el S&P 500 con dividendos (SPY ajustado), en la divisa base
    actualizado timestamptz not null default now(),
    primary key (user_id, fecha));
  create table public.ibkr_movimientos (
    user_id uuid not null references auth.users(id) on delete cascade,
    id text not null,             -- transactionID de IBKR
    fecha date not null, tipo text not null, simbolo text, descripcion text,
    importe numeric not null, moneda text not null, cambio_a_base numeric,
    actualizado timestamptz not null default now(),
    primary key (user_id, id));
  -- En las dos: row level security y `for select using (auth.uid() = user_id)`.

Entorno: IBKR_FLEX_TOKEN, IBKR_FLEX_QUERY_RENDIMIENTO, SUPABASE_URL,
SUPABASE_SERVICE_ROLE_KEY, SUPABASE_MONITOR_USER_ID.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter

from ibkr_flex_sync import UA, FlexError, _f, _fecha, descargar_informe
from supabase_auth import bearer

TABLA_VALOR = 'ibkr_valor_diario'
TABLA_MOVIMIENTOS = 'ibkr_movimientos'

# Lo que se comprueba que trae el informe; si falta, se dice el nombre, nunca el valor.
CAMPOS_VALOR = ('reportDate', 'total')
CAMPOS_MOVIMIENTO = ('type', 'amount', 'currency', 'fxRateToBase')


CAMPOS_OPERACION = ('ibOrderID', 'tradeDate', 'assetCategory', 'symbol', 'tradeMoney', 'ibCommission', 'ibCommissionCurrency')

TIPO_ORDENES = 'Órdenes del mes'
# Con 1 $ por orden, por debajo de esto la comisión empieza a pesar.
ORDEN_PEQUENA = 1500


def es_aportacion(tipo: str) -> bool:
    """Ingresos y retiradas: dinero que entra o sale, no ganancia. IBKR lo llama
    «Deposits & Withdrawals» o «Deposits/Withdrawals» según la versión."""
    t = (tipo or '').lower()
    return 'deposit' in t or 'withdraw' in t


def _dia(v: str | None) -> str | None:
    """«20261215;202000», «20261215» o «2026-12-15»: el día."""
    return _fecha((v or '').split(';')[0].split(' ')[0].split('T')[0])


def leer_informe(xml: str) -> dict:
    raiz = ET.fromstring(xml)
    moneda = ''
    for info in raiz.iter('AccountInformation'):
        moneda = (info.get('currency') or moneda).upper()

    # Un día puede venir de varias cuentas: se suman.
    valores: dict[str, dict] = {}
    for e in raiz.iter('EquitySummaryByReportDateInBase'):
        fecha, total = _dia(e.get('reportDate')), _f(e.get('total'))
        if not fecha or total is None:
            continue
        moneda = moneda or (e.get('currency') or '').upper()
        v = valores.setdefault(fecha, {'fecha': fecha, 'total': 0.0, 'efectivo': 0.0, 'acciones': 0.0, 'opciones': 0.0})
        v['total'] += total
        for campo, xml_campo in (('efectivo', 'cash'), ('acciones', 'stock'), ('opciones', 'options')):
            v[campo] += _f(e.get(xml_campo)) or 0.0

    movimientos: dict[str, dict] = {}
    repetidos: Counter = Counter()
    for e in raiz.iter('CashTransaction'):
        # Las filas de resumen repiten las de detalle, sumadas.
        if (e.get('levelOfDetail') or 'DETAIL').upper() not in ('DETAIL', ''):
            continue
        importe = _f(e.get('amount'))
        fecha = _dia(e.get('dateTime')) or _dia(e.get('settleDate')) or _dia(e.get('reportDate'))
        tipo = (e.get('type') or '').strip()
        if importe is None or not fecha or not tipo:
            continue
        mov = {'fecha': fecha, 'tipo': tipo, 'simbolo': (e.get('symbol') or '').strip() or None,
               'descripcion': (e.get('description') or '').strip() or None, 'importe': importe,
               'moneda': (e.get('currency') or moneda or '').upper(), 'cambio_a_base': _f(e.get('fxRateToBase'))}
        # Sin transactionID, una huella del movimiento: la misma fila de dos informes da
        # la misma clave y no se duplica. Dos filas iguales del mismo informe son dos
        # movimientos (tres ingresos de 1.000 € el mismo día) y la huella lleva su orden:
        # el 30-dic-2026 se perdían 38 de 67.
        mov['id'] = e.get('transactionID')
        if not mov['id']:
            huella = 'h' + hashlib.sha1(
                json.dumps([fecha, tipo, mov['simbolo'], importe, mov['moneda'], mov['descripcion']]).encode()).hexdigest()[:20]
            repetidos[huella] += 1
            mov['id'] = huella if repetidos[huella] == 1 else f'{huella}-{repetidos[huella]}'
        movimientos[mov['id']] = mov

    resumen = None
    for e in raiz.iter('ChangeInNAV'):
        resumen = dict(e.attrib)

    for v in valores.values():
        v['moneda'] = moneda
    return {'valores': sorted(valores.values(), key=lambda v: v['fecha']),
            'movimientos': sorted(movimientos.values(), key=lambda m: (m['fecha'], m['id'])),
            'resumen': resumen, 'moneda': moneda}


def ordenes_por_mes(xml: str, moneda: str, cierres=None) -> list[dict]:
    """Una fila por mes. Una orden puede ejecutarse en varios trozos: cuentan como una,
    el día del primero. Los cambios de divisa no son órdenes, pero su comisión sí se
    paga. El mes que el informe empieza a medias no se da: pisaría el que ya estaba
    guardado entero."""
    raiz = ET.fromstring(xml)
    filas = [e for e in raiz.iter('Trade') if (e.get('levelOfDetail') or 'EXECUTION').upper() == 'EXECUTION']
    filas = filas or list(raiz.iter('Order'))
    # Ejercicios y asignaciones de opciones no son órdenes de nadie.
    filas = [e for e in filas if (e.get('transactionType') or 'ExchTrade') == 'ExchTrade']
    if not filas or any(e.get(c) is None for c in CAMPOS_OPERACION for e in filas[:1]):
        return []
    comisiones = []
    ordenes: dict[str, dict] = {}
    for e in filas:
        fecha = _dia(e.get('tradeDate')) or _dia(e.get('dateTime'))
        if not fecha:
            continue
        comisiones.append({'fecha': fecha, 'moneda': (e.get('ibCommissionCurrency') or moneda).upper(),
                           'cambio_a_base': None, 'importe': -(_f(e.get('ibCommission')) or 0.0)})
        if (e.get('assetCategory') or '').upper() == 'CASH' or not e.get('ibOrderID'):
            continue
        o = ordenes.setdefault(e.get('ibOrderID'), {'fecha': fecha, 'importe': 0.0, 'accion': False, 'empresa': ''})
        o['fecha'] = min(o['fecha'], fecha)
        o['importe'] += abs(_f(e.get('tradeMoney')) or 0.0)
        o['accion'] = (e.get('assetCategory') or '').upper() == 'STK'
        o['empresa'] = (e.get('underlyingSymbol') or e.get('symbol') or '').strip()
    completar_cambio(comisiones, moneda, *([cierres] if cierres else []))
    if any(c['cambio_a_base'] is None for c in comisiones):
        return []

    desde = min((d for d in (_dia(e.get('fromDate')) for e in raiz.iter('FlexStatement')) if d), default=None)
    meses = sorted({c['fecha'][:7] for c in comisiones})
    salida = []
    for mes in meses:
        if desde is None or f'{mes}-01' < desde:
            continue
        del_mes = [o for o in ordenes.values() if o['fecha'][:7] == mes]
        coste = sum(c['importe'] * c['cambio_a_base'] for c in comisiones if c['fecha'][:7] == mes)
        cuentas = {'ordenes': len(del_mes), 'empresas': len({o['empresa'] for o in del_mes}),
                   'pequenas': sum(o['accion'] and o['importe'] < ORDEN_PEQUENA for o in del_mes)}
        salida.append({'id': f'ordenes-{mes}', 'fecha': f'{mes}-01', 'tipo': TIPO_ORDENES, 'simbolo': None,
                       'descripcion': json.dumps(cuentas), 'importe': -round(coste, 2), 'moneda': moneda, 'cambio_a_base': 1.0})
    return salida


def estructura(xml: str) -> str:
    """Qué secciones trae y qué campos esperados faltan. Sin un solo valor."""
    raiz = ET.fromstring(xml)
    n = Counter(e.tag for e in raiz.iter() if e.tag in ('EquitySummaryByReportDateInBase', 'CashTransaction', 'ChangeInNAV', 'Trade'))
    faltan = []
    for etiqueta, campos in (('EquitySummaryByReportDateInBase', CAMPOS_VALOR), ('CashTransaction', CAMPOS_MOVIMIENTO),
                              ('Trade', CAMPOS_OPERACION)):
        primero = next(raiz.iter(etiqueta), None)
        if primero is not None:
            faltan += [f'{etiqueta}.{c}' for c in campos if c not in primero.attrib]
    partes = [f'{t}: {n.get(t, 0)}' for t in ('EquitySummaryByReportDateInBase', 'CashTransaction', 'ChangeInNAV', 'Trade')]
    return ' · '.join(partes) + (f" · faltan campos: {', '.join(faltan)}" if faltan else '')


def pistas(xml: str, datos: dict) -> str:
    """Por qué los ingresos pueden no sumar lo del resumen: recuentos y una desviación
    en %, sin importes."""
    filas = [e for e in ET.fromstring(xml).iter('CashTransaction') if es_aportacion(e.get('type') or '')]
    niveles = Counter((e.get('levelOfDetail') or 'sin nivel').upper() for e in filas)
    huellas = Counter(tuple(sorted(e.attrib.items())) for e in filas)
    r = datos['resumen'] or {}
    ibkr = _f(r.get('depositsWithdrawals'))
    suma = sum(m['importe'] * (m['cambio_a_base'] or 1.0) for m in datos['movimientos'] if es_aportacion(m['tipo']))
    return (f"aportaciones por nivel {dict(niveles)} · sin transactionID {sum(not e.get('transactionID') for e in filas)}"
            f" · filas idénticas {sum(n - 1 for n in huellas.values())}"
            f" · en otra divisa {sum((e.get('currency') or '').upper() != datos['moneda'] for e in filas)}"
            f" · retiradas {sum((_f(e.get('amount')) or 0) < 0 for e in filas)}"
            f" · campo del resumen {'no viene' if ibkr is None else 'viene'}"
            + (f" · desviación {(suma / ibkr - 1) * 100:+.1f} %" if ibkr else ''))


def comprobar(datos: dict) -> list[str]:
    """Lo que no cuadra con el resumen de IBKR, en palabras y sin cifras."""
    r, valores = datos['resumen'], datos['valores']
    if not r or not valores:
        return [] if valores else ['el informe no trae el valor de cada día']
    avisos = []
    desde, hasta = _dia(r.get('fromDate')), _dia(r.get('toDate'))
    final = _f(r.get('endingValue'))
    if final is not None and valores[-1]['fecha'] == hasta:
        if abs(valores[-1]['total'] - final) > max(1.0, abs(final) * 0.005):
            avisos.append('el valor del último día no coincide con el del resumen')
    aportado_ibkr = _f(r.get('depositsWithdrawals'))
    if aportado_ibkr is not None and desde and hasta:
        aportado = sum(m['importe'] * (m['cambio_a_base'] or 1.0) for m in datos['movimientos']
                       if es_aportacion(m['tipo']) and desde <= m['fecha'] <= hasta)
        if abs(aportado - aportado_ibkr) > max(1.0, abs(aportado_ibkr) * 0.01):
            avisos.append('los ingresos y retiradas no suman lo del resumen')
    for campo, que in (('assetTransfers', 'traspasos de acciones'), ('internalCashTransfers', 'traspasos entre cuentas')):
        if abs(_f(r.get(campo)) or 0) > 1:
            avisos.append(f'hay {que}: lo ganado esos días sale mal, porque no son ingresos en efectivo')
    return avisos


def sp500_en_base(fechas: list[str], moneda: str) -> dict[str, float]:
    """El S&P 500 con dividendos (SPY ajustado) cada uno de esos días, en la divisa
    de la cuenta; el día sin bolsa en Nueva York, el del último día con ella. Si
    algo falla, nada: la comparación se queda sin pintar, no se inventa."""
    if not fechas:
        return {}
    try:
        import pandas as pd
        import yfinance as yf
        desde = (pd.Timestamp(fechas[0]) - pd.Timedelta(days=10)).date().isoformat()
        hasta = (pd.Timestamp(fechas[-1]) + pd.Timedelta(days=1)).date().isoformat()
        spy = yf.download('SPY', start=desde, end=hasta, auto_adjust=True, progress=False)['Close']
        if isinstance(spy, pd.DataFrame):
            spy = spy.iloc[:, 0]
        if moneda and moneda != 'USD':
            # Dólares por unidad de la divisa base (EURUSD=X: 1,17 dólares el euro).
            cambio = yf.download(f'{moneda}USD=X', start=desde, end=hasta, progress=False)['Close']
            if isinstance(cambio, pd.DataFrame):
                cambio = cambio.iloc[:, 0]
            spy = (spy / cambio.reindex(spy.index).ffill()).dropna()
        spy.index = pd.to_datetime(spy.index).tz_localize(None).normalize()
        # El relleno, sobre todos los días de bolsa: rellenando solo entre los días
        # pedidos, un festivo cogía el valor del día pedido anterior (meses antes).
        pedidas = pd.to_datetime(fechas)
        serie = spy.reindex(spy.index.union(pedidas)).sort_index().ffill().reindex(pedidas)
        return {f: round(float(v), 4) for f, v in zip(fechas, serie.tolist()) if v == v}
    except Exception as e:
        print(f'IBKR historial: sin S&P para comparar ({type(e).__name__})')
        return {}


def _cierres(simbolo: str, fechas: list[str]):
    import pandas as pd
    import yfinance as yf
    desde = (pd.Timestamp(min(fechas)) - pd.Timedelta(days=10)).date().isoformat()
    hasta = (pd.Timestamp(max(fechas)) + pd.Timedelta(days=1)).date().isoformat()
    c = yf.download(simbolo, start=desde, end=hasta, progress=False)['Close']
    if isinstance(c, pd.DataFrame):
        c = c.iloc[:, 0]
    c.index = pd.to_datetime(c.index).tz_localize(None).normalize()
    return c.dropna()


def completar_cambio(movimientos: list[dict], moneda: str, cierres=_cierres) -> tuple[int, int]:
    """El cambio a la divisa de la cuenta de los movimientos que no lo traen (la consulta
    Flex puede no llevar «FX Rate to Base»): el de mercado de ese día. Sin él, un
    ingreso en dólares se contaría como ganancia. Devuelve (completados, sin cambio)."""
    import pandas as pd
    faltan: dict[str, list[dict]] = {}
    for m in movimientos:
        if m['cambio_a_base'] is None:
            if m['moneda'] == moneda:
                m['cambio_a_base'] = 1.0
            else:
                faltan.setdefault(m['moneda'], []).append(m)
    puestos = 0
    for divisa, movs in faltan.items():
        try:
            # Yahoo da dólares por euro (EURUSD=X); las demás, directas (GBPEUR=X).
            serie = 1 / cierres(f'{moneda}USD=X', [m['fecha'] for m in movs]) if divisa == 'USD' \
                else cierres(f'{divisa}{moneda}=X', [m['fecha'] for m in movs])
        except Exception as e:
            print(f'IBKR historial: sin cambio de divisa ({type(e).__name__})')
            continue
        for m in movs:
            v = serie.asof(pd.Timestamp(m['fecha'])) if len(serie) else float('nan')
            if v == v and v > 0:
                m['cambio_a_base'] = round(float(v), 6)
                puestos += 1
    return puestos, sum(m['cambio_a_base'] is None for m in movimientos)


class Supabase:
    def __init__(self, url: str, clave: str, usuario: str):
        self.base, self.clave, self.usuario = url.rstrip('/'), clave, usuario

    def guardar(self, tabla: str, filas: list[dict], clave: str) -> None:
        """Upsert por lotes: un día o un movimiento que ya estaba se reescribe."""
        h = {'apikey': self.clave, **bearer(self.clave), 'Content-Type': 'application/json',
             'Prefer': 'resolution=merge-duplicates,return=minimal', **UA}
        for i in range(0, len(filas), 500):
            lote = [{**f, 'user_id': self.usuario} for f in filas[i:i + 500]]
            req = urllib.request.Request(f'{self.base}/rest/v1/{tabla}?on_conflict=user_id,{clave}',
                                         data=json.dumps(lote).encode(), headers=h, method='POST')
            with urllib.request.urlopen(req, timeout=30) as r:
                r.read()


def main() -> int:
    token = os.environ.get('IBKR_FLEX_TOKEN', '').strip()
    query = os.environ.get('IBKR_FLEX_QUERY_RENDIMIENTO', '').strip()
    if not token or not query:
        print('IBKR historial: sin IBKR_FLEX_QUERY_RENDIMIENTO — falta la consulta Flex del historial')
        return 0
    sb_url, sb_key = os.environ.get('SUPABASE_URL', ''), os.environ.get('SUPABASE_SERVICE_ROLE_KEY', '')
    usuario = os.environ.get('SUPABASE_MONITOR_USER_ID', '').strip()
    if not (sb_url and sb_key and usuario):
        print('IBKR historial: faltan credenciales de Supabase')
        return 1
    seco = '--dry-run' in sys.argv

    try:
        # Un año entero tarda más en generarse que la foto del día.
        xml = descargar_informe(token, query, intentos=25)
        datos = leer_informe(xml)
    except FlexError as e:
        print(f'IBKR historial: {e}')
        return 1
    except Exception as e:
        print(f'IBKR historial: no se pudo leer el informe ({type(e).__name__})')
        return 1

    print(f'IBKR historial: {estructura(xml)}')
    valores, movimientos = datos['valores'], datos['movimientos']
    if not valores:
        print('IBKR historial: el informe no trae el valor de cada día; no se escribe nada')
        return 1
    tipos = Counter('aportaciones' if es_aportacion(m['tipo']) else m['tipo'] for m in movimientos)
    print(f"IBKR historial: {len(valores)} días ({valores[0]['fecha'][:7]} a {valores[-1]['fecha'][:7]}) · "
          f"{len(movimientos)} movimientos ({', '.join(f'{n} {t}' for t, n in tipos.most_common())})")
    puestos, sin_cambio = completar_cambio(movimientos, datos['moneda'])
    if puestos or sin_cambio:
        print(f'IBKR historial: {puestos} movimientos con el cambio de mercado de su día; {sin_cambio} sin cambio')
    avisos = comprobar(datos)
    print('IBKR historial: cuadra con el resumen de IBKR' if not avisos else 'IBKR historial: OJO, ' + '; '.join(avisos))
    if avisos:
        print(f'IBKR historial: {pistas(xml, datos)}')

    meses = ordenes_por_mes(xml, datos['moneda'])
    print(f"IBKR historial: órdenes de {len(meses)} meses, {sum(json.loads(m['descripcion'])['ordenes'] for m in meses)} en total"
          if meses else 'IBKR historial: sin órdenes por mes (la consulta no trae «Trades», le faltan campos o no hay cambio)')

    try:
        import ideas_propias
        propias = ideas_propias.filas_para_guardar(xml)
        print(f'IBKR historial: {max(0, len(propias) - 1)} ideas propias medidas')
    except Exception as e:
        # Es un añadido: si falla, el historial se guarda igual.
        propias = []
        print(f'IBKR historial: ideas propias sin medir ({type(e).__name__})')

    sp = sp500_en_base([v['fecha'] for v in valores], datos['moneda'])
    if sp:
        for v in valores:
            v['sp500'] = sp.get(v['fecha'])

    if seco:
        print('IBKR historial: dry-run, no se escribe nada')
        return 0
    sb = Supabase(sb_url, sb_key, usuario)
    try:
        sb.guardar(TABLA_VALOR, valores, 'fecha')
        sb.guardar(TABLA_MOVIMIENTOS, movimientos + meses + propias, 'id')
    except Exception as e:
        print(f'IBKR historial: la escritura en Supabase falló ({type(e).__name__}); la próxima pasada lo completa')
        return 1
    print('IBKR historial: guardado')
    return 0


if __name__ == '__main__':
    sys.exit(main())
