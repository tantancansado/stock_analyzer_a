"""La simulación de la página de Resultados: la regla de hoy hacia atrás, mes a mes."""
import numpy as np
import pandas as pd

from simulacion_value import clasificar, motivo, operaciones, resumen

MESES = pd.date_range('2024-01-01', periods=6, freq='MS')


def _panel(filas):
    base = {'ventas': 15.0, 'z': -1.5, 'pe_up': 40.0, 'dcf_up': 30.0, 'tend': 0.0}
    return pd.DataFrame([{'ticker': 'X', 'mes': MESES[i], **base, **f} for i, f in enumerate(filas)])


def test_entra_y_se_queda_hasta_el_motivo_de_venta():
    """Se entra a -1σ y se sale a -0,75σ, como la lista desde el 1-dic-2026."""
    p = clasificar(_panel([{'z': -1.2}, {'z': -0.9}, {'z': -0.8}, {'z': -0.7}, {'z': -0.9}, {}]))
    assert list(p['prio']) == [True, True, True, False, False, True]


def test_sin_haber_entrado_el_umbral_de_salida_no_basta():
    assert not clasificar(_panel([{'z': -0.9}]))['prio'].iloc[0]


def test_un_modelo_que_delira_se_descarta_y_queda_el_otro():
    """ADBE: el P/E le daba +283 % y el scorer no lo publica; su recorrido es el del DCF."""
    p = clasificar(_panel([{'pe_up': 283.0, 'dcf_up': 120.0}]))
    assert p['recorrido'].iloc[0] == 120.0 and p['puerta'].iloc[0]


def test_modelos_que_se_contradicen_no_dan_recorrido():
    assert not clasificar(_panel([{'pe_up': 40.0, 'dcf_up': -30.0}]))['puerta'].iloc[0]


def test_el_pico_no_entra():
    assert not clasificar(_panel([{'tend': 60.0}]))['prio'].iloc[0]


def test_puede_doblar_entra_sin_crecer_al_diez():
    assert clasificar(_panel([{'ventas': 3.0, 'z': -0.5, 'pe_up': 150.0, 'dcf_up': 120.0}]))['prio'].iloc[0]


def test_operacion_cerrada_y_abierta():
    p = clasificar(_panel([{}, {}, {'z': -0.5}, {'z': -0.5}, {}, {}]))
    idx = pd.date_range('2023-12-01', periods=7, freq='MS')
    precios = {'X': pd.Series([100, 110, 120, 90, 95, 100, 130.0], index=idx)}
    sp = pd.Series([100, 101, 102, 103, 104, 105, 106.0], index=idx)
    ops = operaciones(p, precios, sp)
    assert len(ops) == 2
    cerrada, abierta = ops
    # Compra al cierre de dic-23 (100), vende al de feb-24 (120): dos meses dentro.
    assert cerrada == {'ticker': 'X', 'entra': '2024-01', 'sale': '2024-02', 'meses': 2, 'resultado_pct': 20.0,
                       'sp500_pct': 2.0, 'motivo': 'su PER ya no estaba barato contra su historia', 'abierta': False}
    # Entra en may-24 (compra al cierre de abr-24, 95) y sigue: vale el último cierre (100).
    assert abierta['abierta'] and abierta['sale'] is None and abierta['resultado_pct'] == round((100 / 95 - 1) * 100, 2)


def test_motivos_de_venta():
    r = {'pico': False, 'puerta': True, 'z': -0.9, 'ventas': 8.0}
    assert motivo(r) == 'las ventas bajaron del 10 %'
    assert motivo({**r, 'puerta': False}).startswith('salió de la puerta')
    assert motivo(None) == 'sin datos ese mes'


def test_resumen_separa_periodos_y_abiertas():
    ops = [{'entra': '2022-03', 'resultado_pct': 10.0, 'sp500_pct': 4.0, 'meses': 2, 'abierta': False},
           {'entra': '2025-05', 'resultado_pct': -5.0, 'sp500_pct': 3.0, 'meses': 3, 'abierta': False},
           {'entra': '2025-08', 'resultado_pct': -36.7, 'sp500_pct': 10.0, 'meses': 16, 'abierta': True},
           {'entra': '2026-12', 'resultado_pct': 0.0, 'sp500_pct': 0.0, 'meses': 0, 'abierta': True}]
    r = resumen(ops)
    assert r['todas']['operaciones'] == 2 and r['todas']['le_ganan_al_sp500'] == 1
    assert r['2021-23']['frente_al_sp500_mediana'] == 6.0 and r['2024-26']['frente_al_sp500_mediana'] == -8.0
    assert r['abiertas']['operaciones'] == 1 and r['abiertas']['resultado_mediana'] == -36.7
    assert resumen([])['todas'] is None
