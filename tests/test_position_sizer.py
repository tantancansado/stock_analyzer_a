"""Peso en cartera: igual para cada idea de PRIORIDAD, ajustado por riesgo y ciclo.

Sustituye el 8-nov-2026 a un Kelly sobre todo el tracker que daba casi el mismo
número a todas, ponía stops técnicos (el usuario vende a precio objetivo) y
dimensionaba la lista vieja de cinco dimensiones, no Value US.
"""
import numpy as np
import pandas as pd
import pytest

import position_sizer as ps


def _precios(vols: dict[str, float], parecidas: tuple[str, ...] = (), n=260, semilla=0):
    """Cierres diarios con la volatilidad anual pedida; las `parecidas` comparten casi todo el movimiento."""
    rng = np.random.default_rng(semilla)
    comun = rng.normal(0, 1, n)
    cols = {}
    for t, v in vols.items():
        propio = rng.normal(0, 1, n)
        z = 0.95 * comun + 0.31 * propio if t in parecidas else propio
        z = z / z.std()
        cols[t] = 100 * np.exp(np.cumsum(z * v / 100 / np.sqrt(252)))
    return pd.DataFrame(cols, index=pd.bdate_range('2025-11-01', periods=n))


def test_la_volatilidad_sale_de_los_precios():
    vol, _ = ps.riesgo(_precios({'A': 20.0, 'B': 60.0}))
    assert vol['A'] == pytest.approx(20.0, abs=1.5)
    assert vol['B'] == pytest.approx(60.0, abs=4.0)


def test_sin_medio_año_de_precios_no_hay_volatilidad():
    vol, _ = ps.riesgo(_precios({'NUEVA': 30.0}, n=60))
    assert 'NUEVA' not in vol


@pytest.mark.parametrize('vol,peso', [(19.0, 10.0), (30.0, 10.0), (34.0, 9.0), (64.0, 4.5), (600.0, 1.0)])
def test_posicion_completa_por_riesgo(vol, peso):
    """KO lleva la entera; las de equipos de chips, la mitad; nunca menos del mínimo."""
    assert ps.peso_completo(vol) == peso


@pytest.mark.parametrize('vol', [None, float('nan'), 0.0])
def test_sin_volatilidad_no_se_inventa_un_peso(vol):
    assert ps.peso_completo(vol) is None


def _lista(*filas):
    return pd.DataFrame([{'ticker': t, 'value_grupo': g, 'value_score': s} for t, g, s in filas])


def test_dos_por_ciclo_y_van_las_mas_baratas():
    """Lam, KLA y Applied se mueven igual: la de peor nota se queda sin peso."""
    precios = _precios({'LRCX': 64.0, 'KLAC': 64.0, 'AMAT': 64.0, 'KO': 19.0},
                       parecidas=('LRCX', 'KLAC', 'AMAT'))
    vol, corr = ps.riesgo(precios)
    assert corr.at['LRCX', 'AMAT'] >= ps.CORRELACION_CICLO
    r = ps.pesos_de_ideas(_lista(('AMAT', 'PRIORIDAD', 85), ('LRCX', 'PRIORIDAD', 92),
                                 ('KLAC', 'PRIORIDAD', 88), ('KO', 'PRIORIDAD', 81)), vol, corr).set_index('ticker')
    assert r.loc['LRCX', 'peso_objetivo_pct'] == 4.5
    assert r.loc['KLAC', 'peso_objetivo_pct'] == 4.5
    assert r.loc['AMAT', 'peso_objetivo_pct'] == 0.0
    assert 'LRCX y KLAC' in r.loc['AMAT', 'peso_motivo']
    assert r.loc['KO', 'peso_objetivo_pct'] == 10.0
    assert r.loc['KO', 'ciclo'] == ''


def test_observar_no_recibe_dinero_nuevo():
    vol, corr = ps.riesgo(_precios({'X': 25.0}))
    r = ps.pesos_de_ideas(_lista(('X', 'OBSERVAR', 55)), vol, corr).iloc[0]
    assert r['peso_objetivo_pct'] == 0.0
    assert 'Observar' in r['peso_motivo']


def test_prioridad_sin_precios_no_se_dimensiona():
    vol, corr = ps.riesgo(_precios({'X': 25.0}))
    r = ps.pesos_de_ideas(_lista(('Y', 'PRIORIDAD', 90)), vol, corr).iloc[0]
    assert r['peso_objetivo_pct'] is None or r['peso_objetivo_pct'] != r['peso_objetivo_pct']


# ── Posiciones que ya se tienen ─────────────────────────────────────────────

def test_el_ejemplo_del_usuario_un_15_por_ciento():
    """«Si tiene un 15 %, que le diga deberías tener un 4 %»: con el techo al doble.
    Desde que la posición completa es del 10 %, un 15 % cabe; un 25 % no."""
    assert ps.peso_de_posicion(15.0, 'PRIORIDAD', 34.0)['accion'] == 'MANTENER'
    r = ps.peso_de_posicion(25.0, 'PRIORIDAD', 34.0)
    assert r['accion'] == 'REDUCIR'
    assert (r['objetivo'], r['techo']) == (9.0, 18.0)
    assert 'recorta hasta 18 %' in r['motivo']


def test_entre_objetivo_y_techo_se_deja_correr():
    assert ps.peso_de_posicion(15.0, 'PRIORIDAD', 30.0)['accion'] == 'MANTENER'


def test_prioridad_por_debajo_puede_subir():
    r = ps.peso_de_posicion(2.0, 'PRIORIDAD', 30.0)
    assert r['accion'] == 'AÑADIR' and 'hasta 10 %' in r['motivo']


@pytest.mark.parametrize('grupo,texto', [('OBSERVAR', 'Observar'), ('', 'no está en la lista')])
def test_lo_que_no_es_prioridad_no_se_añade(grupo, texto):
    r = ps.peso_de_posicion(2.0, grupo, 30.0)
    assert r['accion'] == 'MANTENER' and texto in r['motivo'] and r['objetivo'] is None
    assert ps.peso_de_posicion(12.0, grupo, 30.0)['accion'] == 'REDUCIR'


def test_varias_del_mismo_ciclo_avisan_con_el_tope_de_su_riesgo():
    """Dos de chips (4,5 % completas) juntas no deberían pasar del 9 %, no del 20 %."""
    vol, corr = ps.riesgo(_precios({'AMAT': 64.0, 'LRCX': 64.0, 'KO': 19.0}, parecidas=('AMAT', 'LRCX')))
    avisos = ps.aviso_de_ciclos({'AMAT': 6.0, 'LRCX': 5.0, 'KO': 20.0}, corr, vol)
    assert len(avisos) == 1
    assert 'AMAT y LRCX' in avisos[0] and '11 %' in avisos[0] and 'del 9 %' in avisos[0]
    assert 'más baratas' not in avisos[0]          # son dos: no sobra ninguna
    assert ps.aviso_de_ciclos({'AMAT': 4.5, 'LRCX': 4.5}, corr, vol) == []


def test_tres_del_mismo_ciclo_dicen_cuales_sobran():
    vol, corr = ps.riesgo(_precios({'AMAT': 64.0, 'LRCX': 64.0, 'KLAC': 64.0}, parecidas=('AMAT', 'LRCX', 'KLAC')))
    avisos = ps.aviso_de_ciclos({'AMAT': 4.0, 'LRCX': 4.0, 'KLAC': 4.0}, corr, vol)
    assert 'Quédate con las 2 más baratas' in avisos[0]


def test_como_mucho_dos_por_tema():
    """3-dic-2026: ADBE, PAYX y ADSK, las tres «Software - Application». Entran las dos
    de mejor nota; la tercera se queda sin dinero nuevo y la fila dice por qué."""
    import pandas as pd
    from position_sizer import pesos_de_ideas
    lista = pd.DataFrame([{'ticker': t, 'value_grupo': 'PRIORIDAD', 'value_score': n, 'industry': 'Software - Application'}
                          for t, n in (('ADBE', 98.2), ('PAYX', 92.5), ('ADSK', 90.3))])
    vol = pd.Series({'ADBE': 30.0, 'PAYX': 30.0, 'ADSK': 30.0})
    corr = pd.DataFrame(0.1, index=vol.index, columns=vol.index)
    r = pesos_de_ideas(lista, vol, corr).set_index('ticker')
    assert r.loc['ADBE', 'peso_objetivo_pct'] > 0 and r.loc['PAYX', 'peso_objetivo_pct'] > 0
    assert r.loc['ADSK', 'peso_objetivo_pct'] == 0
    assert 'mismo tipo de negocio (Software - Application), ADBE y PAYX' in r.loc['ADSK', 'peso_motivo']


def test_entre_todas_como_mucho_la_mitad():
    """31-dic-2026: ocho ideas al 9 % serían un 72 %. Se recortan todas por igual, y la fila lo dice."""
    n = [f'T{k}' for k in range(8)]
    vol, corr = pd.Series(34.0, index=n), pd.DataFrame(0.1, index=n, columns=n)
    r = ps.pesos_de_ideas(_lista(*[(t, 'PRIORIDAD', 90 - k) for k, t in enumerate(n)], ('X', 'OBSERVAR', 50)), vol, corr).set_index('ticker')
    assert (r.loc[n, 'peso_objetivo_pct'] == 6.0).all() and r['peso_objetivo_pct'].sum() <= ps.TOPE_IDEAS_PCT
    assert 'sumarían un 72 %' in r.loc['T0', 'peso_motivo'] and 'queda en 6 %' in r.loc['T0', 'peso_motivo']
    pocas = ps.pesos_de_ideas(_lista(*[(t, 'PRIORIDAD', 90) for t in n[:5]]), vol, corr)
    assert (pocas['peso_objetivo_pct'] == 9.0).all() and not pocas['peso_motivo'].str.contains('sumarían').any()


def test_mi_cartera_sube_hasta_el_peso_publicado_y_el_tope_no_hace_vender():
    r = ps.peso_de_posicion(2.0, 'PRIORIDAD', 34.0, publicado=6.0)
    assert r['accion'] == 'AÑADIR' and 'hasta 6 %' in r['motivo']
    assert ps.peso_de_posicion(15.0, 'PRIORIDAD', 34.0, publicado=6.0)['accion'] == 'MANTENER'     # techo, 18
    r = ps.peso_de_posicion(2.0, 'PRIORIDAD', 34.0, publicado=0.0, motivo_publicado='Ya hay 2 del mismo tipo de negocio.')
    assert r['accion'] == 'MANTENER' and 'sin dinero nuevo. Ya hay 2' in r['motivo']


def test_la_portada_usa_el_mismo_tope():
    import re
    from pathlib import Path
    ts = (Path(__file__).parent.parent / 'frontend/src/lib/hoyEnAcciones.ts').read_text()
    assert float(re.search(r'TOPE_IDEAS_PCT = (\d+)', ts).group(1)) == ps.TOPE_IDEAS_PCT


def test_sin_precios_un_dia_conserva_su_peso_y_su_hueco(tmp_path, monkeypatch):
    """30-dic-2026: Yahoo no dio los precios de INTU, se quedó sin peso y ADSK se llevó un 7 % por un solo día."""
    import numpy as np
    n = ['INTU', 'PAYX', 'ADSK']
    lista = pd.DataFrame([{'ticker': t, 'value_grupo': 'PRIORIDAD', 'value_score': 90 - k, 'industry': 'Software - Application'}
                          for k, t in enumerate(n)])
    lista.to_csv(tmp_path / 'lista.csv', index=False)
    salida = tmp_path / 'pesos.csv'
    pd.DataFrame({'ticker': n, 'volatilidad_pct': [55.0, 30.0, 40.0]}).to_csv(salida, index=False)
    azar = np.random.default_rng(1)
    dias = pd.bdate_range('2026-01-01', periods=250)
    precios = pd.DataFrame(100 * np.exp(azar.normal(0, 0.02, (250, 3)).cumsum(0)), index=dias, columns=n)
    pedidos = []

    def baja(tickers, vuelve=False):
        pedidos.append(list(tickers))
        return precios[[t for t in tickers if t != 'INTU' or vuelve]]
    monkeypatch.setattr(ps, 'LISTA', tmp_path / 'lista.csv')
    monkeypatch.setattr(ps, 'SALIDA', salida)
    monkeypatch.setattr(ps, 'precios_diarios', baja)
    ps.main()
    r = pd.read_csv(salida).set_index('ticker')
    assert pedidos == [n, ['INTU']]
    assert r.loc['INTU', 'peso_objetivo_pct'] == 5.5 and 'riesgo de ayer' in r.loc['INTU', 'peso_motivo']
    assert r.loc['PAYX', 'peso_objetivo_pct'] > 0 and r.loc['ADSK', 'peso_objetivo_pct'] == 0
    monkeypatch.setattr(ps, 'precios_diarios', lambda t: baja(t, vuelve=len(t) == 1))      # al segundo intento llegan
    ps.main()
    r = pd.read_csv(salida).set_index('ticker')
    assert r.loc['INTU', 'volatilidad_pct'] != 55.0 and not r['peso_motivo'].str.contains('de ayer').any()
