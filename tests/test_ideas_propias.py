import json

import pandas as pd

import ideas_propias as ip

DIAS = pd.bdate_range('2025-01-01', '2026-12-31')


def op(dia, simbolo, acciones, precio, comision=1.0):
    return {'fecha': dia, 'simbolo': simbolo, 'acciones': acciones, 'precio': precio, 'comision': comision}


def test_varias_ordenes_seguidas_son_una_idea_y_tras_una_pausa_otra():
    lista = ip.ideas([op('2026-03-02', 'A', 10, 100), op('2026-03-03', 'A', 10, 90), op('2026-03-10', 'A', -20, 110),
                      op('2026-03-20', 'A', 5, 100), op('2026-03-25', 'A', -5, 100),
                      op('2026-06-01', 'A', 1, 100), op('2026-03-05', 'B', -5, 50), op('2026-03-06', 'B', 5, 40)])
    assert [(i['simbolo'], i['entra'], i['ordenes']) for i in lista] == [('A', '2026-03-02', 5), ('A', '2026-06-01', 1)]
    assert lista[0]['caja'] == 2200 - 1900 - 5 and lista[0]['maximo'] == 1902     # el corto en B no es una idea de compra
    assert lista[0]['acciones'] == 0 and lista[1]['acciones'] == 1


def test_la_eleccion_a_90_dias_lo_sacado_y_como_estaba():
    sube = pd.Series([100 + i * 0.1 for i in range(len(DIAS))], index=DIAS)
    plano = pd.Series(100.0, index=DIAS)
    lista = ip.ideas([op('2026-03-02', 'A', 10, 100, 0), op('2026-03-04', 'A', -10, 101, 0), op('2026-12-01', 'A', 1, 100)])
    vieja, nueva = ip.medir(lista, {'A': sube}, plano, lambda s, d: d.month == 3, pd.Timestamp('2026-12-31'))
    assert vieja['sacado'] == 1.0 and vieja['app'] and vieja['trimestre'] > 0 and vieja['caida'] == 0
    assert vieja['eleccion'] > 0 and vieja['eleccion_sp'] == 0
    assert nueva['eleccion'] is None and nueva['sacado'] is None and nueva['abierta'] and not nueva['app']
    todas = ip.que_funciona([vieja, nueva])[0]
    assert (todas['ideas'], todas['le_ganan'], todas['basta']) == (1, 1, False)


def test_del_informe_a_las_filas_y_sin_campos_nada():
    def fila(dia, n, precio):
        return (f'<Trade assetCategory="STK" currency="USD" symbol="A" tradeDate="{dia}" dateTime="{dia};100000" '
                f'quantity="{n}" tradePrice="{precio}" ibCommission="-1"/>')
    xml = f'<F><FlexStatement fromDate="20260101">{fila("20260302", 10, 100)}{fila("20260303", -10, 110)}</FlexStatement></F>'
    precios = lambda s, d: {k: pd.Series(100.0, index=DIAS) for k in s}
    filas = ip.filas_para_guardar(xml, precios, pd.Timestamp('2026-12-31'))
    assert [f['id'] for f in filas] == ['idea-A-2026-03-02', 'ideas-resumen']
    assert filas[0]['importe'] == 98.0
    json.dumps(filas, allow_nan=False)
    assert ip.filas_para_guardar(xml.replace('tradePrice', 'otro'), precios) == []
    assert ip.filas_para_guardar('<F/>', precios) == []
