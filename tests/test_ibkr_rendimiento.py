"""Historial de IBKR: lee el valor de cada día y los movimientos, comprueba que
cuadra con el resumen de IBKR y no saca ni un importe en el log público."""
import ibkr_rendimiento as r

XML = """<FlexQueryResponse queryName="historial" type="AF"><FlexStatements count="1">
<FlexStatement accountId="U1234567" fromDate="20261201" toDate="20261204" period="Last365CalendarDays">
<AccountInformation accountId="U1234567" currency="EUR"/>
<ChangeInNAV accountId="U1234567" currency="EUR" fromDate="20261201" toDate="20261204" startingValue="10000"
  depositsWithdrawals="1000" assetTransfers="0" internalCashTransfers="0" dividends="12.34" withholdingTax="-1.85"
  endingValue="11250.5" twr="1.3"/>
<EquitySummaryInBase>
<EquitySummaryByReportDateInBase accountId="U1234567" currency="EUR" reportDate="20261201" cash="500" stock="9600" options="0" total="10100"/>
<EquitySummaryByReportDateInBase accountId="U1234567" currency="EUR" reportDate="20261202" cash="1500" stock="9650" options="0" total="11150"/>
<EquitySummaryByReportDateInBase accountId="U1234567" currency="EUR" reportDate="20261203" cash="1510" stock="9690" options="0" total="11200"/>
<EquitySummaryByReportDateInBase accountId="U1234567" currency="EUR" reportDate="20261204" cash="1510" stock="9740.5" options="0" total="11250.5"/>
</EquitySummaryInBase>
<CashTransactions>
<CashTransaction accountId="U1234567" currency="EUR" fxRateToBase="1" symbol="" description="CASH RECEIPTS"
  dateTime="20261202;101500" amount="1000" type="Deposits/Withdrawals" transactionID="111" levelOfDetail="DETAIL"/>
<CashTransaction accountId="U1234567" currency="USD" fxRateToBase="0.8" symbol="ITUB" description="ITUB CASH DIVIDEND"
  dateTime="20261203;202000" amount="15.425" type="Dividends" transactionID="222" levelOfDetail="DETAIL"/>
<CashTransaction accountId="U1234567" currency="USD" fxRateToBase="0.8" symbol="ITUB" description="ITUB TAX"
  dateTime="20261203;202000" amount="-2.3125" type="Withholding Tax" transactionID="333" levelOfDetail="DETAIL"/>
<CashTransaction accountId="U1234567" currency="USD" fxRateToBase="0.8" symbol="" description="resumen"
  dateTime="20261203" amount="15.425" type="Dividends" levelOfDetail="SUMMARY"/>
</CashTransactions>
</FlexStatement></FlexStatements></FlexQueryResponse>"""


def test_lee_el_valor_de_cada_dia_y_los_movimientos():
    d = r.leer_informe(XML)
    assert d['moneda'] == 'EUR'
    assert [v['fecha'] for v in d['valores']] == ['2026-12-01', '2026-12-02', '2026-12-03', '2026-12-04']
    assert d['valores'][1] == {'fecha': '2026-12-02', 'total': 11150.0, 'efectivo': 1500.0, 'acciones': 9650.0,
                               'opciones': 0.0, 'moneda': 'EUR'}
    # La fila de resumen no se suma a las de detalle.
    assert [m['id'] for m in d['movimientos']] == ['111', '222', '333']
    div = d['movimientos'][1]
    assert (div['fecha'], div['tipo'], div['simbolo'], div['importe'], div['moneda'], div['cambio_a_base']) == \
        ('2026-12-03', 'Dividends', 'ITUB', 15.425, 'USD', 0.8)


def test_los_dos_nombres_de_ingresos_y_retiradas():
    assert r.es_aportacion('Deposits & Withdrawals') and r.es_aportacion('Deposits/Withdrawals')
    assert not r.es_aportacion('Dividends') and not r.es_aportacion('Withholding Tax')


def test_sin_transactionid_la_misma_fila_da_la_misma_clave():
    sin_id = XML.replace(' transactionID="222"', '')
    a, b = r.leer_informe(sin_id)['movimientos'], r.leer_informe(sin_id)['movimientos']
    assert [m['id'] for m in a] == [m['id'] for m in b] and len(a) == 3


def test_cuadra_con_el_resumen_y_avisa_si_no():
    assert r.comprobar(r.leer_informe(XML)) == []
    mal = r.comprobar(r.leer_informe(XML.replace('depositsWithdrawals="1000"', 'depositsWithdrawals="3000"')))
    assert mal == ['los ingresos y retiradas no suman lo del resumen']
    traspaso = r.comprobar(r.leer_informe(XML.replace('assetTransfers="0"', 'assetTransfers="5000"')))
    assert any('traspasos de acciones' in a for a in traspaso)
    otro_final = r.comprobar(r.leer_informe(XML.replace('endingValue="11250.5"', 'endingValue="12000"')))
    assert otro_final == ['el valor del último día no coincide con el del resumen']


def test_la_estructura_dice_secciones_y_campos_que_faltan_sin_valores():
    e = r.estructura(XML)
    assert 'EquitySummaryByReportDateInBase: 4' in e and 'CashTransaction: 4' in e and 'ChangeInNAV: 1' in e
    assert 'faltan' not in e
    assert 'faltan campos: CashTransaction.fxRateToBase' in r.estructura(XML.replace('fxRateToBase="1" ', ''))


def _entorno(monkeypatch):
    monkeypatch.setenv('IBKR_FLEX_TOKEN', 't'); monkeypatch.setenv('IBKR_FLEX_QUERY_RENDIMIENTO', 'q')
    monkeypatch.setenv('SUPABASE_URL', 'https://x.supabase.co'); monkeypatch.setenv('SUPABASE_SERVICE_ROLE_KEY', 'k')
    monkeypatch.setenv('SUPABASE_MONITOR_USER_ID', 'u')
    monkeypatch.setattr(r, 'descargar_informe', lambda t, q, intentos=10: XML)
    monkeypatch.setattr(r, 'sp500_en_base', lambda fechas, moneda: {f: 100.0 + i for i, f in enumerate(fechas)})
    monkeypatch.setattr('sys.argv', ['ibkr_rendimiento.py'])


def test_guarda_y_nunca_imprime_importes_tickers_ni_la_cuenta(monkeypatch, capsys):
    _entorno(monkeypatch)
    guardado = {}
    monkeypatch.setattr(r.Supabase, 'guardar', lambda self, tabla, filas, clave: guardado.setdefault(tabla, filas))
    assert r.main() == 0
    out = capsys.readouterr().out
    for dato in ('ITUB', 'U1234567', '11250', '10100', '15.425', '1000', '12.34'):
        assert dato not in out, f'el log público mostraría {dato}'
    assert '4 días' in out and 'cuadra' in out and 'guardado' in out
    assert [v['sp500'] for v in guardado['ibkr_valor_diario']] == [100.0, 101.0, 102.0, 103.0]
    assert len(guardado['ibkr_movimientos']) == 3


def test_sin_consulta_no_hace_nada(monkeypatch, capsys):
    monkeypatch.delenv('IBKR_FLEX_QUERY_RENDIMIENTO', raising=False)
    monkeypatch.setenv('IBKR_FLEX_TOKEN', 't')
    assert r.main() == 0
    assert 'falta la consulta Flex del historial' in capsys.readouterr().out


def test_dry_run_no_escribe(monkeypatch, capsys):
    _entorno(monkeypatch)
    monkeypatch.setattr('sys.argv', ['ibkr_rendimiento.py', '--dry-run'])
    monkeypatch.setattr(r.Supabase, 'guardar', lambda *a: (_ for _ in ()).throw(AssertionError('escribió')))
    assert r.main() == 0
    assert 'dry-run' in capsys.readouterr().out


def test_el_sp500_de_un_festivo_es_el_del_ultimo_dia_de_bolsa(monkeypatch):
    """El 26-nov (Acción de Gracias) cogía el valor del día pedido anterior, de junio."""
    import sys
    import types
    pd = __import__('pytest').importorskip('pandas')
    dias = pd.to_datetime(['2026-06-15', '2026-11-25', '2026-11-27'])
    precios = {'SPY': [600.0, 700.0, 710.0], 'EURUSD=X': [1.2, 1.25, 1.25]}
    falso = types.SimpleNamespace(download=lambda t, **k: pd.DataFrame({'Close': precios[t]}, index=dias))
    monkeypatch.setitem(sys.modules, 'yfinance', falso)
    fechas = ['2026-06-15', '2026-11-25', '2026-11-26', '2026-11-27']
    assert r.sp500_en_base(fechas, 'USD') == {'2026-06-15': 600.0, '2026-11-25': 700.0, '2026-11-26': 700.0, '2026-11-27': 710.0}
    assert r.sp500_en_base(fechas, 'EUR')['2026-11-26'] == 560.0


def test_el_cambio_que_falta_sale_del_mercado_de_ese_dia():
    import pandas as pd
    from ibkr_rendimiento import completar_cambio
    movs = [{'fecha': '2026-03-14', 'moneda': 'USD', 'cambio_a_base': None},   # sábado: el del viernes
            {'fecha': '2026-03-13', 'moneda': 'EUR', 'cambio_a_base': None},
            {'fecha': '2026-03-13', 'moneda': 'USD', 'cambio_a_base': 0.9},
            {'fecha': '2026-03-13', 'moneda': 'GBP', 'cambio_a_base': None}]

    def cierres(simbolo, fechas):
        if simbolo != 'EURUSD=X':
            raise ValueError(simbolo)
        return pd.Series([1.25], index=pd.to_datetime(['2026-03-13']))

    assert completar_cambio(movs, 'EUR', cierres) == (1, 1)
    assert [m['cambio_a_base'] for m in movs] == [0.8, 1.0, 0.9, None]


def test_dos_ingresos_iguales_el_mismo_dia_son_dos():
    from ibkr_rendimiento import leer_informe
    fila = '<CashTransaction type="Deposits/Withdrawals" currency="EUR" amount="1000" dateTime="20260601" description="CASH RECEIPTS"/>'
    xml = f'<F><AccountInformation currency="EUR"/>{fila * 3}</F>'
    movs = leer_informe(xml)['movimientos']
    assert sum(m['importe'] for m in movs) == 3000
    # Otro informe con las mismas filas da las mismas claves: no se duplican al guardar.
    assert [m['id'] for m in movs] == [m['id'] for m in leer_informe(xml)['movimientos']]
    assert len({m['id'] for m in movs}) == 3


def test_ordenes_por_mes():
    import json
    import pandas as pd
    from ibkr_rendimiento import ordenes_por_mes

    def op(orden, dia, simbolo, dinero, comision='-1', clase='STK', extra=''):
        return (f'<Trade ibOrderID="{orden}" tradeDate="{dia}" assetCategory="{clase}" symbol="{simbolo}" tradeMoney="{dinero}" '
                f'ibCommission="{comision}" ibCommissionCurrency="USD" {extra}/>')

    filas = [op('1', '20251231', 'A', '5000'),                                   # mes a medias: no sale
             op('2', '20260105', 'NVDA', '1000'), op('2', '20260105', 'NVDA', '1000', '0'),   # una orden en dos trozos
             op('3', '20260106', 'NVDA', '-500'),                                 # venta pequeña
             op('4', '20260107', 'UBER 260116C', '100', clase='OPT', extra='underlyingSymbol="UBER"'),
             op('5', '20260108', 'EUR.USD', '9000', '-2', clase='CASH'),
             op('', '20260109', 'UBER', '6000', '0', extra='transactionType="BookTrade"')]
    xml = f'<F><FlexStatement fromDate="20251230"><Trades>{"".join(filas)}</Trades></FlexStatement></F>'
    cierres = lambda s, f: pd.Series([1.25], index=pd.to_datetime(['2025-12-30']))
    [enero] = ordenes_por_mes(xml, 'EUR', cierres)
    assert enero['id'] == 'ordenes-2026-01' and enero['fecha'] == '2026-01-01'
    assert json.loads(enero['descripcion']) == {'ordenes': 3, 'empresas': 2, 'pequenas': 1}
    assert enero['importe'] == -4.0                                               # 5 $ a 0,8
    assert ordenes_por_mes(xml.replace('ibOrderID', 'otro'), 'EUR', cierres) == []   # sin el campo no se inventa
    assert ordenes_por_mes('<F/>', 'EUR', cierres) == []
