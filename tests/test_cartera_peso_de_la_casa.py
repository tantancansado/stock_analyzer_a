"""El peso y el objetivo de cada posición de Mi cartera los pone la casa.

Hasta el 5-dic-2026 este fichero vigilaba también a la IA de Mi cartera (acción,
estrategia de opciones, contrato sugerido). Se quitó: el contador de gasto no la veía
y su texto no decidía nada que no dijera la casa.
"""
import ticker_api as api


def test_pesos_de_cartera_con_la_regla_de_la_lista(monkeypatch):
    """Una Prioridad al 25 % se recorta al techo; un fondo no lleva peso; el objetivo es el nuestro."""
    import numpy as np
    import pandas as pd
    import position_sizer as ps
    idx = pd.bdate_range('2025-11-01', periods=260)
    rng = np.random.default_rng(1)
    precios = pd.DataFrame({'AAA': 100 * np.exp(np.cumsum(rng.normal(0, 0.30 / np.sqrt(252), 260)))}, index=idx)
    monkeypatch.setattr(ps, 'precios_diarios', lambda t: precios)
    enriched = [
        {'ticker': 'AAA', 'asset_type': 'stock', 'es_fondo': False, 'portfolio_pct': 25.0, 'current_price': 100.0},
        {'ticker': 'VOO', 'asset_type': 'stock', 'es_fondo': True, 'portfolio_pct': 75.0, 'current_price': 500.0},
    ]
    casa = {'AAA': {'value_grupo': 'PRIORIDAD', 'objetivo_propio': 130.0}}
    assert api._pesos_de_cartera(enriched, casa) == []
    a, voo = enriched
    assert a['peso_accion'] == 'REDUCIR' and a['peso_recomendado_pct'] == a['peso_techo_pct']
    assert a['upside_propio_pct'] == 30.0
    assert 'peso_accion' not in voo


def test_la_cartera_y_el_aviso_de_venta_usan_el_mismo_objetivo(monkeypatch):
    """Con divergencia ALTA el aviso de venta no tiene objetivo: la cartera tampoco."""
    import pandas as pd
    fund = pd.DataFrame([
        {'ticker': 'SANA', 'current_price': 100.0, 'analyst_upside_pct': 20.0,
         'target_price_dcf_upside_pct': 25.0, 'target_price_pe_upside_pct': 15.0},
        {'ticker': 'CHOCA', 'current_price': 100.0, 'analyst_upside_pct': 60.0,
         'target_price_dcf_upside_pct': -10.0, 'target_price_pe_upside_pct': -5.0},
    ]).set_index('ticker')
    monkeypatch.setattr(api, 'DF_FUND_US', fund)
    monkeypatch.setattr(api, '_load_csv', lambda *a, **k: pd.DataFrame())
    casa = api._casa_para_cartera()
    assert casa['SANA']['objetivo_propio'] == 120.0
    assert 'CHOCA' not in casa
