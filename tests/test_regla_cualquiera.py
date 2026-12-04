"""«¿Y esta?»: la regla de Value US para una empresa de fuera del universo (4-dic-2026)."""
import pandas as pd

from cuentas_sec import anuales, etiqueta, hechos_de_companyfacts, publicado, td_desde_hechos
from regla_cualquiera import clasificar_hoy

BASE = {'ventas_anual_pct': 12.0, 'tendencia_pct': 5.0, 'per_hoy': 18.0, 'per_media': 25.0, 'per_entrada': 20.0,
        'z': -1.4, 'pe_up': 30.0, 'dcf_up': 20.0, 'sin_historia': None}


def test_barata_y_creciendo_es_prioridad_a_falta_del_estudio():
    c = clasificar_hoy(BASE, 8.0, 15.0, False)
    assert c['grupo'] == 'PRIORIDAD' and c['a_falta_del_estudio'] is True
    assert '18,0' in c['porque'] and '25,0' in c['porque']        # PER en números, no en σ


def test_sin_el_trimestre_no_entra():
    """Como la lista: sin el dato trimestral, fuera (no se da por bueno)."""
    assert clasificar_hoy(BASE, None, 15.0, False)['grupo'] == 'FUERA'


def test_ventas_cayendo_fuera():
    assert clasificar_hoy({**BASE, 'ventas_anual_pct': -2.0}, 8.0, 15.0, False)['grupo'] == 'FUERA'
    assert clasificar_hoy(BASE, -1.0, 15.0, False)['grupo'] == 'FUERA'


def test_beneficio_de_pico_fuera():
    assert 'pico' in clasificar_hoy({**BASE, 'tendencia_pct': 80.0}, 8.0, 15.0, False)['porque']


def test_sin_margen_de_analistas_observar():
    c = clasificar_hoy(BASE, 8.0, 3.0, False)
    assert c['grupo'] == 'OBSERVAR' and any('analistas' in f for f in c['falta'])
    assert clasificar_hoy(BASE, 8.0, -4.0, False)['grupo'] == 'FUERA'
    assert clasificar_hoy(BASE, 8.0, None, False)['grupo'] == 'PRIORIDAD'      # sin analistas no se pide


def test_cara_frente_a_su_historia_observar_con_el_per_que_le_falta():
    c = clasificar_hoy({**BASE, 'z': 0.2, 'per_hoy': 26.0}, 8.0, 15.0, False)
    assert c['grupo'] == 'OBSERVAR' and any('baje de 20,0' in f for f in c['falta'])


def test_sin_valoracion_que_la_respalde_fuera():
    assert clasificar_hoy({**BASE, 'pe_up': 5.0, 'dcf_up': 4.0}, 8.0, 15.0, False)['grupo'] == 'FUERA'
    assert clasificar_hoy({**BASE, 'pe_up': 30.0, 'dcf_up': -20.0}, 8.0, 15.0, False)['grupo'] == 'FUERA'


def test_puede_doblar_sin_crecer_al_10():
    c = clasificar_hoy({**BASE, 'ventas_anual_pct': 3.0, 'z': 0.5, 'pe_up': 150.0, 'dcf_up': 120.0}, 2.0, 40.0, False)
    assert c['grupo'] == 'PRIORIDAD' and 'doblar' in c['porque']


def test_roe_negativo_fuera():
    assert clasificar_hoy(BASE, 8.0, 15.0, True)['grupo'] == 'FUERA'


# ── El lector de la SEC ──────────────────────────────────────────────────────

def test_la_etiqueta_del_anio_es_la_de_tikr():
    assert etiqueta(pd.Timestamp('2026-01-31')) == 2025      # WMT: enero es del año anterior
    assert etiqueta(pd.Timestamp('2025-02-28')) == 2025      # STZ
    assert etiqueta(pd.Timestamp('2025-12-31')) == 2025
    # LULU, ejercicios de 52-53 semanas: unos años acaban a final de enero, otros en febrero
    assert etiqueta(pd.Timestamp('2025-02-02')) == etiqueta(pd.Timestamp('2025-01-28')) + 0 == 2024


def test_solo_cuentan_periodos_de_un_anio_y_la_mayor_de_las_ventas():
    a = anuales([{'start': '2024-01-01', 'end': '2024-12-31', 'val': 100, 'filed': '2025-02-01'},
                 {'start': '2024-10-01', 'end': '2024-12-31', 'val': 30, 'filed': '2025-02-01'},   # trimestre
                 {'start': '2024-01-01', 'end': '2024-12-31', 'val': 90, 'filed': '2025-02-01'}])
    assert {k: v[0] for k, v in a.items()} == {pd.Timestamp('2024-12-31'): 100.0}


def test_en_frames_la_fecha_de_publicacion_sale_del_registro():
    fin = pd.Timestamp('2019-09-28')
    assert publicado({'accn': '0000320193-21-000105'}, fin).year == 2021
    assert publicado({'filed': '2019-10-31'}, fin) == pd.Timestamp('2019-10-31')


SPLIT_2020 = pd.Series([4.0], index=pd.to_datetime(['2020-08-31']))


def test_el_bpa_publicado_pasa_a_la_base_de_hoy_segun_cuando_se_publico():
    """Un 4 por 1 en agosto de 2020: lo publicado antes se divide entre 4; lo de después, no."""
    hechos = {'NetIncomeLoss': [{'start': '2018-09-30', 'end': '2019-09-28', 'val': 55e9},
                                {'start': '2020-09-27', 'end': '2021-09-25', 'val': 94e9}],
              'EarningsPerShareDiluted': [{'start': '2018-09-30', 'end': '2019-09-28', 'val': 11.89, 'filed': '2019-10-31'},
                                          {'start': '2020-09-27', 'end': '2021-09-25', 'val': 5.61, 'filed': '2021-10-29'}],
              'PaymentsToAcquirePropertyPlantAndEquipment': [{'start': '2018-09-30', 'end': '2019-09-28', 'val': 10e9}]}
    td, mes = td_desde_hechos(hechos, SPLIT_2020)
    h = td['analyst_estimates']['historico_norm']
    assert mes == 9
    assert round(h['2019']['eps_norm'], 4) == round(11.89 / 4, 4) and h['2021']['eps_norm'] == 5.61
    assert td['financials_history']['metrics']['capex']['2019'] == -10e9
    # las acciones salen del beneficio entre el BPA: cuentan todas las clases
    assert round(td['financials_history']['metrics']['shares_diluted']['2021'] / 1e9, 2) == round(94 / 5.61, 2)


def test_sin_bpa_publicado_usa_las_acciones_diluidas():
    hechos = {'NetIncomeLoss': [{'start': '2018-09-30', 'end': '2019-09-28', 'val': 50e9}],
              'WeightedAverageNumberOfDilutedSharesOutstanding': [
                  {'start': '2018-09-30', 'end': '2019-09-28', 'val': 5e9, 'filed': '2019-10-31'}]}
    td, _ = td_desde_hechos(hechos, SPLIT_2020)
    assert td['analyst_estimates']['historico_norm']['2019']['eps_norm'] == 50e9 / 20e9


def test_de_companyfacts_solo_informes_anuales_y_el_ultimo_publicado():
    cf = {'facts': {'us-gaap': {'NetIncomeLoss': {'units': {'USD': [
        {'start': '2023-01-01', 'end': '2023-12-31', 'val': 10, 'filed': '2024-02-01', 'form': '10-K'},
        {'start': '2023-01-01', 'end': '2023-12-31', 'val': 11, 'filed': '2025-02-01', 'form': '10-K'},
        # PAYX: el informe de retribuciones, publicado después, con un cero
        {'start': '2023-01-01', 'end': '2023-12-31', 'val': 0, 'filed': '2026-09-04', 'form': 'DEF 14A'}]}},
        'EarningsPerShareDiluted': {'units': {'USD/shares': [
            {'start': '2023-01-01', 'end': '2023-12-31', 'val': 2.2, 'filed': '2025-02-01', 'form': '10-K'}]}}}}}
    hechos = hechos_de_companyfacts(cf)
    assert [h['val'] for h in hechos['NetIncomeLoss']] == [11]
    assert [h['val'] for h in hechos['EarningsPerShareDiluted']] == [2.2]


def test_el_beneficio_usa_la_etiqueta_de_reserva_y_un_cero_es_un_hueco():
    hechos = {'NetIncomeLoss': [{'start': '2023-01-01', 'end': '2023-12-31', 'val': 0}],
              'ProfitLoss': [{'start': '2023-01-01', 'end': '2023-12-31', 'val': 7e9},
                             {'start': '2022-01-01', 'end': '2022-12-31', 'val': 6e9}]}
    td, _ = td_desde_hechos(hechos, pd.Series(dtype=float))
    assert td['financials_history']['metrics']['net_income'] == {'2022': 6e9, '2023': 7e9}
