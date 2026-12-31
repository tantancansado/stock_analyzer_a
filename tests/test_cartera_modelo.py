"""La cartera modelo en vivo: la app seguida al pie de la letra desde el 9-nov-2026."""
import pandas as pd

from cartera_modelo import INICIO, RANGO_FIJADO_PTS, criterio, libro, recalcular


def _cierres(dias, **series):
    idx = pd.to_datetime(dias)
    return pd.DataFrame({k: v for k, v in series.items()}, index=idx)


def test_compra_con_su_peso_y_vende_con_la_regla():
    dias = ['2026-11-09', '2026-11-10', '2026-11-11', '2026-11-12']
    c = _cierres(dias, SPY=[100, 100, 100, 100], GLD=[100, 100, 100, 100], X=[50, 55, 60, 60])
    ops = [{'ticker': 'X', 'entrada': '2026-11-09', 'precio_entrada': 50.0, 'peso_pct': 10.0,
            'salida': '2026-11-11', 'precio_salida': 60.0, 'motivo': 'su PER ya no está barato'}]
    r = recalcular(ops, c, 20.0)
    # 10 % en X, que sube un 20 % hasta la venta: la cartera gana un 2 %; la base no se mueve.
    assert r['serie'][-1]['valor'] == 102.0 and r['posiciones'] == []
    assert round(r['realizado']['2026'], 3) == 2.0


def test_un_dia_sin_bolsa_vende_el_siguiente():
    """26-nov-2026, Acción de Gracias: sin cierre, la venta de BRO no se aplicaba."""
    dias = ['2026-11-09', '2026-11-25', '2026-11-27']
    c = _cierres(dias, SPY=[100, 100, 100], GLD=[100, 100, 100], X=[50, 55, 60])
    ops = [{'ticker': 'X', 'entrada': '2026-11-09', 'precio_entrada': 50.0, 'peso_pct': 10.0,
            'salida': '2026-11-26', 'precio_salida': 55.0, 'motivo': 'analistas'}]
    r = recalcular(ops, c, 20.0)
    assert r['posiciones'] == [] and r['serie'][-1]['valor'] == 101.0


def test_sin_peso_no_se_compra():
    dias = ['2026-11-09', '2026-11-10']
    c = _cierres(dias, SPY=[100, 110], GLD=[100, 100], X=[50, 100])
    ops = [{'ticker': 'X', 'entrada': '2026-11-09', 'precio_entrada': 50.0, 'peso_pct': 0.0,
            'salida': None, 'precio_salida': None, 'motivo': None}]
    r = recalcular(ops, c, 20.0)
    assert r['serie'][-1]['valor'] == 108.0 and r['posiciones'] == []      # solo la base: 0,8 × 10 %


def test_entre_todas_como_mucho_la_mitad_y_sin_vender_nada():
    """31-dic-2026: con 45 % en ideas, la sexta solo entra por lo que cabe y la séptima no entra;
    si las compradas suben por encima de la mitad, no se venden."""
    dias = ['2027-01-04', '2027-01-05', '2027-01-06']
    n = [f'T{k}' for k in range(7)]
    c = _cierres(dias, SPY=[100] * 3, GLD=[100] * 3, **{t: [10, 10, 20] for t in n})
    ops = [{'ticker': t, 'entrada': dias[min(k // 5, 1)], 'precio_entrada': 10.0, 'peso_pct': 9.0,
            'salida': None, 'precio_salida': None, 'motivo': None} for k, t in enumerate(n)]
    r = recalcular(ops, c, 20.0, 50.0)
    assert [f['en_ideas_pct'] for f in r['serie']] == [45.0, 50.0, 66.7]
    assert len(r['posiciones']) == 6 and 'T6' not in {p['ticker'] for p in r['posiciones']}


def test_el_libro_no_cambia_el_peso_ya_apuntado_ni_lo_inventa():
    ideas = pd.DataFrame([
        {'ticker': 'ADBE', 'signal_date': '2026-11-12', 'signal_price': 237.6, 'exit_reason': None},
        {'ticker': 'PAYX', 'signal_date': '2026-12-04', 'signal_price': 115.0, 'exit_reason': None},
        {'ticker': 'ZZZ', 'signal_date': '2026-11-20', 'signal_price': 10.0, 'exit_reason': None}])
    anterior = [{'ticker': 'ADBE', 'entrada': '2026-11-12', 'peso_pct': 7.0}]
    ops = {o['ticker']: o for o in libro(ideas, anterior, {'ADBE': 3.0, 'PAYX': 9.5}, '2026-12-04')}
    assert ops['ADBE']['peso_pct'] == 7.0            # el de su día, no el de hoy
    assert ops['PAYX']['peso_pct'] == 9.5            # entra hoy: el de hoy
    assert ops['ZZZ']['peso_pct'] is None            # no se sabe: no se compra


def test_criterio_fijado_antes():
    serie = [{'fecha': INICIO, 'valor': 100.0, 'sp500': 100.0}, {'fecha': '2026-12-03', 'valor': 104.0, 'sp500': 101.0}]
    c = criterio(serie, {'2026': 10.0})
    assert c['fijado_el'] == '2026-12-03' and c['juzgar_el'] == '2027-11-09'
    assert c['valor_tras_impuestos'] == round(104.0 - 0.21 * 10.0, 2) and c['cumple_hoy'] is True
    # La meta no se mueve: el rango es el del día en que se fijó, no el de la simulación de hoy.
    assert c['rango_simulacion_12m_pts'] == [-5.3, 17.8] == list(RANGO_FIJADO_PTS)
    assert criterio([serie[0], {**serie[1], 'valor': 125.0}], {})['cumple_hoy'] is False   # +24: fuera del rango
