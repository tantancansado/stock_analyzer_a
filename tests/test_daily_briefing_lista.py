#!/usr/bin/env python3
"""El briefing no contradice a la lista ni presume de una regla que ya no se usa.

11-nov-2026, el mensaje de Telegram: «Intuit... Mejor esperar a ver el
trimestre», «FICO... no hay prisa», «Brown & Brown vale para sumar en caídas» —
las tres en Prioridad, que es lo que la app da para comprar— y cerraba con «el
sistema acierta el 74 % a 180 días, +9 %, cifra definitiva»: señales de abril y
mayo con la regla anterior y Europa dentro. Solo EE. UU., 74,1 % y +11,2 %, con
el S&P en +10,1 % en las mismas fechas.
"""
import csv
import json
import os
import sys
from unittest.mock import patch

# Antes de cualquier patch.dict(sys.modules): lo que se importa dentro se borra al
# salir, y numpy no se deja cargar dos veces en el mismo proceso.
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import daily_briefing as db

DEL_11_NOV = [
    'Ojo: presenta resultados en 8 días. Mejor esperar a ver el trimestre.',
    'Los analistas le han recortado el beneficio un 12 %, así que no hay prisa.',
    'No es de las que doblan: vale para sumar en caídas, no para pegar un pelotazo.',
]

BUENO = ('<b>Hoy hay tres para comprar: Intuit, Brown &amp; Brown y FICO.</b>\n'
         'Intuit presenta resultados en 8 días y el consenso de beneficio ha bajado un 11 %.\n'
         'La tesis de XYZ se ha roto: sal, no esperes a que remonte.\n'
         'Observar: Otis y ResMed, a las que les falta crecer al 10 %.')


def _fila(**kw):
    base = {'ticker': 'INTU', 'company_name': 'Intuit', 'value_score': '100',
            'current_price': '300', 'entry_readiness': 'ESPERAR', 'value_grupo': 'PRIORIDAD',
            'relative_strength_6m': '-40', 'days_to_earnings': '8', 'value_dobla': 'False',
            'why_cheap': 'SENTIMIENTO',
            'value_avisos': 'el consenso de beneficio ha bajado un 11 % en 13 semanas'}
    return {**base, **kw}


def _hechos(tmp_path, filas, resumen=None):
    with (tmp_path / 'value_opportunities_filtered.csv').open('w', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=sorted({k for f in filas for k in f}))
        w.writeheader()
        w.writerows(filas)
    tracker = tmp_path / 'portfolio_tracker'
    tracker.mkdir(exist_ok=True)
    (tracker / 'summary.json').write_text(json.dumps(resumen or {}))
    mod = type(sys)('supabase_positions')
    mod.fetch_position_rows = lambda select, extra_filter='': []
    import new_value_alerts
    # Sin esto comparaba con el historial de verdad de docs/history.
    with patch.dict(sys.modules, {'supabase_positions': mod}), \
         patch.object(new_value_alerts, 'base_de_comparacion', lambda: None), \
         patch.object(db, 'TRACKER', tracker), patch.object(db, 'DOCS', tmp_path):
        return db.gather_facts()


class TestNoContradiceALaLista:
    def test_lo_del_11_nov_no_pasa(self):
        for frase in DEL_11_NOV:
            assert db.contradice_a_la_casa(frase), frase

    def test_un_briefing_normal_pasa(self):
        assert db.contradice_a_la_casa(BUENO) is None

    def test_si_los_dos_contradicen_se_manda_la_plantilla(self, tmp_path):
        hechos = _hechos(tmp_path, [_fila(company_name='Brown & Brown', ticker='BRO')])
        with patch.object(db, '_con_claude', return_value=DEL_11_NOV[0]), \
             patch.object(db, '_con_groq', return_value=DEL_11_NOV[2]):
            texto = db.build_message(hechos)
        assert texto.startswith('<b>Prioridad hoy:</b> Brown &amp; Brown')
        assert db.contradice_a_la_casa(texto) is None

    def test_si_groq_lo_hace_bien_va_lo_de_groq(self, tmp_path):
        hechos = _hechos(tmp_path, [_fila(), _fila(ticker='OTIS', company_name='Otis', value_grupo='OBSERVAR',
                                               value_falta='ventas anuales +3,5 %, le falta crecer al 10 %')])
        with patch.object(db, '_con_claude', return_value=DEL_11_NOV[1]), \
             patch.object(db, '_con_groq', return_value=BUENO):
            assert db.build_message(hechos) == BUENO

    def test_sin_ninguno_no_se_manda_nada(self, tmp_path):
        hechos = _hechos(tmp_path, [_fila()])
        with patch.object(db, '_con_claude', return_value=None), \
             patch.object(db, '_con_groq', return_value=None):
            assert db.build_message(hechos) is None


class TestLoQueNoSeLePasa:
    """Lo que la IA convertía en consejo: el timing («mejor esperar»), un «no
    puede doblar» («para sumar en caídas») y unos resultados a 77 días."""

    def test_en_value_us_no_van_el_timing_ni_lo_que_no_es(self, tmp_path):
        fichas = {f['ticker']: f for f in _hechos(tmp_path, [
            _fila(),
            _fila(ticker='FICO', days_to_earnings='77'),
            _fila(ticker='DOBLQ', value_dobla='True'),
        ])['comprables']}
        for f in fichas.values():
            assert 'timing' not in f and 'rs_6m' not in f
        assert fichas['INTU']['dias_a_resultados'] == 8
        assert 'dias_a_resultados' not in fichas['FICO']
        assert 'puede_doblar' not in fichas['INTU']
        assert fichas['DOBLQ']['puede_doblar'] is True


class TestVigilarDiceCuantasHay:
    """12-nov: «para vigilar quedan» cinco, y en Observar había veinte."""

    def test_los_hechos_llevan_el_total_y_la_plantilla_lo_dice(self, tmp_path):
        filas = [_fila()] + [_fila(ticker=f'OBS{i}Q', company_name=f'Obs {i}', value_grupo='OBSERVAR',
                                   value_score=str(60 - i)) for i in range(8)]
        hechos = _hechos(tmp_path, filas)
        assert len(hechos['vigilar']) == db.MAX_VIGILAR
        assert hechos['vigilar_total'] == 8
        assert f'Observar ({db.MAX_VIGILAR} de 8):' in db._plantilla(hechos)

    def test_si_caben_todas_no_se_dice_de_cuantas(self, tmp_path):
        hechos = _hechos(tmp_path, [_fila(), _fila(ticker='OBS1Q', value_grupo='OBSERVAR')])
        assert 'Observar: ' in db._plantilla(hechos)


class TestRendimiento:
    RESUMEN_11_NOV = {
        'overall': {'180d': {'count': 39, 'win_rate': 74.4, 'avg_return': 9.26}},
        'value_grupos': {'PRIORIDAD': {'90d': {'count': 0}, '180d': {'count': 0}}},
    }

    def test_la_cifra_de_otra_regla_no_se_cuenta(self, tmp_path):
        hechos = _hechos(tmp_path, [_fila()], self.RESUMEN_11_NOV)
        assert 'rendimiento_prioridad' not in hechos
        assert '74.4' not in json.dumps(hechos)

    def test_con_medida_va_la_de_prioridad_y_contra_el_sp(self, tmp_path):
        resumen = {'value_grupos': {'PRIORIDAD': {
            '90d': {'count': 31, 'win_rate': 61.3, 'avg_return': 5.2, 'contra_sp500': 2.1},
            '180d': {'count': 4, 'win_rate': 75.0, 'avg_return': 12.0, 'contra_sp500': 6.0},
        }}}
        r = _hechos(tmp_path, [_fila()], resumen)['rendimiento_prioridad']
        assert r == {'horizonte': '90d', 'acierto_pct': 61.3, 'retorno_medio': 5.2,
                     'contra_sp500': 2.1, 'n': 31}


class TestLoPublicado:
    """docs/daily_briefing.json es público y el paso del briefing lee la cartera."""

    HECHOS = {'fecha': '2026-11-11', 'rotas_son_tuyas': True,
              'tesis_rotas': [{'ticker': 'ZZZQ', 'motivo': 'x', 'severidad': 'HIGH'}]}

    def test_con_tesis_rotas_tuyas_no_se_publican_ni_el_texto_ni_los_tickers(self):
        pub = json.dumps(db.publicable('La tesis de ZZZQ se ha roto: sal.', self.HECHOS))
        assert 'ZZZQ' not in pub
        assert json.loads(pub)['hechos']['tesis_rotas'] == 1

    def test_sin_ellas_se_publica_igual(self):
        hechos = {**self.HECHOS, 'tesis_rotas': []}
        assert db.publicable('texto', hechos) == {'fecha': '2026-11-11', 'texto': 'texto', 'hechos': hechos}

    def test_las_que_no_son_tuyas_son_señales_publicas(self):
        hechos = {**self.HECHOS, 'rotas_son_tuyas': False}
        assert db.publicable('texto', hechos)['texto'] == 'texto'


class TestElMercado:
    """El mensaje calló una caída del 15 % del Nasdaq (oct-nov 2026): comparaba el
    régimen con el de ayer, y el de ayer no se archivaba."""

    def _cierres(self, spy_final, qqq_final=None):
        spy_final = list(spy_final)
        qqq_final = list(qqq_final or spy_final)
        dias = pd.bdate_range('2025-09-01', periods=258 + len(spy_final))
        return pd.DataFrame({'SPY': [100.0] * 258 + spy_final, 'QQQ': [100.0] * 258 + qqq_final},
                            index=dias)

    def test_sale_el_dia_que_la_caida_llega_a_otro_tramo(self):
        from daily_briefing import mercado_hoy
        m = mercado_hoy(self._cierres([100.0, 91.9], [100.0, 84.9]))
        assert m['sp500_bajo_su_maximo_pct'] == 8.1 and m['nasdaq_bajo_su_maximo_pct'] == 15.1
        assert m['vuelve_cerca_de_maximos'] is False

    def test_en_el_mismo_tramo_no_se_repite(self):
        from daily_briefing import mercado_hoy
        assert mercado_hoy(self._cierres([93.0, 92.0])) is None
        assert mercado_hoy(self._cierres([93.0, 96.0, 93.0])) is None, 'rebotar y volver no es noticia'

    def test_tambien_el_dia_que_se_recupera(self):
        from daily_briefing import mercado_hoy
        m = mercado_hoy(self._cierres([94.0, 98.0]))
        assert m and m['vuelve_cerca_de_maximos'] is True

    def test_el_nasdaq_solo_no_decide(self):
        """Con tramos en los dos índices salía 55 días al año."""
        from daily_briefing import mercado_hoy
        assert mercado_hoy(self._cierres([99.0, 98.0], [100.0, 88.0])) is None

    def test_sin_precios_no_se_inventa(self):
        from daily_briefing import mercado_hoy
        assert mercado_hoy(pd.DataFrame({'SPY': [1.0], 'QQQ': [1.0]})) is None

    def test_el_prompt_no_deja_aconsejar_por_el_mercado(self):
        from daily_briefing import SYSTEM
        bloque = SYSTEM.split('5. El mercado', 1)[1].split('\n6.', 1)[0]
        assert 'se compra' in bloque and 'esperar' in bloque


class TestUnaCifraDeRecorrido:
    """23-nov: «Autodesk... el modelo le da hasta un 50,5 %» (su P/E) con la fila de
    la app en 26,6, y «Paychex entre 21 % y 42 %». Recibía cuatro recorridos y
    escogía; Brown & Brown y First Citizens salían con un quinto."""

    PAYX = dict(ticker='PAYX', company_name='Paychex', analyst_upside_pct='2.7',
                upside_triangulated_pct='21.3', target_price_pe_upside_pct='42.3',
                target_price_dcf_upside_pct='21.3', recorrido_propio_pct='31.8',
                proximity_to_52w_high='-12.0')

    def _ficha(self, tmp_path, **kw):
        return _hechos(tmp_path, [_fila(**{**self.PAYX, **kw})])['comprables'][0]

    def test_lleva_el_potencial_que_ensena_la_app_y_ningun_otro(self, tmp_path):
        f = self._ficha(tmp_path)
        assert f['potencial_pct'] == 21.3
        for cifra in ('42.3', '31.8', '2.7'):
            assert cifra not in json.dumps(f), cifra

    def test_sin_triangulado_va_el_de_los_analistas_como_en_la_fila(self, tmp_path):
        assert self._ficha(tmp_path, upside_triangulated_pct='')['potencial_pct'] == 2.7

    def test_la_que_puede_doblar_lleva_el_recorrido_que_lo_dice(self, tmp_path):
        f = self._ficha(tmp_path, value_dobla='True', recorrido_propio_pct='113.6')
        assert f['puede_doblar'] is True and f['recorrido_de_nuestros_modelos_pct'] == 113.6

    def test_un_modelo_propio_que_ve_caida_se_dice_sin_su_cifra(self, tmp_path):
        assert self._ficha(tmp_path, target_price_dcf_upside_pct='-12.4')['un_modelo_propio_ve_caida'] is True
        assert 'un_modelo_propio_ve_caida' not in self._ficha(tmp_path)

    def test_la_distancia_al_maximo_dice_lo_que_es(self, tmp_path):
        """«Viene de un -23,6 % por una guía floja»: era la distancia al máximo."""
        f = self._ficha(tmp_path)
        assert f['bajo_su_maximo_del_ultimo_anio_pct'] == -12.0 and 'del_maximo_pct' not in f


class TestCifrasQueNoEstan:
    HECHOS = {'comprables': [{'ticker': 'PAYX', 'potencial_pct': 21.3,
                              'avisos': 'sus ventas se frenan: +5,9 % el último trimestre'}],
              'mercado': {'sp500_bajo_su_maximo_pct': 11.5}}

    def test_lo_del_23_nov_no_pasa(self):
        assert db.cifra_que_no_esta('PAYX entre 21% y 42% según el modelo', self.HECHOS) == \
            '«42%» no está en los datos'
        assert db.cifra_que_no_esta('el modelo le da hasta un 50,5%', self.HECHOS)

    def test_quitarle_decimales_no_es_inventar(self):
        texto = 'Paychex, con un 21 % de recorrido, frena al +5,9 %; el S&P, un 11,5 % bajo su máximo.'
        assert db.cifra_que_no_esta(texto, self.HECHOS) is None

    def test_las_cuentas_propias_si(self):
        """27-oct: «acierta un 73,5 %... hay un 26 % de veces que falla»."""
        assert db.cifra_que_no_esta('falla un 26 % de las veces', {'acierto_pct': 73.5})

    def test_si_claude_se_inventa_una_cifra_va_lo_de_groq(self, tmp_path):
        hechos = _hechos(tmp_path, [_fila(**TestUnaCifraDeRecorrido.PAYX)])
        bueno = 'Paychex es comprable: le vemos un 21 % de recorrido.'
        with patch.object(db, '_con_claude', return_value='Paychex, entre un 21 % y un 42 %.'), \
             patch.object(db, '_con_groq', return_value=bueno):
            assert db.build_message(hechos) == bueno


class TestLoQueLesFalta:
    """24-nov-2026: «a la mayoría les falta acelerar ventas hasta el 10 %; a UBER y
    WTKWY además les falta historial de PER», con UBER creciendo un 18,3 %. Lo que
    les falta va agrupado por el código, no por la IA."""

    CONOCIDAS = {'crecer al 10 % en ventas', 'historia de PER con que compararla',
                 'que su PER baje más frente a su historia',
                 'el dato de ventas del último año', 'saber por qué ha caído',
                 'que los analistas le vean al menos un 5 % hasta su objetivo'}

    def test_cada_cosa_con_las_suyas(self, tmp_path):
        from value_bands import FALTA_ESTUDIO
        obs = dict(value_grupo='OBSERVAR')
        hechos = _hechos(tmp_path, [
            _fila(),
            _fila(ticker='PERQ', value_score='60', value_falta='sin historia de PER con que compararla', **obs),
            _fila(ticker='DOSQ', value_score='58', **obs,
                  value_falta='ventas anuales +3,5 %, le falta crecer al 10 % · sin historia de PER con que compararla'),
            _fila(ticker='VENQ', value_score='55', value_falta='ventas anuales +8,5 %, le falta crecer al 10 %', **obs),
            _fila(ticker='ESTQ', value_score='50', value_falta=FALTA_ESTUDIO, **obs),
        ])
        assert hechos['lo_que_les_falta'] == [
            {'falta': 'historia de PER con que compararla', 'tickers': ['PERQ', 'DOSQ']},
            {'falta': 'crecer al 10 % en ventas', 'tickers': ['DOSQ', 'VENQ']},
            {'falta': 'saber por qué ha caído', 'tickers': ['ESTQ']},
        ]
        assert all('que_le_falta' not in f for f in hechos['vigilar'] + hechos['comprables'])

    def test_reconoce_lo_que_escribe_la_nota(self):
        """Con los textos de verdad de value_bands, no con copias: si la nota cambia
        cómo lo dice, esto avisa en vez de dejarlo sin agrupar."""
        from value_bands import nota_value

        def fila(t, anual, z, **extra):
            return {'ticker': t, 'rev_growth_yoy': 8.0, 'ventas_anual_pct': anual, 'per_z': z,
                    'fcf_yield_pct': 4.0, 'upside_triangulated_pct': 25.0, 'upside_divergence': '', **extra}

        r = nota_value(pd.DataFrame([fila('A', 7.0, -2.0), fila('B', 14.0, -0.6), fila('C', 3.0, float('nan')),
                                     fila('D', 14.0, -0.6, per_norm=18.4, per_mediana_10a=22.1),
                                     fila('E', 22.5, -2.0, analyst_upside_pct=0.7)]))
        vigilar = [{'ticker': t, 'que_le_falta': f} for t, f in zip(r['ticker'], r['value_falta']) if f]
        assert len(vigilar) == 5
        grupos = {g['falta']: g['tickers'] for g in db.lo_que_les_falta(vigilar)}
        assert set(grupos) <= self.CONOCIDAS, set(grupos) - self.CONOCIDAS
        assert grupos['historia de PER con que compararla'] == ['C']
        assert grupos['que los analistas le vean al menos un 5 % hasta su objetivo'] == ['E']

    def test_lo_que_no_se_reconoce_va_tal_cual(self):
        assert db.lo_que_les_falta([{'ticker': 'RARQ', 'que_le_falta': 'algo nuevo'}]) == [
            {'falta': 'algo nuevo', 'tickers': ['RARQ']}]

    def test_el_10_que_dice_cuenta_como_dato(self, tmp_path):
        hechos = _hechos(tmp_path, [_fila(), _fila(ticker='VENQ', value_grupo='OBSERVAR',
                                                   value_falta='ventas anuales +8,5 %, le falta crecer al 10 %')])
        assert db.cifra_que_no_esta('A VENQ le falta crecer al 10 % en ventas.', hechos) is None

    def test_sin_observar_no_va(self, tmp_path):
        assert 'lo_que_les_falta' not in _hechos(tmp_path, [_fila()])

    def test_el_prompt_lo_usa(self):
        assert 'lo_que_les_falta' in db.SYSTEM and '"que_le_falta"' not in db.SYSTEM


class TestSalenDePrioridad:
    """24-nov-2026: «Hoy salen de la lista ADSK y FCNCA», y también salía SGSOY,
    que estaba en Observar. Lo que se cuenta es lo que deja Prioridad."""

    def test_el_prompt_pide_decir_de_prioridad(self):
        assert 'nunca «salen de la lista» a secas' in db.SYSTEM
        assert 'sale también de la lista' in db.SYSTEM


class TestPrioridadSinDineroNuevo:
    """3-dic-2026: el briefing decía «tres compras claras: Adobe, Paychex y Autodesk» con ADSK sin
    dinero nuevo (tope de dos por tema) mientras la portada la ponía en «mantener»."""

    def test_sin_peso_no_es_compra(self, tmp_path):
        (tmp_path / 'position_sizing.csv').write_text(
            'ticker,value_grupo,peso_objetivo_pct,peso_motivo\n'
            'ADBE,PRIORIDAD,7.0,Se mueve un 43 %\n'
            'PAYX,PRIORIDAD,9.5,Se mueve un 31 %\n'
            'ADSK,PRIORIDAD,0.0,"Ya hay 2 del mismo tipo de negocio (Software - Application), ADBE y PAYX"\n')
        filas = [_fila(ticker=t, company_name=t) for t in ('ADBE', 'PAYX', 'ADSK')]
        h = _hechos(tmp_path, filas)
        assert [c['ticker'] for c in h['comprables']] == ['ADBE', 'PAYX']
        assert {c['ticker']: c['peso_pct'] for c in h['comprables']} == {'ADBE': 7.0, 'PAYX': 9.5}
        assert h['prioridad_sin_dinero_nuevo'][0]['ticker'] == 'ADSK'
        assert 'mismo tipo de negocio' in h['prioridad_sin_dinero_nuevo'][0]['por_que']

    def test_sin_fichero_de_pesos_todo_prioridad_es_compra(self, tmp_path):
        h = _hechos(tmp_path, [_fila(ticker='ADBE')])
        assert [c['ticker'] for c in h['comprables']] == ['ADBE'] and 'prioridad_sin_dinero_nuevo' not in h


def test_vigilala_de_cerca_contradice_a_la_casa():
    """4-dic-2026, PAYX en Prioridad: «así que vigílala de cerca aunque el veredicto no cambia»."""
    assert db.contradice_a_la_casa('Paychex: así que vigílala de cerca aunque el veredicto no cambia.')
    assert db.contradice_a_la_casa('vigila de cerca a Paychex')
    assert db.contradice_a_la_casa('Paychex sigue siendo Prioridad sin motivo de venta.') is None


def test_el_resumen_de_la_causa_no_se_corta_a_media_frase():
    """MSFT, 8-dic-2026: cortado a 180 caracteres acababa en «por un informe de que l»
    y la IA puso otra causa."""
    from daily_briefing import _frases_enteras
    r = ('Según sus cuentas, el negocio sigue fuerte (resultado operativo +21%, BPA +32%, Azure +48%), '
         'pero la acción cayó con fuerza a comienzos de diciembre de 2026 por un informe de que los ingresos '
         'de OpenAI se estancaron cerca de 50.000 millones. ' + 'Otra frase que sobra. ' * 40)
    corto = _frases_enteras(r)
    assert 'OpenAI se estancaron cerca de 50.000 millones.' in corto
    assert corto.endswith('.') and len(corto) <= 450


def test_se_quitan_las_frases_de_que_no_hay_movimiento():
    from daily_briefing import sin_frases_de_nada
    t = ('<b>Compra hoy:</b> Autodesk y Microsoft.\n\nA BR le falta crecer. '
         'Sin novedades de tesis rotas ni movimientos en Prioridad respecto a ayer.')
    assert sin_frases_de_nada(t) == '<b>Compra hoy:</b> Autodesk y Microsoft.\n\nA BR le falta crecer.'


def test_la_cuenta_de_observar_tiene_que_cuadrar():
    from daily_briefing import cuenta_que_no_cuadra
    f = {'vigilar_total': 24}
    assert cuenta_que_no_cuadra('las cinco más baratas de las 23 que hay en Observar', f)
    assert cuenta_que_no_cuadra('las cinco más baratas de las 24 en Observar', f) is None


def test_la_cuenta_de_prioridad_tiene_que_cuadrar_tambien_en_letra():
    """23-dic: «cinco en Prioridad» con seis (ADSK, sin dinero nuevo, también lo es)."""
    from daily_briefing import cuenta_que_no_cuadra
    f = {'vigilar_total': 24, 'prioridad_total': 6}
    assert cuenta_que_no_cuadra('Hoy sí hay para comprar: cinco en Prioridad.', f)
    assert cuenta_que_no_cuadra('Hoy hay seis en Prioridad; cinco para comprar.', f) is None
    assert cuenta_que_no_cuadra('las cinco más baratas de las doce en Observar', f)
    assert cuenta_que_no_cuadra('Entran en Prioridad: INTU.', f) is None


def test_el_tope_es_por_tipo_de_negocio_no_por_sector():
    """24-dic, ADSK: el tope es por `industry`; MSFT, del mismo sector, sí tenía dinero."""
    assert db.contradice_a_la_casa('ADSK sin dinero nuevo: ya hay dos del mismo sector (INTU y PAYX).')
    assert db.contradice_a_la_casa('ADSK sin dinero nuevo: ya hay dos del mismo tipo de negocio.') is None
