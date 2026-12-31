"""Las ventas de los bancos en TIKR son solo las comisiones (31-dic-2026)."""
import json
from pathlib import Path

import pytest

from cuentas_sec import (VENTAS_PARCIALES, contraste, corregir_ventas_financieras, crecimiento_por_trimestre,
                         flujo_al_dia, ventas_al_dia)


def _td(ventas, esperadas):
    return {'ntm': {'ntm_revenue': str(esperadas)},
            'financials_history': {'metrics': {'total_revenue': ventas}, 'revenue_cagr': {'3y': 1.0}}}


def _sec(anios):
    return {'facts': {'us-gaap': {'Revenues': {'units': {'USD': [
        {'start': f'{y}-01-01', 'end': f'{y}-12-31', 'val': v * 1e6, 'form': '10-K', 'filed': f'{y + 1}-02-20'}
        for y, v in anios.items()]}}}}}


CIKS = {t: {'cik': 1} for t in ('COF', 'MA', 'NVDA')}
SECTOR = {'COF': 'Financial Services', 'MA': 'Financial Services', 'NVDA': 'Technology'}


def test_el_banco_lleva_las_ventas_de_la_sec_y_lo_demas_no_se_toca():
    datos = {'COF': _td({'2024': 7904, '2025': 10556}, 66651), 'MA': _td({'2024': 28167, '2025': 32791}, 40786),
             'NVDA': _td({'2024': 130497, '2025': 215938}, 639478)}
    pedidos = []
    r = corregir_ventas_financieras(datos, SECTOR, CIKS, lambda c: pedidos.append(c) or _sec({2023: 1, 2024: 39112, 2025: 53434}))
    assert r == (['COF'], []) and len(pedidos) == 1
    assert datos['COF']['financials_history']['metrics']['total_revenue'] == {'2024': 39112.0, '2025': 53434.0}
    assert datos['MA']['financials_history']['metrics']['total_revenue']['2025'] == 32791


def test_sin_la_sec_se_queda_sin_dato():
    for respuesta in (None, _sec({2024: 39112}), _sec({2024: 7904, 2025: 10556})):
        datos = {'COF': _td({'2024': 7904, '2025': 10556}, 66651)}
        assert corregir_ventas_financieras(datos, SECTOR, CIKS, lambda c: respuesta) == ([], ['COF'])
        assert 'total_revenue' not in datos['COF']['financials_history']['metrics']


def test_lo_publicado_no_lleva_ventas_a_medias():
    datos = json.loads(Path('docs/tikr_earnings_data.json').read_text())['data']
    for t in ('COF', 'BAC', 'FCNCA', 'FHN', 'ALLY'):
        v = datos[t]['financials_history']['metrics'].get('total_revenue')
        assert not v or v[max(v)] >= VENTAS_PARCIALES * float(datos[t]['ntm']['ntm_revenue']), t


# ── Lo último publicado, cuando Yahoo no lo tiene ────────────────────────────

HOY = '2026-12-31'


def _hechos(**etiquetas):
    """{etiqueta: [(inicio, fin, M$)]} en la forma de companyfacts."""
    return {'facts': {'us-gaap': {e: {'units': {'USD': [
        {'start': i, 'end': f, 'val': v * 1e6, 'form': '10-Q', 'filed': '2026-11-01'} for i, f, v in filas]}}
        for e, filas in etiquetas.items()}}}


STZ = _hechos(Revenues=[('2025-03-01', '2025-05-31', 2515.0), ('2025-06-01', '2025-08-31', 2481.0),
                        ('2026-03-01', '2026-05-31', 2432.7), ('2026-06-01', '2026-08-31', 2633.0)])


def test_un_trimestre_que_yahoo_no_tiene_sale_de_la_sec():
    crec, fin = ventas_al_dia('STZ', -3.3, '2026-05-31', HOY, lambda t: STZ)
    assert (crec, fin.isoformat()) == (6.1, '2026-08-31')
    assert ventas_al_dia('THC', None, None, HOY, lambda t: STZ)[0] == 6.1        # Yahoo no trae nada


def test_no_se_mira_la_sec_si_yahoo_esta_al_dia_ni_se_mezclan_medidas_distintas():
    def no(_):
        raise AssertionError('no tocaba consultar la SEC')
    assert ventas_al_dia('MA', 5.0, '2026-09-30', HOY, no) is None
    assert ventas_al_dia('STZ', 1.5, '2026-05-31', HOY, lambda t: STZ) is None     # en mayo no dicen lo mismo
    assert ventas_al_dia('STZ', 6.1, '2026-08-31', HOY, lambda t: STZ) is None     # la SEC no tiene nada nuevo
    assert ventas_al_dia('ASML', None, None, HOY, lambda t: None) is None


def test_el_cuarto_trimestre_es_el_anio_menos_nueve_meses():
    cf = _hechos(Revenues=[('2024-10-01', '2024-12-31', 95), ('2025-01-01', '2025-09-30', 300),
                           ('2025-01-01', '2025-12-31', 414.5), ('2024-01-01', '2024-12-31', 380)])
    assert set(crecimiento_por_trimestre(cf).values()) == {20.5}


AMZN = {'NetCashProvidedByUsedInOperatingActivities': [
            ('2025-01-01', '2025-12-31', 139514), ('2025-01-01', '2025-09-30', 85000), ('2026-01-01', '2026-09-30', 113786)],
        'PaymentsToAcquireProductiveAssets': [
            ('2025-01-01', '2025-12-31', 131819), ('2025-01-01', '2025-09-30', 92000), ('2026-01-01', '2026-09-30', 175373)]}


def test_la_caja_libre_de_doce_meses_y_no_la_del_ejercicio_pasado():
    """AMZN, 31-dic-2026: +7.695 M$ del ejercicio 2025 contra -46.892 de los doce meses."""
    flujo, capex, fin = flujo_al_dia('AMZN', 139514e6, -131819e6, '2025-12-31', HOY, lambda t: _hechos(**AMZN))
    assert (flujo + capex) / 1e6 == pytest.approx(-46892) and capex < 0 and fin.isoformat() == '2026-09-30'


def test_si_el_capex_de_la_sec_es_otra_cosa_se_queda_el_de_yahoo():
    """JKHY capitaliza software: en Yahoo es capex y en la SEC va en otra partida."""
    assert flujo_al_dia('JKHY', 139514e6, -160000e6, '2025-12-31', HOY, lambda t: _hechos(**AMZN)) is None
    assert flujo_al_dia('AMZN', 139514e6, -131819e6, '2026-09-30', HOY, lambda t: pytest.fail('al día')) is None


def test_el_contraste_solo_avisa_si_la_regla_contestaria_otra_cosa():
    fcnca = _hechos(Revenues=[('2024-01-01', '2024-12-31', 9758), ('2025-01-01', '2025-12-31', 9541)])
    axp = _hechos(RevenueFromContractWithCustomerExcludingAssessedTax=[('2024-01-01', '2024-12-31', 38000), ('2025-01-01', '2025-12-31', 40432)],
                  RevenuesNetOfInterestExpense=[('2024-01-01', '2024-12-31', 65949), ('2025-01-01', '2025-12-31', 72229)])
    cuentas = {'FCNCA': fcnca, 'AXP': axp, 'STZ': STZ, 'BIEN': fcnca}.get
    v = {'FCNCA': {'anual': 4.5, 'anio': 2025}, 'AXP': {'anual': 10.2, 'anio': 2025}, 'BIEN': {'anual': -4.5, 'anio': 2025},
         'STZ': {'anual': None, 'anio': None, 'trimestre': -3.3, 'fin': '2026-05-31'}, 'SAP': {'anual': 3.0, 'anio': 2025}}
    assert [(d['ticker'], d['dato'], d['sec']) for d in contraste(v, HOY, cuentas)] == [('FCNCA', 'año', -2.2), ('STZ', 'trimestre', 6.1)]
