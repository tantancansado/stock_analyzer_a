"""La nota de Value US: dos niveles, y dentro de cada uno lo barata que está.

Sustituye el 7-nov-2026 a una suma de más de 25 ajustes. Solo la combinación de
ventas anuales >=10 % y PER a más de 1σ bajo su media tuvo ventaja en los dos
periodos medidos. Los números están en value_bands.
"""
from pathlib import Path

import pandas as pd
import pytest

from value_bands import NOTA_OBSERVAR, NOTA_PRIORIDAD, PUNTOS_POR_BARATA, nota_value

RAIZ = Path(__file__).resolve().parent.parent


def _fila(t='X', anual=12.0, z=-1.5, fcf=4.0, tri=25.0, div='', trim=8.0, **extra):
    return {'ticker': t, 'rev_growth_yoy': trim, 'ventas_anual_pct': anual, 'per_z': z, 'fcf_yield_pct': fcf,
            'upside_triangulated_pct': tri, 'upside_divergence': div, **extra}


def _nota(*filas):
    return nota_value(pd.DataFrame(list(filas))).set_index('ticker')


def test_los_dos_grupos():
    r = _nota(_fila('P', 12.0, -1.5), _fila('CRECE_NO_BARATA', 12.0, -0.5), _fila('BARATA_NO_CRECE', 5.0, -2.5))
    assert r.loc['P', 'value_grupo'] == 'PRIORIDAD'
    assert r.loc['CRECE_NO_BARATA', 'value_grupo'] == 'OBSERVAR'
    assert r.loc['BARATA_NO_CRECE', 'value_grupo'] == 'OBSERVAR'


def test_el_trimestre_no_da_prioridad():
    """Un trimestre fuerte con el año flojo rindió -8,5 a 180 días en 2026."""
    r = _nota(_fila('SALTO', anual=1.7, z=-3.0, trim=17.4))
    assert r.loc['SALTO', 'value_grupo'] == 'OBSERVAR'


def test_un_trimestre_flojo_no_quita_la_prioridad_si_el_año_crece():
    """Trimestre <10 % con el año >=10 %: +5,8 a 180 días en 2026."""
    assert _nota(_fila('BSX', anual=19.9, z=-2.6, trim=1.4)).loc['BSX', 'value_grupo'] == 'PRIORIDAD'


@pytest.mark.parametrize('anual,grupo', [(9.99, 'OBSERVAR'), (10.0, 'PRIORIDAD')])
def test_el_corte_de_ventas_esta_en_diez(anual, grupo):
    assert _nota(_fila(anual=anual)).loc['X', 'value_grupo'] == grupo


@pytest.mark.parametrize('z,grupo', [(-1.0, 'OBSERVAR'), (-1.01, 'PRIORIDAD')])
def test_el_corte_de_per_esta_en_menos_uno(z, grupo):
    assert _nota(_fila(z=z)).loc['X', 'value_grupo'] == grupo


def test_ningun_grupo_pisa_al_otro():
    r = _nota(_fila('P', z=-1.01, fcf=-5.0), _fila('O', anual=9.0, z=-9.0, fcf=20.0))
    assert r.loc['P', 'value_score'] >= NOTA_PRIORIDAD
    assert NOTA_OBSERVAR <= r.loc['O', 'value_score'] <= NOTA_OBSERVAR + PUNTOS_POR_BARATA < NOTA_PRIORIDAD


def test_dentro_del_grupo_ordena_lo_barata():
    r = _nota(_fila('CARA', z=-1.1, fcf=1.0), _fila('BARATA', z=-2.8, fcf=7.0))
    assert r.loc['BARATA', 'value_score'] > r.loc['CARA', 'value_score']


def test_sin_historia_de_per_no_puede_ser_prioridad_pero_no_se_cae():
    """AMZN y UBER no tienen años de beneficio suficientes: lo que falta no se rellena."""
    r = _nota(_fila(z=float('nan'), fcf=4.0))
    assert r.loc['X', 'value_grupo'] == 'OBSERVAR'
    assert r.loc['X', 'value_score'] == NOTA_OBSERVAR + 10.0     # solo cuenta el FCF: 4/8 de 20
    assert 'sin historia de PER' in r.loc['X', 'value_falta']


def test_sin_historia_dice_el_per_de_hoy():
    """El usuario, con UBER: «cómo no vamos a tener eso». El PER se sabe; lo que falta es con qué compararlo."""
    f = _fila(z=float('nan'))
    f.update(per_norm=26.9, per_sin_dato_motivo='solo 20 meses de PER utilizable')
    assert _nota(f).loc['X', 'value_falta'] == 'PER 27 hoy, sin historia de PER con que compararla (solo 20 meses)'


def test_sin_historia_por_la_divisa_dice_por_que():
    """SAP, 12-dic-2026: «sin historia de PER» junto a un objetivo por P/E (de Yahoo)
    parecía una contradicción. La historia se omite a propósito por la divisa."""
    f = _fila(z=float('nan'))
    f.update(per_norm=31.2, per_sin_dato_motivo='cotiza y presenta cuentas en divisas distintas')
    assert _nota(f).loc['X', 'value_falta'] == ('PER 31 hoy, sin historia de PER con que compararla: '
                                                'cotiza y presenta cuentas en divisas distintas')


def test_con_historia_corta_dice_cuantos_años():
    """UBER, 46 meses: «de mediana en 10 años» sería mentira."""
    f = _fila(z=0.28)
    f.update(per_norm=27.2, per_mediana_10a=27.4, per_meses=46)
    assert _nota(f).loc['X', 'value_falta'] == ('PER 27 frente a 27 de mediana en 4 años: '
                                                'aún no está barata frente a su historia')


def test_sin_ventas_anuales_no_puede_ser_prioridad():
    r = _nota(_fila(anual=float('nan')))
    assert r.loc['X', 'value_grupo'] == 'OBSERVAR' and 'sin el dato de ventas anuales' in r.loc['X', 'value_falta']


def test_sin_ningun_dato_de_barata_queda_al_final_de_su_grupo():
    assert _nota(_fila(z=float('nan'), fcf=float('nan'))).loc['X', 'value_score'] == NOTA_OBSERVAR


def test_dice_que_le_falta():
    r = _nota(_fila('A', anual=7.0, z=-2.0), _fila('B', anual=14.0, z=-0.6), _fila('C', anual=3.0, z=0.5), _fila('P'))
    assert r.loc['A', 'value_falta'] == 'ventas anuales +7,0 %, le falta crecer al 10 %'
    assert r.loc['B', 'value_falta'] == 'PER a -0,60σ, le falta bajar de -1σ'
    assert ' · ' in r.loc['C', 'value_falta']
    assert r.loc['P', 'value_falta'] == ''


def test_el_fcf_no_cuenta_donde_no_es_caja_libre():
    r = _nota(_fila('BANCO', z=-1.5, fcf=20.0, fcf_es_caja_libre=False), _fila('OTRA', z=-1.5, fcf=20.0, fcf_es_caja_libre=True))
    assert r.loc['BANCO', 'value_score'] < r.loc['OTRA', 'value_score']


def test_el_fcf_no_cuenta_si_el_validador_no_se_fia():
    """THC lideraba VALUE con 79 puntos y el validador decía «FCF no fiable»."""
    r = _nota(_fila('THC', z=-1.5, fcf=20.0, oe_fcf_no_fiable=True), _fila('OTRA', z=-1.5, fcf=20.0, oe_fcf_no_fiable=False))
    assert r.loc['THC', 'value_score'] < r.loc['OTRA', 'value_score']


def test_un_fcf_negativo_no_suma():
    assert _nota(_fila(z=float('nan'), fcf=-3.0)).loc['X', 'value_score'] == NOTA_OBSERVAR


@pytest.mark.parametrize('extra', [
    {'tri': 5.0}, {'tri': float('nan')}, {'div': 'ALTA'}, {'trim': -0.4}, {'trim': float('nan')}, {'anual': -15.8}])
def test_fuera_de_la_puerta_nota_cero_y_sin_grupo(extra):
    r = _nota(_fila(**extra))
    assert r.loc['X', 'value_score'] == 0.0 and r.loc['X', 'value_grupo'] == '' and r.loc['X', 'value_falta'] == ''


def test_no_muta_la_entrada():
    df = pd.DataFrame([_fila()])
    nota_value(df)
    assert 'value_score' not in df.columns


def test_el_integrador_no_vuelve_a_sumar_a_la_nota():
    """Tras nota_value solo pueden quedar los vetos: nada de `+=` otra vez."""
    src = (RAIZ / 'super_score_integrator.py').read_text()
    assert "df['value_score'] +=" not in src and "'value_score'] -=" not in src


def test_el_tracker_no_vuelve_a_filtrar_por_nota():
    assert '_score.between(' not in (RAIZ / 'portfolio_tracker.py').read_text()


def test_el_detector_no_compara_con_la_escala_vieja():
    import score_drift_detector as sd
    hoy = {'A': pd.Series({'ticker': 'A', 'value_score': 85.0})}
    ayer = {'A': pd.Series({'ticker': 'A', 'value_score': 40.0})}
    assert sd._drift_alerts(hoy, ayer, False) == []
    assert len(sd._drift_alerts(hoy, ayer, True)) == 1


class TestLaListaCumpleSuRegla:
    """coherence_check vigila cada día que lo publicado sea lo que la regla dice."""

    def _fila(self, **extra):
        return {'ticker': 'X', 'value_grupo': 'PRIORIDAD', 'value_score': 90.0, 'ventas_anual_pct': 14.0, 'per_z': -2.0,
                'rev_growth_yoy': 8.0, 'upside_triangulated_pct': 30.0, 'upside_divergence': '', 'analyst_upside_pct': 12.0, **extra}

    def _malos(self, **extra):
        import coherence_check as cc
        return cc.value_us_incumple_su_regla([self._fila(**extra)])

    def test_una_fila_correcta_no_da_aviso(self):
        assert self._malos() == []
        assert self._malos(value_grupo='OBSERVAR', value_score=50.0, per_z=-0.5) == []

    def test_lista_anterior_a_los_grupos_no_da_aviso(self):
        import coherence_check as cc
        assert cc.value_us_incumple_su_regla([{'ticker': 'X', 'value_score': 50.0}]) == []

    @pytest.mark.parametrize('extra,texto', [
        ({'value_grupo': 'OBSERVAR', 'value_score': 50.0}, 'grupo'),       # cumple y no sale como prioridad
        ({'per_z': -0.5}, 'grupo'),                                        # prioridad sin cumplir
        ({'value_score': 50.0}, 'nota'),                                   # nota fuera de su tramo
        ({'rev_growth_yoy': -3.0}, 'puerta'),                              # ventas cayendo
        ({'upside_triangulated_pct': 4.0}, 'puerta'),                      # no barata
        ({'analyst_upside_pct': -5.0}, 'descarte'),                        # veto
    ])
    def test_lo_que_no_cuadra_se_dice(self, extra, texto):
        assert any(texto in m for m in self._malos(**extra))

    def test_sin_bandas_avisa(self):
        import coherence_check as cc
        filas = [self._fila(per_z=None) for _ in range(4)]
        assert cc.value_us_sin_historia_de_per(filas)
        assert not cc.value_us_sin_historia_de_per([self._fila()])

    def test_lo_publicado_sale_de_la_lista_y_con_la_misma_nota(self):
        import coherence_check as cc
        lista = [self._fila()]
        assert cc.filtrada_no_sale_de_la_lista(lista, [self._fila()]) == []
        assert cc.filtrada_no_sale_de_la_lista(lista, [self._fila(ticker='Y')])
        assert cc.filtrada_no_sale_de_la_lista(lista, [self._fila(value_score=85.0)])


def test_el_modelo_ml_no_usa_la_nota():
    """Se entrena con la nota vieja y se predice con la de grupos: no son comparables."""
    import ml_win_predictor as ml
    assert not [c for c in ml.FEATURE_COLS if 'score' in c]
    df = pd.DataFrame({'analyst_upside_pct': [20.0], 'risk_reward_ratio': [2.5], 'fcf_yield_pct': [4.0],
                       'sector': ['Technology'], 'market_regime': ['CONFIRMED_UPTREND'], 'value_score': [85.0]})
    salida = ml._build_features(df, fit=False)
    assert set(ml.FEATURE_COLS) <= set(salida.columns)


class TestDerivaDeTesis:
    """Una bajada de nota no es una tesis rota: la nota mide lo barata que está, y baja
    cuando el precio sube. Y el margen solo se compara si los dos son de 12 meses."""

    def _montar(self, tmp_path, monkeypatch, hoy, antes):
        import cerebro
        (tmp_path / 'history' / '2026-10-01').mkdir(parents=True)
        pd.DataFrame([hoy]).to_csv(tmp_path / 'value_opportunities.csv', index=False)
        pd.DataFrame([antes]).to_csv(tmp_path / 'history' / '2026-10-01' / 'value_opportunities.csv', index=False)
        monkeypatch.setattr(cerebro, 'DOCS', tmp_path)
        monkeypatch.setattr(cerebro, 'TODAY', '2026-11-07')
        monkeypatch.setattr(cerebro, 'ai', lambda *a, **k: None)
        cerebro._reset_csv_cache()
        return cerebro.scan_thesis_drift()

    @staticmethod
    def _fila(score, margen, base='12m'):
        return {'ticker': 'X', 'company_name': 'X', 'sector': 'Tech', 'value_score': score, 'fcf_yield_pct': 5.0,
                'analyst_upside_pct': 20.0, 'piotroski_score': 7,
                'health_details': str({'operating_margin_pct': margen, 'operating_margin_base': base, 'roe_pct': 20.0, 'debt_to_equity': 0.5})}

    def _flags(self, r):
        return [f for d in r.get('drifts', []) for f in d['drift_flags']]

    def test_una_bajada_de_nota_no_es_deriva(self, tmp_path, monkeypatch):
        r = self._montar(tmp_path, monkeypatch, self._fila(45.0, 30.0), self._fila(90.0, 30.0))
        assert not any('Score' in f for f in self._flags(r))

    def test_una_caida_de_margen_de_12_meses_si(self, tmp_path, monkeypatch):
        r = self._montar(tmp_path, monkeypatch, self._fila(50.0, 20.0), self._fila(50.0, 30.0))
        assert any('Margen' in f for f in self._flags(r))

    def test_el_margen_de_un_trimestre_no_se_compara(self, tmp_path, monkeypatch):
        """BR, 6-nov-2026: de 24,6 % a 10,4 % solo por ser su primer trimestre fiscal."""
        r = self._montar(tmp_path, monkeypatch, self._fila(50.0, 10.4), self._fila(50.0, 24.6, 'yahoo'))
        assert not any('Margen' in f for f in self._flags(r))


class TestPorQueCaeSeInvestigaEnPrioridad:
    def _candidatos(self, tmp_path, filas):
        import enrich_why_cheap as ew
        csv = tmp_path / 'value_opportunities.csv'
        pd.DataFrame(filas).to_csv(csv, index=False)
        return ew._candidatos(csv)['ticker'].tolist()

    def test_prioridad_entra_aunque_apenas_haya_caido(self, tmp_path):
        """BRO, 6-nov-2026: prioridad con -9,9 % desde máximos y nadie miraba por qué."""
        assert self._candidatos(tmp_path, [{'ticker': 'BRO', 'proximity_to_52w_high': -9.9, 'value_score': 90.0, 'value_grupo': 'PRIORIDAD'}]) == ['BRO']

    def test_observar_sigue_la_regla_de_siempre(self, tmp_path):
        filas = [{'ticker': 'POCO', 'proximity_to_52w_high': -5.0, 'value_score': 55.0, 'value_grupo': 'OBSERVAR'},
                 {'ticker': 'MUCHO', 'proximity_to_52w_high': -40.0, 'value_score': 45.0, 'value_grupo': 'OBSERVAR'}]
        assert self._candidatos(tmp_path, filas) == ['MUCHO']


# ── Avisos ────────────────────────────────────────────────────────────────────

def _prioridad_con(**extra):
    fila = {'upside_triangulated_pct': 30.0, 'upside_divergence': '', 'rev_growth_yoy': 15.0,
            'ventas_anual_pct': 15.0, 'per_z': -2.0, 'fcf_yield_pct': 5.0}
    fila.update(extra)
    return nota_value(pd.DataFrame([fila])).iloc[0]


def test_sin_frenazo_ni_recorte_no_hay_aviso():
    f = _prioridad_con()
    assert f.value_grupo == 'PRIORIDAD' and f.value_avisos == ''


def test_el_frenazo_se_avisa_y_no_cambia_ni_grupo_ni_nota():
    # BSX, nov-2026: +19,9 en el ejercicio de 2025, +1,4 en el último trimestre.
    base = _prioridad_con()
    f = _prioridad_con(ventas_anual_pct=19.9, rev_growth_yoy=1.4)
    assert f.value_grupo == 'PRIORIDAD'
    assert f.value_score == base.value_score
    assert 'sus ventas se frenan: +1,4 % el último trimestre frente a +19,9 % el último año' in f.value_avisos


def test_el_recorte_de_consenso_se_avisa():
    # INTU, nov-2026: -11 % en 13 semanas, confirmado con Yahoo.
    assert ('los analistas le han bajado un 11 % el beneficio esperado en tres meses'
            in _prioridad_con(revision_13s_pct=-11.0).value_avisos)
    assert _prioridad_con(revision_13s_pct=-3.0).value_avisos == ''


def test_sin_dato_no_se_inventa_un_aviso():
    assert _prioridad_con(revision_13s_pct=float('nan'), rev_growth_yoy=float('nan')).value_avisos == ''


def test_fuera_de_prioridad_no_hay_avisos():
    assert _prioridad_con(per_z=-0.2, revision_13s_pct=-11.0).value_avisos == ''


def test_lo_que_le_falta_no_se_contradice_al_redondear():
    # RMD salía «ventas anuales +10 %, le falta crecer al 10 %» con un 9,6.
    f = _prioridad_con(ventas_anual_pct=9.6)
    assert '+9,6 %, le falta crecer al 10 %' in f.value_falta
    f = _prioridad_con(per_z=-0.96)
    assert 'PER a -0,96σ, le falta bajar de -1σ' in f.value_falta


def test_con_el_per_y_su_historia_lo_dice_en_numeros_y_sin_sigmas():
    # 12-nov: «PER a -0,57σ, le falta bajar de -1σ» no se entiende sin saber la regla.
    f = _prioridad_con(per_z=-0.57, per_norm=18.4, per_mediana_10a=22.1)
    assert f.value_falta == 'PER 18 frente a 22 de mediana en 10 años: aún no está barata frente a su historia'



# ── Las que pueden doblar (8-nov-2026, ver value_bands.puede_doblar) ─────────

def _dobla(t='D', dcf=120.0, pe=110.0, tendencia=-5.0, **extra):
    base = dict(anual=4.0, z=-0.3, target_price_dcf_upside_pct=dcf, target_price_pe_upside_pct=pe,
                bpa_sobre_tendencia_pct=tendencia)
    base.update(extra)
    return _fila(t, **base)


def test_puede_doblar_con_el_beneficio_sano_es_prioridad():
    """Sin crecer al 10 % ni PER bajo su media: le basta con que nuestros modelos le
    vean el doble con el beneficio en su tendencia (+23,5 y +21,6 a 12 meses)."""
    r = _nota(_dobla())
    assert r.loc['D', 'value_grupo'] == 'PRIORIDAD'
    assert bool(r.loc['D', 'value_dobla']) is True
    assert r.loc['D', 'value_falta'] == ''
    assert r.loc['D', 'recorrido_propio_pct'] == 115.0


def test_con_el_beneficio_de_pico_se_veta():
    """BPA más de un 50 % sobre su tendencia: el PER engaña (OXY, NUE, COF)."""
    from value_bands import vetos_value
    df = pd.DataFrame([_dobla('PICO', tendencia=80.0), _dobla('SANA', tendencia=37.0)])
    assert vetos_value(df).tolist() == [True, False]
    assert not _nota(_dobla('PICO', tendencia=80.0)).loc['PICO', 'value_dobla']


def test_el_pico_se_veta_tambien_sin_poder_doblar():
    """10-nov-2026: PGR en PRIORIDAD con el BPA un 98 % sobre su tendencia y +73 % de
    recorrido. Medido en toda la puerta: -6,9 y -11,9 a 12 meses."""
    from value_bands import vetos_value
    pgr = _fila('PGR', anual=15.8, z=-1.3, target_price_pe_upside_pct=73.3,
                bpa_sobre_tendencia_pct=98.0)
    sana = _fila('SANA', anual=15.8, z=-1.3, target_price_pe_upside_pct=73.3,
                 bpa_sobre_tendencia_pct=-3.6)
    assert vetos_value(pd.DataFrame([pgr, sana])).tolist() == [True, False]


def test_sin_tendencia_del_beneficio_no_se_presume_sana():
    """CHTR no tenía tendencia y perdió -14: sin el dato, ni sube ni se veta."""
    from value_bands import vetos_value
    df = pd.DataFrame([_dobla('X', tendencia=float('nan'))])
    assert _nota(*df.to_dict('records')).loc['X', 'value_grupo'] == 'OBSERVAR'
    assert not vetos_value(df).iloc[0]


@pytest.mark.parametrize('dcf,pe,esperado', [
    (120.0, 110.0, 115.0),          # mediana de los dos
    (130.0, None, 130.0),           # el que haya
    (150.0, -20.0, None),           # se contradicen: no estima nada
    (250.0, 110.0, 180.0),          # misma divisa: muy barata, no delira (17-dic-2026)
])
def test_recorrido_propio_sin_el_analista(dcf, pe, esperado):
    from value_bands import recorrido_propio
    v = recorrido_propio(pd.DataFrame([{'target_price_dcf_upside_pct': dcf, 'target_price_pe_upside_pct': pe}])).iloc[0]
    assert (v != v) if esperado is None else v == esperado


def test_recorrido_propio_con_la_divisa_distinta_descarta_el_que_delira():
    from value_bands import recorrido_propio
    v = recorrido_propio(pd.DataFrame([{'target_price_dcf_upside_pct': 250.0, 'target_price_pe_upside_pct': 110.0,
                                        'price_currency': 'USD', 'financial_currency': 'SEK'}])).iloc[0]
    assert v != v


def test_por_debajo_de_doblar_no_cambia_nada():
    r = _nota(_dobla('C', dcf=90.0, pe=95.0))
    assert r.loc['C', 'value_grupo'] == 'OBSERVAR'
    assert not r.loc['C', 'value_dobla']


def test_fuera_de_la_puerta_no_dobla():
    """Gartner, 8-nov: +109 % y ventas del trimestre en -1,3 %. Con ventas cayendo,
    las que podían doblar no se sostuvieron (-11 a 6 meses en 2024-26)."""
    r = _nota(_dobla('IT', trim=-1.3))
    assert r.loc['IT', 'value_grupo'] == ''
    assert not r.loc['IT', 'value_dobla']


class TestSinEstudioNoHayPrioridad:
    """11-nov-2026: INTU estaba en PRIORIDAD sin que la búsqueda de noticias trajera
    nada desde septiembre. Lo que no se ha estudiado no se propone comprar."""

    def _lista(self):
        return pd.DataFrame([
            {'ticker': 'INTU', 'value_grupo': 'PRIORIDAD', 'value_score': 95.3, 'value_falta': '', 'why_cheap': float('nan')},
            {'ticker': 'BSX', 'value_grupo': 'PRIORIDAD', 'value_score': 88.0, 'value_falta': '', 'why_cheap': 'SIN_DATOS'},
            {'ticker': 'BRO', 'value_grupo': 'PRIORIDAD', 'value_score': 90.0, 'value_falta': '', 'why_cheap': 'CICLICO'},
            {'ticker': 'MKC', 'value_grupo': 'OBSERVAR', 'value_score': 50.0, 'value_falta': 'x', 'why_cheap': float('nan')},
        ])

    def test_sin_causa_estudiada_baja_a_observar(self):
        from value_bands import sin_estudio_a_observar, FALTA_ESTUDIO, NOTA_OBSERVAR, PUNTOS_POR_BARATA
        df, bajadas = sin_estudio_a_observar(self._lista())
        assert bajadas == ['INTU', 'BSX']
        f = df.set_index('ticker')
        assert f.loc['INTU', 'value_grupo'] == 'OBSERVAR' and f.loc['INTU', 'value_falta'] == FALTA_ESTUDIO
        assert NOTA_OBSERVAR <= f.loc['INTU', 'value_score'] <= NOTA_OBSERVAR + PUNTOS_POR_BARATA
        assert f.loc['BRO', 'value_grupo'] == 'PRIORIDAD', 'con la causa estudiada sigue'
        assert f.loc['MKC', 'value_score'] == 50.0, 'a lo que ya era OBSERVAR no se le toca'

    def test_aplicarlo_dos_veces_no_resta_dos_veces(self):
        from value_bands import sin_estudio_a_observar
        una, _ = sin_estudio_a_observar(self._lista())
        dos, bajadas = sin_estudio_a_observar(una)
        assert bajadas == [] and dos['value_score'].tolist() == una['value_score'].tolist()

    def test_la_coherencia_lo_da_por_bueno(self):
        import coherence_check as cc
        from value_bands import FALTA_ESTUDIO
        fila = TestLaListaCumpleSuRegla()._fila(value_grupo='OBSERVAR', value_score=50.0, value_falta=FALTA_ESTUDIO)
        assert cc.value_us_incumple_su_regla([fila]) == []
        # Sin ese motivo, una PRIORIDAD publicada en OBSERVAR sigue siendo una avería.
        fila['value_falta'] = ''
        assert cc.value_us_incumple_su_regla([fila]) != []


class TestSeMantieneHastaQueHayaMotivoDeVenta:
    """El usuario (1-dic-2026): «me preocupa que entren a Prioridad y salgan a los dos
    días». ADSK cambió de grupo cuatro veces con el PER entre -0,91 y -1,06σ. Se entra
    a -1σ y se sale a -0,75σ, en la lista igual que en la venta."""

    def _uno(self, ayer=('X',), veredictos=None, **kw):
        return nota_value(pd.DataFrame([_fila(**kw)]), set(ayer), veredictos or {}).set_index('ticker').loc['X']

    def test_la_de_ayer_con_el_per_entre_menos_uno_y_menos_075_se_queda(self):
        r = self._uno(z=-0.91)
        assert r['value_grupo'] == 'PRIORIDAD' and bool(r['value_mantiene'])
        assert NOTA_PRIORIDAD <= r['value_score'] and r['value_falta'] == ''

    def test_con_el_per_por_encima_de_menos_075_sale(self):
        r = self._uno(z=-0.6)
        assert r['value_grupo'] == 'OBSERVAR' and not r['value_mantiene']

    def test_con_las_ventas_bajo_el_10_sale(self):
        assert self._uno(z=-0.9, anual=8.0)['value_grupo'] == 'OBSERVAR'

    def test_con_deterioro_sale(self):
        assert self._uno(z=-0.9, veredictos={'X': 'DETERIORO'})['value_grupo'] == 'OBSERVAR'

    def test_sin_haber_sido_prioridad_no_entra_por_aqui(self):
        assert self._uno(ayer=(), z=-0.9)['value_grupo'] == 'OBSERVAR'

    def test_fuera_de_la_puerta_no_se_mantiene(self):
        assert self._uno(z=-0.9, tri=4.0)['value_grupo'] == ''

    def test_la_que_cumple_la_entrada_no_cuenta_como_mantenida(self):
        r = self._uno(z=-1.5)
        assert r['value_grupo'] == 'PRIORIDAD' and not r['value_mantiene']

    def test_el_estado_de_ayer_sale_de_value_estado_y_why_cheap(self, tmp_path):
        import json
        from value_bands import estado_de_ayer
        (tmp_path / 'value_estado.csv').write_text('ticker,value_grupo\nadsk,PRIORIDAD\nUBER,OBSERVAR\n')
        (tmp_path / 'why_cheap_cache.json').write_text(json.dumps({'bsx': {'veredicto': 'DETERIORO'}}))
        assert estado_de_ayer(tmp_path) == ({'ADSK'}, {'BSX': 'DETERIORO'})
        assert estado_de_ayer(tmp_path / 'no_hay') == (set(), {})

    def test_coherence_check_la_da_por_buena_solo_sin_motivo_de_venta(self):
        import coherence_check as cc
        fila = {'ticker': 'X', 'value_grupo': 'PRIORIDAD', 'value_score': 90.0, 'ventas_anual_pct': 14.0,
                'rev_growth_yoy': 8.0, 'upside_triangulated_pct': 30.0, 'upside_divergence': '',
                'analyst_upside_pct': 12.0, 'value_mantiene': 'True'}
        assert cc.value_us_incumple_su_regla([{**fila, 'per_z': -0.9}]) == []
        assert cc.value_us_incumple_su_regla([{**fila, 'per_z': -0.6}]) != []
        assert cc.value_us_incumple_su_regla([{**fila, 'per_z': -0.9, 'why_cheap': 'DETERIORO'}]) != []


class TestMargenConLosAnalistasParaEntrar:
    """3-dic-2026, decisión del usuario. Con el objetivo de los analistas bajo el precio
    se vende, así que entrar con él pegado era comprar para vender: BRO entró el 1-dic
    con +0,7 % y salió el 2-dic; PAYX entró con +0,4 % y salió a los 7 días. Para
    entrar se pide un 5 %; para salir, que baje de 0, como con el PER (-1σ y -0,75σ)."""

    def _uno(self, ayer=(), **kw):
        return nota_value(pd.DataFrame([_fila(**kw)]), set(ayer), {}).set_index('ticker').loc['X']

    def test_bro_el_1_dic_no_habria_entrado(self):
        r = self._uno(anual=22.5, z=-1.98, analyst_upside_pct=0.7)
        assert r['value_grupo'] == 'OBSERVAR'
        assert r['value_falta'] == ('los analistas solo le ven un +0,7 % hasta su objetivo, y para entrar '
                                    'hace falta un 5 %')
        assert 'Prioridad' not in r['value_falta']          # la fila de Observar no puede decir los dos grupos

    @pytest.mark.parametrize('margen,grupo', [(4.99, 'OBSERVAR'), (5.0, 'PRIORIDAD')])
    def test_el_corte_esta_en_cinco(self, margen, grupo):
        assert self._uno(analyst_upside_pct=margen)['value_grupo'] == grupo

    def test_sin_analistas_no_se_pide(self):
        assert self._uno()['value_grupo'] == 'PRIORIDAD'

    def test_la_que_ya_era_prioridad_se_queda_mientras_no_baje_de_cero(self):
        """PAYX el 3-dic: Prioridad desde el 1-dic y el objetivo un 0,1 % sobre el precio."""
        r = self._uno(ayer=('X',), anual=16.5, z=-1.8, analyst_upside_pct=0.1)
        assert r['value_grupo'] == 'PRIORIDAD' and bool(r['value_mantiene']) and r['value_falta'] == ''

    def test_bajo_cero_sale_aunque_ya_fuera_prioridad(self):
        r = self._uno(ayer=('X',), analyst_upside_pct=-0.8)
        assert r['value_grupo'] != 'PRIORIDAD' and not r['value_mantiene']

    def test_tambien_vale_para_las_que_pueden_doblar(self):
        from value_bands import puede_doblar
        fila = _fila(anual=3.0, z=-0.5, tri=120.0, target_price_dcf_upside_pct=130.0,
                     target_price_pe_upside_pct=110.0, bpa_sobre_tendencia_pct=5.0)
        assert bool(puede_doblar(pd.DataFrame([fila]))[0].iloc[0])
        assert self._uno(**{**fila, 'analyst_upside_pct': 2.0})['value_grupo'] == 'OBSERVAR'
        assert self._uno(**{**fila, 'analyst_upside_pct': 30.0})['value_grupo'] == 'PRIORIDAD'

    def test_coherence_check_pide_el_margen_para_entrar_y_no_para_quedarse(self):
        import coherence_check as cc
        fila = {'ticker': 'X', 'value_grupo': 'PRIORIDAD', 'value_score': 90.0, 'ventas_anual_pct': 16.5,
                'per_z': -1.8, 'rev_growth_yoy': 6.0, 'upside_triangulated_pct': 18.0, 'upside_divergence': '',
                'analyst_upside_pct': 0.7}
        assert cc.value_us_incumple_su_regla([fila]) != []
        assert cc.value_us_incumple_su_regla([{**fila, 'value_grupo': 'OBSERVAR', 'value_score': 55.0}]) == []
        assert cc.value_us_incumple_su_regla([{**fila, 'value_mantiene': 'True'}]) == []


class TestAvisoDeDeuda:
    """3-dic-2026: deuda neta por encima de 2 veces el EBITDA salió peor dentro de Prioridad
    en las dos auditorías, sin estar probado. Se dice como aviso; no cambia grupo ni nota."""

    def _uno(self, **kw):
        return _nota(_fila(**kw)).loc['X']

    def test_con_mas_de_dos_veces_avisa_y_no_cambia_nada(self):
        con, sin = self._uno(deuda_neta_ebitda=3.3, sector='Technology'), self._uno(deuda_neta_ebitda=1.0, sector='Technology')
        assert con['value_avisos'] == 'deuda alta: debe 3,3 veces su EBITDA de un año'
        assert sin['value_avisos'] == ''
        assert con['value_grupo'] == sin['value_grupo'] == 'PRIORIDAD' and con['value_score'] == sin['value_score']

    def test_en_bancos_y_aseguradoras_no_se_avisa(self):
        assert self._uno(deuda_neta_ebitda=5.0, sector='Financial Services')['value_avisos'] == ''

    def test_sin_el_dato_no_se_avisa(self):
        assert self._uno()['value_avisos'] == ''


def test_deuda_del_ultimo_anio_publicado():
    from bandas_per import deuda_neta_ebitda
    td = {'financials_history': {'metrics': {'net_debt_ebitda': {'2024': 1.5, '2025': 3.25}}}}
    # El ejercicio 2025 (cierre en diciembre) se conoce a finales de febrero de 2026.
    assert deuda_neta_ebitda(td, 12, pd.Timestamp('2026-01-15')) == {'deuda_neta_ebitda': 1.5}
    assert deuda_neta_ebitda(td, 12, pd.Timestamp('2026-06-01')) == {'deuda_neta_ebitda': 3.25}
    assert deuda_neta_ebitda({}, 12, pd.Timestamp('2026-06-01')) == {}
