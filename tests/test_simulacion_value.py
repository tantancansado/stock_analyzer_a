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


def test_un_modelo_muy_alto_cuenta():
    """17-dic-2026: el universo de la simulación es de misma divisa, y ahí un P/E de
    +283 % (ADBE) es lo barata que está. Recorrido, la mediana de los dos."""
    p = clasificar(_panel([{'pe_up': 283.0, 'dcf_up': 120.0}]))
    assert p['recorrido'].iloc[0] == 201.5 and p['puerta'].iloc[0]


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


def test_la_cartera_pone_el_peso_de_la_app_y_el_resto_en_el_sp500():
    """Una idea al 10 % (volatilidad del 30 %) que sube un 10 % en un mes en que el S&P
    sube un 2 %: la cartera gana 0,1 × 10 + 0,9 × 2 = 2,8 %."""
    from simulacion_value import cartera
    idx = pd.date_range('2023-01-01', periods=15, freq='MS')
    # Volatilidad mensual de 8,66 % → 30 % al año, el peso completo exacto.
    alterna = [100 * (1.0866 if i % 2 else 1 / 1.0866) ** (i % 2) for i in range(14)]
    precios = pd.Series(alterna + [alterna[-1] * 1.10], index=idx)
    sp = pd.Series([100.0] * 14 + [102.0], index=idx)
    p = pd.DataFrame([{'ticker': 'X', 'mes': idx[-1], 'prio': True, 'z': -2.0}])
    serie = cartera(p, {'X': precios}, sp, {'X': 'Software'})
    assert serie[-1]['ideas'] == 1 and 9 <= serie[-1]['invertido'] <= 10
    assert abs(serie[-1]['app'] - (100 * (1 + serie[-1]['invertido'] / 100 * 0.10 + (1 - serie[-1]['invertido'] / 100) * 0.02))) < 0.05
    assert serie[-1]['sp500'] == 102.0


def test_entre_todas_las_ideas_como_mucho_la_mitad():
    from simulacion_value import cartera
    idx = pd.date_range('2023-01-01', periods=15, freq='MS')
    precios = {f'T{k}': pd.Series([100 * (1.0866 if i % 2 else 1.0) for i in range(15)], index=idx) for k in range(8)}
    p = pd.DataFrame([{'ticker': t, 'mes': idx[-1], 'prio': True, 'z': -2.0} for t in precios])
    serie = cartera(p, precios, pd.Series(100.0, index=idx), {t: t for t in precios})
    assert serie[-1]['ideas'] == 8 and serie[-1]['invertido'] == 50.0


def test_sin_ideas_el_mes_va_entero_al_sp500():
    from simulacion_value import cartera
    idx = pd.date_range('2024-01-01', periods=3, freq='MS')
    sp = pd.Series([100.0, 105.0, 110.25], index=idx)
    p = pd.DataFrame([{'ticker': 'X', 'mes': m, 'prio': False, 'z': 0.0} for m in idx[1:]])
    serie = cartera(p, {}, sp, {})
    assert [s['app'] for s in serie] == [s['sp500'] for s in serie] == [105.0, 110.25]


def test_como_mucho_dos_por_tema():
    from simulacion_value import cartera
    idx = pd.date_range('2023-01-01', periods=14, freq='MS')
    precios = pd.Series([100 * (1.05 if i % 2 else 1.0) for i in range(14)], index=idx)
    sp = pd.Series(100.0, index=idx)
    p = pd.DataFrame([{'ticker': t, 'mes': idx[-1], 'prio': True, 'z': z} for t, z in (('A', -3), ('B', -2), ('C', -1))])
    serie = cartera(p, {t: precios for t in 'ABC'}, sp, {t: 'Software' for t in 'ABC'})
    assert serie[-1]['ideas'] == 2


def test_resumen_de_cartera():
    from simulacion_value import resumen_cartera
    serie = [{'mes': f'2023-{m:02d}', 'app': 100 * 1.02 ** m, 'sp500': 100 * 1.01 ** m, 'invertido': 50.0, 'ideas': 3}
             for m in range(1, 13)]
    r = resumen_cartera(serie)
    assert r['todo']['app']['total_pct'] == round((1.02 ** 12 - 1) * 100, 1)
    assert r['todo']['sp500']['anual_pct'] == round((1.01 ** 12 - 1) * 100, 1)
    assert r['ultimos_12_meses'] is not None and r['meses_sin_ideas'] == 0
    assert resumen_cartera([]) is None


def _r(app, sp):
    return {'ultimos_12_meses': {'app': {'total_pct': app}, 'sp500': {'total_pct': sp}}}


def test_aviso_solo_el_dia_que_cambia_de_lado():
    from simulacion_value import cambio_de_ventaja
    assert cambio_de_ventaja(_r(14.3, 8.4), _r(12.0, 8.4)) is None          # sigue por delante
    aviso = cambio_de_ventaja(_r(9.0, 8.4), _r(7.0, 8.4))
    assert aviso and 'por detrás' in aviso and '+7,0 %' in aviso and '+8,4 %' in aviso
    assert cambio_de_ventaja(_r(7.0, 8.4), _r(6.0, 8.4)) is None            # sigue por detrás: no se repite
    assert 'vuelve a ir por delante' in cambio_de_ventaja(_r(6.0, 8.4), _r(9.0, 8.4))
    assert cambio_de_ventaja(None, _r(1.0, 8.4)) is None                     # sin el de ayer no hay cambio


def test_universo_y_tras_impuestos():
    """El universo es la media de todas por igual; tras impuestos, la ganancia de una idea
    vendida paga el 21 % en diciembre (aproximado) y el S&P comprado no paga nada."""
    from simulacion_value import TIPO_IMPUESTO, cartera
    idx = pd.date_range('2023-01-01', periods=14, freq='MS')
    plano = [100 * (1.0866 if i % 2 else 1.0) for i in range(13)]       # volatilidad ~30 %
    sube = pd.Series(plano + [plano[-1] * 1.5], index=idx)
    otra = pd.Series([100.0] * 14, index=idx)
    sp = pd.Series([100.0] * 14, index=idx)
    # Entra en dic-2023 (compra al cierre de nov), sube un 50 % y sale en ene-2024: tributa en dic-2024.
    p = pd.DataFrame([{'ticker': 'X', 'mes': idx[-2], 'prio': True, 'z': -2.0},
                      {'ticker': 'X', 'mes': idx[-1], 'prio': True, 'z': -2.0}])
    serie = cartera(p, {'X': sube, 'Y': otra}, sp, {})
    ultimo = serie[-1]
    # Dos meses: cada uno, la media de X e Y (que no se mueve).
    esperado = 100 * (1 + (sube.iloc[-2] / sube.iloc[-3] - 1) / 2) * (1 + (sube.iloc[-1] / sube.iloc[-2] - 1) / 2)
    assert ultimo['universo'] == round(esperado, 2)
    assert ultimo['app_neto'] == ultimo['app']                           # aún no vendida: no paga
    assert TIPO_IMPUESTO == 0.21


def test_la_venta_con_ganancia_paga_en_diciembre():
    from simulacion_value import cartera
    idx = pd.date_range('2023-10-01', periods=15, freq='MS')            # oct-2023 … dic-2024
    base = [100 * (1.0866 if i % 2 else 1.0) for i in range(12)]
    x = pd.Series(base + [base[-1] * 1.3, base[-1] * 1.3, base[-1] * 1.3], index=idx)
    sp = pd.Series(100.0, index=idx)
    # En Prioridad en oct-2024 (sube un 30 %) y fuera desde nov-2024: se vende al cierre de oct.
    meses = [idx[-3], idx[-2], idx[-1]]
    p = pd.DataFrame([{'ticker': 'X', 'mes': m, 'prio': m == idx[-3], 'z': -2.0} for m in meses])
    serie = cartera(p, {'X': x}, sp, {})
    assert serie[-1]['mes'] == '2024-12' and serie[-1]['app_neto'] < serie[-1]['app']
    ganancia = serie[-1]['app'] - 100
    assert abs((serie[-1]['app'] - serie[-1]['app_neto']) - 0.21 * ganancia) < 0.05


def test_la_base_lleva_un_20_por_ciento_de_oro():
    """Sin ideas, el mes entero va a la base: 80 % S&P y 20 % oro (position_sizer.BASE_ORO_PCT)."""
    from position_sizer import BASE_ORO_PCT
    from simulacion_value import cartera
    idx = pd.date_range('2024-01-01', periods=2, freq='MS')
    sp, oro = pd.Series([100.0, 110.0], index=idx), pd.Series([100.0, 120.0], index=idx)
    p = pd.DataFrame([{'ticker': 'X', 'mes': idx[1], 'prio': False, 'z': 0.0}])
    serie = cartera(p, {}, sp, {}, oro)
    assert BASE_ORO_PCT == 20.0
    assert serie[0]['app'] == round(100 * (1 + 0.8 * 0.10 + 0.2 * 0.20), 2) and serie[0]['sp500'] == 110.0


def test_el_laboratorio_solo_cuenta_lo_que_pasa_desde_su_inicio():
    from simulacion_value import LAB_VENTAJA_PTS, cartera, clasificar, laboratorio, subida_3m
    idx = pd.date_range('2025-06-01', '2028-01-01', freq='MS')
    precios, filas = {}, []
    for k in range(6):
        # Cada empresa cae hasta julio de 2027 y sube después: la candidata espera, la regla no.
        v = [100.0]
        for m in idx[1:]:
            v.append(v[-1] * ((0.90 if m.month % 2 else 0.96) if m < pd.Timestamp('2027-07-01') else 1.06))
        precios[f'T{k}'] = pd.Series(v, index=idx)
        for m in pd.date_range('2027-02-01', '2027-12-01', freq='MS'):
            filas.append({'ticker': f'T{k}', 'mes': m, 'ventas': 15.0, 'z': -1.5, 'pe_up': 40.0, 'dcf_up': 30.0,
                          'tend': 0.0, 'r3': subida_3m(precios[f'T{k}'], m)})
        filas.append({**filas[-1], 'mes': pd.Timestamp('2026-12-01'), 'z': 1.0})
    sp = pd.Series(100.0, index=idx)
    panel, temas = pd.DataFrame(filas), {f'T{k}': f's{k}' for k in range(6)}
    regla = clasificar(panel)
    serie = cartera(regla, precios, sp, temas)
    [c] = laboratorio(panel, regla, serie, precios, sp, temas, None)
    assert c['ventaja_pts'] > LAB_VENTAJA_PTS and c['compras_distintas'] == 12
    assert c['meses'] == 11 and not c['gana']                    # aún no hay un año
    hasta_2026 = [f for f in serie if f['mes'] < '2027-01']
    [c] = laboratorio(panel[panel['mes'] < '2027-01-01'], regla[regla['mes'] < '2027-01-01'], hasta_2026, precios, sp, temas, None)
    assert c['ventaja_pts'] is None and not c['gana']
