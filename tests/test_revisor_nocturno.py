#!/usr/bin/env python3
"""El revisor nocturno lee lo publicado y abre una incidencia por lo que no cuadra.

Tres cosas que no puede hacer: inventarse un problema (cada hallazgo cita el dato
literal), repetir uno ya abierto o descartado, y callarse si falla él mismo.
"""
import json
import os
import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import revisor_nocturno as rv

FECHAS = ('2026-11-09', '2026-11-10', '2026-11-11')


def _fund(**valores):
    return pd.DataFrame([{'ticker': t, **v} for t, v in valores.items()])


class TestDatosQueVanYVuelven:
    def test_gartner_del_10_de_noviembre(self):
        h = rv.vaivenes(_fund(IT={'rev_growth_yoy': -1.3}), _fund(IT={'rev_growth_yoy': -10.8}),
                        _fund(IT={'rev_growth_yoy': -1.3}), FECHAS)
        assert [x['clave'] for x in h] == ['vaiven:IT:rev_growth_yoy']
        assert '-10.8' in h[0]['por_que']

    def test_un_cambio_que_se_queda_no_es_un_vaiven(self):
        assert rv.vaivenes(_fund(IT={'rev_growth_yoy': -1.3}), _fund(IT={'rev_growth_yoy': 5.0}),
                           _fund(IT={'rev_growth_yoy': 5.0}), FECHAS) == []

    def test_en_los_crecimientos_hacen_falta_dos_puntos(self):
        assert rv.vaivenes(_fund(A={'rev_growth_yoy': 1.0}), _fund(A={'rev_growth_yoy': 2.5}),
                           _fund(A={'rev_growth_yoy': 1.0}), FECHAS) == []

    def test_fuera_de_eeuu_no_se_mira(self):
        assert rv.vaivenes(_fund(**{'RMS.PA': {'target_price_pe': 10}}),
                           _fund(**{'RMS.PA': {'target_price_pe': 20}}),
                           _fund(**{'RMS.PA': {'target_price_pe': 10}}), FECHAS) == []

    def test_una_prioridad_que_sale_y_vuelve(self):
        g = lambda grupo: _fund(ZZZQ={'value_grupo': grupo})
        h = rv.grupos_que_van_y_vuelven(g('PRIORIDAD'), g('OBSERVAR'), g('PRIORIDAD'), FECHAS)
        assert [x['clave'] for x in h] == ['vaiven:ZZZQ:value_grupo']


ENTRADA = json.dumps({'lista_value_us': [{'ticker': 'ZZZQ', 'rev_growth_yoy': 9.2,
                                          'why_cheap_resumen': 'le congelan el precio'}]},
                     ensure_ascii=False)


class TestNoPuedeInventarse:
    def test_sin_cita_literal_se_descarta(self):
        v, d = rv.verificar([{'ticker': 'ZZZQ', 'titulo': 'x', 'cita': '"rev_growth_yoy": 31.0'}],
                            ENTRADA, {'ZZZQ'})
        assert v == [] and 'la cita no está' in d[0]

    def test_la_cita_vale_aunque_cambien_espacios_y_comillas(self):
        v, _ = rv.verificar([{'ticker': 'zzzq', 'tipo': 'dato_imposible', 'titulo': 'x',
                              'cita': 'rev_growth_yoy:9.2'}], ENTRADA, {'ZZZQ'})
        assert v[0]['clave'] == 'dato_imposible:ZZZQ'

    def test_un_ticker_que_no_esta_en_lo_publicado_se_descarta(self):
        v, d = rv.verificar([{'ticker': 'DOBLQ', 'titulo': 'x', 'cita': 'le congelan el precio'}],
                            ENTRADA, {'ZZZQ'})
        assert v == [] and 'no es un ticker' in d[0]

    def test_un_tipo_inventado_pasa_a_otro(self):
        v, _ = rv.verificar([{'ticker': None, 'tipo': 'lo_que_sea', 'titulo': 'Algo raro',
                              'cita': 'le congelan el precio'}], ENTRADA, set())
        assert v[0]['tipo'] == 'otro' and v[0]['clave'].startswith('otro:')

    def test_claude_respondiendo_con_una_buena_y_una_inventada(self, monkeypatch):
        import groq_utils
        respuesta = {'hallazgos': [
            {'ticker': 'ZZZQ', 'tipo': 'veredicto_dudoso', 'titulo': 'EVENTO con pérdida duradera',
             'cita': 'le congelan el precio', 'por_que': 'el resumen describe deterioro'},
            {'ticker': 'ZZZQ', 'tipo': 'dato_imposible', 'titulo': 'margen imposible',
             'cita': '"margen": 95', 'por_que': 'inventado'}]}
        monkeypatch.setenv('ANTHROPIC_API_KEY', 'x')
        monkeypatch.setattr(groq_utils, 'claude_chat', lambda *a, **k: json.dumps(respuesta))
        datos = {'lista_value_us': [{'ticker': 'ZZZQ', 'why_cheap_resumen': 'le congelan el precio'}]}
        validos, descartados, motivo = rv.revisar_con_claude(datos, [])
        assert motivo is None
        assert [h['clave'] for h in validos] == ['veredicto_dudoso:ZZZQ']
        assert len(descartados) == 1

    def test_si_claude_no_responde_se_dice(self, monkeypatch):
        import groq_utils
        monkeypatch.setenv('ANTHROPIC_API_KEY', 'x')
        monkeypatch.setattr(groq_utils, 'claude_chat', lambda *a, **k: None)
        assert rv.revisar_con_claude({'lista_value_us': []}, [])[2]

    def test_el_motivo_es_el_real_no_las_cuatro_causas(self, monkeypatch):
        """El 6-dic la incidencia decía 'presupuesto, crédito, API caída o se
        quedó sin espacio pensando': cuatro a la vez. Ahora dice la de verdad."""
        import groq_utils
        monkeypatch.setenv('ANTHROPIC_API_KEY', 'x')
        monkeypatch.setattr(groq_utils, 'claude_chat', lambda *a, **k: None)
        monkeypatch.setattr(groq_utils, 'motivo_ultimo_fallo', lambda: 'sin_saldo')
        motivo = rv.revisar_con_claude({'lista_value_us': []}, [])[2]
        assert 'crédito' in motivo and 'presupuesto' not in motivo

    def test_reintenta_una_vez_ante_un_timeout_transitorio(self, monkeypatch):
        import groq_utils
        monkeypatch.setenv('ANTHROPIC_API_KEY', 'x')
        monkeypatch.setattr(rv.time, 'sleep', lambda *_: None)
        monkeypatch.setattr(groq_utils, 'motivo_ultimo_fallo', lambda: 'timeout')
        llamadas = []

        def chat(*a, **k):
            llamadas.append(1)
            return None if len(llamadas) == 1 else json.dumps({'hallazgos': []})

        monkeypatch.setattr(groq_utils, 'claude_chat', chat)
        _, _, motivo = rv.revisar_con_claude({'lista_value_us': []}, [])
        assert len(llamadas) == 2 and motivo is None

    def test_si_se_corta_pensando_reintenta_con_menos_esfuerzo(self, monkeypatch):
        """18-dic: con esfuerzo medio pensó hasta el tope y no escribió nada."""
        import groq_utils
        monkeypatch.setenv('ANTHROPIC_API_KEY', 'x')
        monkeypatch.setattr(rv.time, 'sleep', lambda *_: None)
        monkeypatch.setattr(groq_utils, 'motivo_ultimo_fallo', lambda: 'cortada_pensando')
        esfuerzos = []

        def chat(*a, **k):
            esfuerzos.append(k.get('esfuerzo'))
            return None if len(esfuerzos) == 1 else json.dumps({'hallazgos': []})

        monkeypatch.setattr(groq_utils, 'claude_chat', chat)
        _, _, motivo = rv.revisar_con_claude({'lista_value_us': []}, [])
        assert esfuerzos == ['medium', 'low'] and motivo is None


class _GitHub:
    def __init__(self, conocidas=None, falla=False):
        self._conocidas, self.abiertas, self.falla = dict(conocidas or {}), [], falla

    def conocidas(self):
        if self.falla:
            raise RuntimeError('API caída')
        return dict(self._conocidas)

    def abrir(self, titulo, cuerpo):
        self.abiertas.append((titulo, cuerpo))
        return len(self.abiertas)


HALLAZGO = {'clave': 'vaiven:IT:rev_growth_yoy', 'ticker': 'IT', 'tipo': 'cambio_sin_motivo',
            'titulo': 'rev_growth_yoy va y vuelve', 'por_que': '-1.3 · -10.8 · -1.3',
            'cita': 'rev_growth_yoy: -10.8', 'donde_mirar': ''}


@pytest.fixture
def entorno(monkeypatch, tmp_path):
    monkeypatch.setattr(rv, 'INFORME', tmp_path / 'revisor.json')
    monkeypatch.setattr(rv, 'hechos', lambda hoy: ({'lista_value_us': []}, [dict(HALLAZGO)]))
    monkeypatch.setenv('GITHUB_TOKEN', 't')
    monkeypatch.setenv('GITHUB_REPOSITORY', 'x/y')
    monkeypatch.delenv('ANTHROPIC_API_KEY', raising=False)
    gh = {'actual': _GitHub()}
    monkeypatch.setattr(rv, 'GitHub', lambda repo, token: gh['actual'])
    # Los sábados el revisor contrasta con la SEC: sin esto, los tests del sábado 2-ene-2027
    # se bajaban las cuentas de todo el universo.
    monkeypatch.setattr(rv, 'contra_la_sec', lambda hoy: [])
    return gh, tmp_path / 'revisor.json'


class TestIncidencias:
    def test_abre_una_por_hallazgo_con_su_marca(self, entorno):
        gh, informe = entorno
        rv.main(['--sin-ia'])
        assert len(gh['actual'].abiertas) == 1
        titulo, cuerpo = gh['actual'].abiertas[0]
        assert titulo == 'IT: rev_growth_yoy va y vuelve'
        assert '<!-- revisor:vaiven:IT:rev_growth_yoy -->' in cuerpo
        assert json.loads(informe.read_text())['incidencias_nuevas'] == [1]

    def test_no_repite_lo_abierto_ni_lo_descartado(self, entorno):
        gh, _ = entorno
        gh['actual'] = _GitHub({'vaiven:IT:rev_growth_yoy': 'ya está'})
        rv.main(['--sin-ia'])
        assert gh['actual'].abiertas == []

    def test_si_falla_abre_una_sobre_si_mismo_y_escribe_el_informe(self, entorno):
        gh, informe = entorno
        gh['actual'] = _GitHub(falla=True)
        rv.main(['--sin-ia'])
        datos = json.loads(informe.read_text())
        assert datos['estado'] == 'error' and 'API caída' in datos['avisos'][0]
        assert gh['actual'].abiertas[0][0] == 'el revisor nocturno falló'

    def test_en_seco_no_abre_nada(self, entorno):
        gh, _ = entorno
        rv.main(['--seco', '--sin-ia'])
        assert gh['actual'].abiertas == []

    def test_como_mucho_cinco_por_noche(self, entorno, monkeypatch):
        gh, _ = entorno
        muchos = [{**HALLAZGO, 'clave': f'vaiven:T{i}:x'} for i in range(9)]
        monkeypatch.setattr(rv, 'hechos', lambda hoy: ({'lista_value_us': []}, muchos))
        rv.main(['--sin-ia'])
        assert len(gh['actual'].abiertas) == rv.MAX_NUEVAS

    @pytest.mark.parametrize('dia, llamadas', [((2027, 1, 2), 1), ((2027, 1, 5), 0)])
    def test_el_contraste_con_la_sec_solo_los_sabados(self, entorno, monkeypatch, dia, llamadas):
        import datetime

        class Hoy(datetime.date):
            @classmethod
            def today(cls):
                return cls(*dia)
        vistas = []
        monkeypatch.setattr(rv, 'date', Hoy)
        monkeypatch.setattr(rv, 'contra_la_sec', lambda hoy: vistas.append(hoy) or [])
        rv.main(['--sin-ia'])
        assert len(vistas) == llamadas


class TestFalloTransitorioDeClaude:
    """Un timeout puntual de la API no debe abrir incidencia (reaparecería cada
    noche floja y habría que cerrarla a mano); dos noches seguidas sí."""

    @pytest.fixture
    def entorno_ia(self, entorno, monkeypatch):
        import groq_utils
        gh, informe = entorno
        monkeypatch.setenv('ANTHROPIC_API_KEY', 'x')
        monkeypatch.setattr(rv, 'hechos', lambda hoy: ({'lista_value_us': []}, []))
        monkeypatch.setattr(groq_utils, 'claude_chat', lambda *a, **k: None)
        monkeypatch.setattr(rv.time, 'sleep', lambda *_: None)
        return gh, informe, monkeypatch, groq_utils

    def test_un_timeout_la_primera_noche_no_abre_incidencia(self, entorno_ia):
        gh, informe, mp, groq_utils = entorno_ia
        mp.setattr(groq_utils, 'motivo_ultimo_fallo', lambda: 'timeout')
        rv.main([])
        assert gh['actual'].abiertas == []
        avisos = json.loads(informe.read_text())['avisos']
        assert any('sin revisión de Claude' in a for a in avisos)

    def test_dos_noches_seguidas_si_abre_incidencia(self, entorno_ia):
        gh, informe, mp, groq_utils = entorno_ia
        informe.write_text(json.dumps({'avisos': ['sin revisión de Claude: la API tardó']}))
        mp.setattr(groq_utils, 'motivo_ultimo_fallo', lambda: 'timeout')
        rv.main([])
        assert gh['actual'].abiertas
        assert gh['actual'].abiertas[0][0] == 'el revisor no pudo preguntar a Claude'

    def test_un_fallo_estructural_abre_a_la_primera(self, entorno_ia):
        gh, _, mp, groq_utils = entorno_ia
        mp.setattr(groq_utils, 'motivo_ultimo_fallo', lambda: 'sin_presupuesto')
        rv.main([])
        assert gh['actual'].abiertas
        assert gh['actual'].abiertas[0][0] == 'el revisor no pudo preguntar a Claude'


class TestSoloLoPublico:
    """El repositorio es público: el revisor no puede ver la cartera."""

    def _paso(self):
        wf = yaml.safe_load((Path(__file__).resolve().parent.parent
                             / '.github/workflows/daily-analysis.yml').read_text())
        for job in wf['jobs'].values():
            for paso in job.get('steps', []):
                if 'revisor_nocturno.py' in str(paso.get('run', '')):
                    return paso
        raise AssertionError('el workflow no ejecuta el revisor')

    def test_el_paso_no_tiene_las_claves_de_la_cartera(self):
        env = self._paso().get('env', {})
        assert not [k for k in env if 'SUPABASE' in k or 'IBKR' in k]

    def test_corre_aunque_algo_anterior_falle_y_no_tumba_el_job(self):
        paso = self._paso()
        assert paso.get('if') == 'always()' and paso.get('continue-on-error') is True

    def test_no_importa_nada_de_la_cartera(self):
        fuente = (Path(__file__).resolve().parent.parent / 'revisor_nocturno.py').read_text()
        for prohibido in ('supabase_positions', 'import supabase', "'privado", 'ibkr'):
            assert prohibido not in fuente


class TestElVigilanteLoVigila:
    def _con(self, monkeypatch, tmp_path, contenido, hoy='2026-11-20'):
        import data_freshness_watchdog as w
        from datetime import datetime, timezone
        if contenido is not None:
            (tmp_path / 'revisor.json').write_text(json.dumps(contenido))
        monkeypatch.setattr(w, 'DOCS', tmp_path)
        monkeypatch.setattr(w, '_now', lambda: datetime.fromisoformat(hoy).replace(tzinfo=timezone.utc))
        return w._revisor_nocturno()

    def test_al_dia_no_dice_nada(self, monkeypatch, tmp_path):
        assert self._con(monkeypatch, tmp_path, {'fecha': '2026-11-19'}) == []

    def test_tres_noches_sin_correr_es_critico(self, monkeypatch, tmp_path):
        p = self._con(monkeypatch, tmp_path, {'fecha': '2026-11-17'})
        assert p[0]['critical'] and '3 días' in p[0]['detail']

    def test_sin_informe_se_dice_sin_telegram(self, monkeypatch, tmp_path):
        p = self._con(monkeypatch, tmp_path, None)
        assert p[0]['status'] == 'sin_informe' and not p[0]['critical']


class TestLasReglasQueLeDaAClaude:
    def test_why_cheap_con_las_categorias_que_existen(self):
        # El 16-nov abrió una incidencia porque BRO salía «CICLICO»: su lista
        # decía «SENTIMIENTO, EVENTO o MACRO», y MACRO no existe.
        import re
        from why_cheap_analyzer import VEREDICTOS
        linea = rv.SYSTEM.split('- why_cheap', 1)[1].split('\n\n', 1)[0]
        nombradas = set(re.findall(r'\b[A-Z][A-Z_]{4,}\b', linea))
        assert nombradas == set(VEREDICTOS)

    def test_la_parte_baja_del_ciclo_no_es_deterioro_para_ninguno_de_los_dos(self):
        # BRO, 20-nov: «las aseguradoras recuperaron negocio y bajaron tarifas» es el
        # mercado blando del seguro. why_cheap lo excluye de la pérdida duradera y el
        # revisor, sin esa excepción, lo llamaba DETERIORO.
        from why_cheap_analyzer import SYSTEM
        assert 'parte baja de un ciclo que se da la vuelta' in ' '.join(SYSTEM.split())
        assert 'parte baja de un ciclo que se da la' in ' '.join(rv.SYSTEM.split())

    def test_una_amenaza_que_aun_no_ha_pasado_no_es_deterioro_para_ninguno_de_los_dos(self):
        # MSFT, 2-ene-2027: la UE nombró a Azure «gatekeeper», con obligaciones desde
        # junio. why_cheap excluye lo que aún no ha pasado y el revisor no lo sabía.
        from why_cheap_analyzer import SYSTEM
        assert 'una amenaza que aún no ha pasado' in ' '.join(SYSTEM.split())
        assert 'una amenaza que aún no ha pasado' in ' '.join(rv.SYSTEM.split())


class TestElRojoDelCoherenceCheck:
    """El Coherence Check pone el job en rojo a propósito, pero el rojo solo lo veía
    quien abría el correo: KYCCF lo tuvo dos días (19 y 20-nov-2026)."""

    def test_una_contradiccion_es_una_incidencia(self):
        h = rv.incoherencias({'detalle': {'identidad de los tickers (¿es esta empresa?)': [
            'ZZZQ: fundamental_scores=94.01 y tikr=466.08 (396% de diferencia)']}})
        assert len(h) == 1 and h[0]['clave'].startswith('coherencia:')
        assert 'ZZZQ' in h[0]['por_que'] and 'identidad' in h[0]['titulo']

    def test_un_desfase_conocido_no(self):
        assert rv.incoherencias({'detalle': {'aritmética': ['⏳ se corrige solo'], 'otro': []}}) == []

    def test_la_misma_contradiccion_lleva_la_misma_marca(self):
        uno = rv.incoherencias({'detalle': {'control': ['ZZZQ: x']}})
        otro = rv.incoherencias({'detalle': {'control': ['DOBLQ: y']}})
        assert uno[0]['clave'] == otro[0]['clave']

    def test_hechos_la_incluye_sin_mezclarla_con_lo_que_va_y_vuelve(self, tmp_path):
        (tmp_path / 'coherence_check.json').write_text(json.dumps(
            {'detalle': {'control': ['ZZZQ: no cuadra']}}))
        datos, hallazgos = rv.hechos('2026-11-20', docs=tmp_path)
        assert [h['clave'][:11] for h in hallazgos] == ['coherencia:']
        assert datos['datos_que_van_y_vuelven'] == []


def test_una_prioridad_en_revision_abre_incidencia():
    """Desde el 1-dic-2026 la Prioridad con pegas del verificador se publica marcada,
    y la incidencia la abre el revisor sin IA."""
    import pandas as pd
    import revisor_nocturno as rn
    v = pd.DataFrame([{'ticker': 'ADBE', 'value_grupo': 'PRIORIDAD', 'en_revision': 'el P/E no cuadra'},
                      {'ticker': 'PAYX', 'value_grupo': 'PRIORIDAD', 'en_revision': ''},
                      {'ticker': 'SAP.DE', 'value_grupo': 'PRIORIDAD', 'en_revision': 'x'}])
    h = rn.prioridades_en_revision(v)
    assert [x['clave'] for x in h] == ['en_revision:ADBE'] and h[0]['cita'] == 'el P/E no cuadra'
    assert h[0]['tipo'] in rn.TIPOS
    assert rn.prioridades_en_revision(pd.DataFrame([{'ticker': 'A', 'value_grupo': 'PRIORIDAD'}])) == []


def test_una_candidata_que_cumple_su_meta_abre_incidencia():
    from revisor_nocturno import candidatas_que_ganan
    c = {'clave': 'x', 'texto': 'T', 'meses': 12, 'ventaja_pts': 4.0, 'compras_distintas': 9, 'gana': True}
    [h] = candidatas_que_ganan({'laboratorio': [c, {**c, 'clave': 'y', 'gana': False}]})
    assert h['clave'] == 'candidata:x' and '4.0 puntos' in h['por_que']
    assert candidatas_que_ganan(None) == candidatas_que_ganan({}) == []


def test_las_ventas_que_no_cuadran_con_la_sec_abren_incidencia(tmp_path):
    from revisor_nocturno import contra_la_sec
    pd.DataFrame([{'ticker': 'FCNCA', 'mes_cierre_fiscal': 12, 'rev_growth_yoy': 0.6, 'ventas_trimestre': '2026-09-30'}]
                 ).to_csv(tmp_path / 'fundamental_scores.csv', index=False)
    (tmp_path / 'tikr_earnings_data.json').write_text(json.dumps({'data': {'FCNCA': {'financials_history': {
        'metrics': {'total_revenue': {'2024': 2618, '2025': 2736}}}}}}))
    vistas = {}

    def contraste(ventas, hoy):
        vistas.update(ventas)
        return [{'ticker': 'FCNCA', 'dato': 'año', 'periodo': '2025', 'app': 4.5, 'sec': -2.2}]
    [h] = contra_la_sec('2026-12-31', tmp_path, contraste)
    assert vistas['FCNCA'] == {'anual': 4.5, 'anio': 2025, 'trimestre': 0.6, 'fin': '2026-09-30'}
    assert h['clave'] == 'sec:FCNCA:año:2025' and '-2.2 %' in h['por_que']
