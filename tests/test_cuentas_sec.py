"""Las ventas de los bancos en TIKR son solo las comisiones (31-dic-2026)."""
import json
from pathlib import Path

from cuentas_sec import VENTAS_PARCIALES, corregir_ventas_financieras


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
