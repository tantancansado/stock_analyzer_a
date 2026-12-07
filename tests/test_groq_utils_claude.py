#!/usr/bin/env python3
"""Contrato de claude_chat: qué modelos aceptan temperature, y fail-open."""
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import groq_utils as g


def _resp(texto='ok'):
    bloque = MagicMock()
    bloque.type = 'text'
    bloque.text = texto
    r = MagicMock()
    r.content = [bloque]
    return r


def _llamar(model):
    c = MagicMock()
    c.messages.create.return_value = _resp()
    with patch.object(g, '_get_anthropic_client', return_value=c):
        g.claude_chat([{'role': 'user', 'content': 'x'}], model=model)
    return c.messages.create.call_args.kwargs


class TestSamplingPorModelo:
    def test_sonnet5_sin_temperature(self):
        # Sonnet 5 devuelve 400 si recibe temperature. daily_briefing lo usa,
        # así que mandarla habría roto el briefing en su primer envío.
        kw = _llamar('claude-sonnet-5')
        assert 'temperature' not in kw
        assert kw['thinking'] == {'type': 'adaptive'}

    def test_opus5_sin_temperature(self):
        assert 'temperature' not in _llamar(g.CLAUDE_OPUS)

    def test_haiku45_no_lleva_ni_temperature_ni_thinking(self):
        # Historia completa: 27-ago-2026, Haiku rechazaba temperature con un
        # 400 ("unexpected keyword argument 'temperature'"). El 31-ago se
        # "arregló" metiéndolo en _SIN_SAMPLING (adaptive thinking) — sin
        # confirmar contra la doc de Anthropic que Haiku 4.5 SÍ soporta ese
        # parámetro. No lo soporta: el 2-sep volvió a fallar, esta vez con
        # "adaptive thinking is not supported on this model" — 81 picks de
        # VALUE excluidos por el mismo bug con la cara cambiada. Haiku 4.5 no
        # lleva ninguno de los dos parámetros.
        kw = _llamar('claude-haiku-4-5')
        assert 'temperature' not in kw
        assert 'thinking' not in kw

    def test_el_esfuerzo_acota_el_pensar_solo_donde_existe(self):
        # El revisor del 13-nov pensó hasta el tope sin escribir la respuesta.
        def kw(model, **extra):
            c = MagicMock()
            c.messages.create.return_value = _resp()
            with patch.object(g, '_get_anthropic_client', return_value=c):
                g.claude_chat([{'role': 'user', 'content': 'x'}], model=model, **extra)
            return c.messages.create.call_args.kwargs
        assert kw('claude-sonnet-5', esfuerzo='medium')['output_config'] == {'effort': 'medium'}
        assert 'output_config' not in kw('claude-sonnet-5')
        # Haiku 4.5 no lo soporta: mandarlo sería un 400
        assert 'output_config' not in kw('claude-haiku-4-5', esfuerzo='medium')

    def test_sonnet46_conserva_temperature(self):
        assert 'temperature' in _llamar('claude-sonnet-4-6')

    def test_no_se_decide_por_la_palabra_opus(self):
        # El bug original miraba "opus" in model — Sonnet 5 se colaba
        assert 'temperature' not in _llamar('claude-sonnet-5')
        assert 'temperature' in _llamar('claude-sonnet-4-6')

    def test_sin_sampling_y_sin_control_muestreo_no_se_solapan(self):
        # Si un modelo cayera en las dos listas, `elif` en claude_chat haría
        # que _SIN_CONTROL_MUESTREO se ignore en silencio — justo la clase de
        # bug de categoría que causó lo de Haiku 4.5.
        assert not set(g._SIN_SAMPLING) & set(g._SIN_CONTROL_MUESTREO)


class TestMargenParaRazonar:
    """28-oct-2026: el plan del día pedía 1200 tokens a Sonnet 5 y el
    razonamiento se comía el tope — JSON cortado, plan de reglas fijas 15 de
    25 días y la llamada cobrada igual. El 8-sep le pasó al gate de VALUE."""

    def _max_tokens(self, model, pedido):
        c = MagicMock()
        c.messages.create.return_value = _resp()
        with patch.object(g, '_get_anthropic_client', return_value=c):
            g.claude_chat([{'role': 'user', 'content': 'x'}], model=model, max_tokens=pedido)
        return c.messages.create.call_args.kwargs['max_tokens']

    def test_con_razonamiento_se_suma_el_margen(self):
        assert self._max_tokens('claude-sonnet-5', 1200) == 1200 + g.MARGEN_RAZONAMIENTO

    def test_sin_razonamiento_se_respeta_el_tope(self):
        assert self._max_tokens('claude-haiku-4-5', 1200) == 1200
        assert self._max_tokens('claude-sonnet-4-6', 1200) == 1200

    def test_respuesta_cortada_deja_rastro(self, caplog):
        r = _resp('{"a": ')
        r.stop_reason = 'max_tokens'
        c = MagicMock()
        c.messages.create.return_value = r
        import logging
        with patch.object(g, '_get_anthropic_client', return_value=c), \
                patch('claude_budget.registrar_uso'), \
                caplog.at_level(logging.WARNING, logger='groq_utils'):
            g.claude_chat([{'role': 'user', 'content': 'x'}], model='claude-sonnet-5')
        assert 'cortada' in caplog.text


class TestFailOpen:
    def test_api_caida_devuelve_none(self):
        # Propagar aquí tumbaría el paso crítico del pipeline
        c = MagicMock()
        c.messages.create.side_effect = RuntimeError('API caída')
        with patch.object(g, '_get_anthropic_client', return_value=c):
            assert g.claude_chat([{'role': 'user', 'content': 'x'}],
                                 model='claude-sonnet-5') is None

    def test_sin_api_key_devuelve_none(self):
        with patch.object(g, '_get_anthropic_client', return_value=None):
            assert g.claude_chat([{'role': 'user', 'content': 'x'}]) is None

    def test_sin_api_key_deja_rastro_en_el_log(self, caplog, monkeypatch):
        """El 27-ago-2026, ANTHROPIC_API_KEY faltaba en un paso del pipeline
        mientras otro paso del MISMO job, segundos antes, sí la tenía — 65
        picks VALUE excluidos en cascada sin ninguna pista de por qué en el
        log. Este era el único camino de claude_chat que devolvía None sin
        loguear nada. Sin caché de cliente entre tests."""
        monkeypatch.setattr(g, '_anthropic_client', None)
        monkeypatch.delenv('ANTHROPIC_API_KEY', raising=False)
        import logging
        with caplog.at_level(logging.WARNING, logger='groq_utils'):
            assert g._get_anthropic_client() is None
        assert 'ANTHROPIC_API_KEY' in caplog.text


class TestTimeoutPorLlamada:
    def test_el_timeout_va_por_with_options_sin_mutar_el_cliente(self):
        """El 6-dic la API dio timeout al revisor con los 120s del cliente. Una
        llamada puede pedir más sin tocar el cliente compartido (ai_pick_verifier
        sigue con sus 120s que protegen el job crítico)."""
        c = MagicMock()
        c.with_options.return_value.messages.create.return_value = _resp()
        with patch.object(g, '_get_anthropic_client', return_value=c), \
                patch('claude_budget.registrar_uso'):
            g.claude_chat([{'role': 'user', 'content': 'x'}], model='claude-sonnet-5', timeout=300)
        c.with_options.assert_called_once_with(timeout=300)
        c.messages.create.assert_not_called()  # el cliente base no se usa

    def test_sin_timeout_usa_el_cliente_base(self):
        c = MagicMock()
        c.messages.create.return_value = _resp()
        with patch.object(g, '_get_anthropic_client', return_value=c), \
                patch('claude_budget.registrar_uso'):
            g.claude_chat([{'role': 'user', 'content': 'x'}], model='claude-sonnet-5')
        c.with_options.assert_not_called()


class TestMotivoUltimoFallo:
    """El revisor necesita saber POR QUÉ falló para no adivinar entre cuatro
    causas en la incidencia y para distinguir un parpadeo transitorio."""

    def _llamar_con_fallo(self, exc):
        c = MagicMock()
        c.messages.create.side_effect = exc
        with patch.object(g, '_get_anthropic_client', return_value=c):
            g.claude_chat([{'role': 'user', 'content': 'x'}], model='claude-sonnet-5')
        return g.motivo_ultimo_fallo()

    def test_exito_deja_el_motivo_en_none(self):
        c = MagicMock()
        c.messages.create.return_value = _resp()
        with patch.object(g, '_get_anthropic_client', return_value=c), \
                patch('claude_budget.registrar_uso'):
            assert g.claude_chat([{'role': 'user', 'content': 'x'}], model='claude-sonnet-5')
        assert g.motivo_ultimo_fallo() is None

    def test_timeout_se_clasifica_como_transitorio(self):
        assert self._llamar_con_fallo(
            RuntimeError('Request to api.anthropic.com timed out after 120s')) == 'timeout'

    def test_otra_caida_de_api_es_api(self):
        assert self._llamar_con_fallo(RuntimeError('API caída')) == 'api'

    def test_sin_presupuesto_es_estructural(self, monkeypatch):
        c = MagicMock()
        with patch.object(g, '_get_anthropic_client', return_value=c), \
                patch('claude_budget.hay_presupuesto', return_value=False), \
                patch('claude_budget.resumen', return_value=''):
            assert g.claude_chat([{'role': 'user', 'content': 'x'}], model='claude-sonnet-5') is None
        assert g.motivo_ultimo_fallo() == 'sin_presupuesto'


class TestModelosActuales:
    def test_apuntan_a_la_generacion_5(self):
        assert g.CLAUDE_SONNET == 'claude-sonnet-5'
        assert g.CLAUDE_OPUS == 'claude-opus-5'


class TestModelosGroqNoMuertos:
    """El 27-ago-2026 el pipeline devolvió 404 model_not_found para varios
    tickers EU/asiáticos: llama-3.3-70b-versatile llevaba 11 días retirado
    por Groq (16-ago-2026) y nadie se enteró — igual que llama-3.1-8b-instant
    (mismo día) y meta-llama/llama-4-scout-17b-16e-instruct (17-jul-2026).
    El "último recurso" del fallback, llama-3.1-70b-specdec, llevaba MUERTO
    DESDE ENERO DE 2025 sin que fallara nunca lo bastante fuerte como para
    notarlo (era el tercer nivel de una cadena que casi nunca se agota tanto).

    Verificado contra console.groq.com/docs/deprecations el 31-ago-2026, no
    adivinado. Si Groq retira openai/gpt-oss-120b o qwen/qwen3.6-27b en el
    futuro, este test lo dirá — pero al menos confirma que hoy NO se ha
    vuelto a colar, sin querer, uno de los nombres ya confirmados muertos."""

    MUERTOS = (
        'llama-3.3-70b-versatile', 'llama-3.1-8b-instant',
        'llama-3.1-70b-specdec', 'llama-3.3-70b-specdec',
        'llama-4-scout-17b', 'llama-3.2-11b-vision-preview',
    )

    def test_groq_utils_no_usa_modelos_muertos(self):
        for nombre in (g.PRIMARY_MODEL, *g.FALLBACK_MODELS, g.SCOUT_PRIMARY, *g.SCOUT_FALLBACK):
            assert not any(m in nombre for m in self.MUERTOS), \
                f"{nombre!r} es un modelo de Groq retirado"

    def test_scout_primary_no_es_el_mismo_que_primary(self):
        # Si coinciden, el segundo nivel de fallback pierde el sentido de
        # tener cupo separado — fue justo lo que casi pasa al reemplazar
        # llama-4-scout por el mismo modelo que PRIMARY_MODEL.
        assert g.SCOUT_PRIMARY != g.PRIMARY_MODEL

    def test_ningun_fichero_del_repo_hardcodea_un_modelo_muerto(self):
        # El bug real no estaba solo en groq_utils.py — 15 ficheros tenían el
        # modelo escrito a mano en vez de importar PRIMARY_MODEL/SCOUT_PRIMARY.
        # Este test barre TODO el repo, no solo las constantes compartidas.
        import subprocess
        raiz = Path(__file__).parent.parent
        patron = '|'.join(self.MUERTOS)
        r = subprocess.run(
            ['grep', '-rlE', patron, '--include=*.py', str(raiz)],
            capture_output=True, text=True,
        )
        ficheros = [f for f in r.stdout.splitlines() if 'venv' not in f and '/tests/' not in f]
        # Los comentarios que EXPLICAN el historial (este fichero incluido)
        # mencionan los nombres muertos a propósito — solo falla si aparecen
        # fuera de un comentario que diga "retirad" o "murieron"/"MUERTO".
        marcadores = ('retirad', 'murier', 'MUERTO', 'deprecad')
        sospechosos = []
        for f in ficheros:
            lineas = Path(f).read_text().splitlines()
            for i, linea in enumerate(lineas):
                if not any(m in linea for m in self.MUERTOS):
                    continue
                # Prosa explicativa envuelve en varias líneas — mirar una
                # ventana alrededor, no solo la línea exacta.
                ventana = lineas[max(0, i - 2):i + 3]
                if not any(p in v for v in ventana for p in marcadores):
                    sospechosos.append(f'{f}:{i + 1}: {linea.strip()}')
        assert not sospechosos, 'modelo de Groq retirado usado en código real:\n' + '\n'.join(sospechosos)
