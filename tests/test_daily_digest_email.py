"""Resumen diario por correo: solo tesis rotas confirmadas, y nada inventado."""
import json

import daily_digest_email as d


def test_solo_vigila_lo_que_tienes(monkeypatch, tmp_path):
    drift = tmp_path / 'drift.json'
    drift.write_text(json.dumps({'alerts': [
        {'ticker': 'ITUB', 'reason': 'fundamental_score cae a 40', 'severity': 'HIGH'},
        {'ticker': 'CRH.L', 'reason': 'x', 'severity': 'HIGH'}]}))
    monkeypatch.setattr(d, 'DRIFT', drift)
    r = d.posibles_rupturas({'ITUB'}, [{'ticker': 'V', 'alerts': [('THESIS_BREAK', 'sin recorrido'), ('ROLL', 'rola')]}])
    assert [x['ticker'] for x in r] == ['ITUB', 'V']


def test_la_ia_confirma_o_no(monkeypatch):
    import groq_utils
    monkeypatch.setattr(groq_utils, 'claude_chat', lambda *a, **k:
                        '{"rota": true, "motivo": "beneficio a la baja tres trimestres", "que_hacer": "vende"}')
    c = d.confirmar({'ticker': 'ITUB', 'origen': 'acción', 'señal': 'x'})
    assert c['confirmada'] is True and 'vende' in c['que_hacer']


def test_sin_respuesta_queda_sin_confirmar(monkeypatch):
    import groq_utils
    monkeypatch.setattr(groq_utils, 'claude_chat', lambda *a, **k: None)
    assert d.confirmar({'ticker': 'ITUB', 'origen': 'acción', 'señal': 'x'})['confirmada'] is None


def test_el_correo_separa_confirmadas_de_dudosas():
    rupt = [{'ticker': 'ITUB', 'origen': 'acción', 'señal': 's', 'confirmada': True, 'motivo': 'm', 'que_hacer': 'q'},
            {'ticker': 'V', 'origen': 'LEAPS', 'señal': 'sin recorrido', 'confirmada': None, 'motivo': '', 'que_hacer': ''},
            {'ticker': 'MA', 'origen': 'acción', 'señal': 'ruido', 'confirmada': False, 'motivo': '', 'que_hacer': ''}]
    ide = {'value_nuevas': [], 'comprables': ['UNP'], 'leaps': [], 'leaps_rotas': []}
    h = d.construir_html([{'ticker': 'ITUB', 'precio': 7.5, 'dia_pct': 1.0, 'pl_pct': 5.0, 'valor': 3000}], rupt, ide, '')
    assert 'Tesis rotas' in h and 'ITUB' in h and 'Para revisar' in h
    assert 'ruido' not in h, 'lo que la IA descarta no se manda'
    assert d.asunto(rupt, ide).startswith('🔴 1 tesis rota')


def test_sin_rupturas_el_asunto_no_alarma():
    ide = {'value_nuevas': [], 'comprables': [], 'leaps': [], 'leaps_rotas': []}
    assert d.asunto([], ide) == 'Tu resumen del día'


def test_sin_destinatario_no_envia(monkeypatch):
    monkeypatch.delenv('DIGEST_EMAIL_TO', raising=False)
    monkeypatch.setattr(d, 'cartera', lambda: [])
    monkeypatch.setattr(d, 'enviar', lambda *a: (_ for _ in ()).throw(AssertionError('no debe enviar')))
    monkeypatch.setattr('sys.argv', ['daily_digest_email.py'])
    d.main()


def test_ideas_nuevas_solo_si_las_hay():
    """Hasta el 1-ene-2027 el asunto decía «Hay ideas nuevas» todos los días: contaba las de ayer."""
    ide = {'value_nuevas': [], 'value_salen': [], 'comprables': ['INTU', 'BRO'], 'leaps': [], 'leaps_rotas': []}
    assert d.asunto([], ide) == 'Tu resumen del día'
    assert d.asunto([], {**ide, 'value_nuevas': ['SYK (ayer en Observar)']}).startswith('Hay ideas nuevas')
    fuera = {**ide, 'value_salen': ['BRO (sigue en Observar)']}
    assert d.asunto([], fuera).startswith('Sale una idea de Prioridad')
    assert 'Salen de Prioridad:</b> BRO (sigue en Observar)' in d.construir_html([], [], fuera, '')


def test_si_no_puede_mirar_las_opciones_lo_dice(monkeypatch):
    """Le faltaba scipy, y el correo callaba como si no hubiera nada que revisar."""
    import sys
    monkeypatch.setitem(sys.modules, 'leaps_analyzer', None)
    assert d._estado_leaps() is None
    ide = {'value_nuevas': [], 'comprables': [], 'leaps': [], 'leaps_rotas': []}
    assert 'no he podido revisar tus opciones' in d.construir_html([], [], ide, '', leaps_revisadas=False)
    assert 'opciones' not in d.construir_html([], [], ide, '')


def test_el_correo_instala_lo_que_usa():
    """Cada módulo externo de leaps_analyzer, en el pip install de su workflow."""
    import ast
    from pathlib import Path
    raiz = Path(__file__).resolve().parent.parent
    instala = next(l for l in (raiz / '.github/workflows/daily-digest.yml').read_text().split('\n') if 'pip install' in l)
    usados = {(n.module or '').split('.')[0] if isinstance(n, ast.ImportFrom) else n.names[0].name.split('.')[0]
              for n in ast.parse((raiz / 'leaps_analyzer.py').read_text()).body if isinstance(n, (ast.Import, ast.ImportFrom))}
    for paquete in usados & {'numpy', 'pandas', 'scipy', 'yfinance', 'requests'} - {'numpy'}:     # numpy va con pandas
        assert paquete in instala, paquete


def test_el_log_publico_no_dice_que_opciones_tienes(monkeypatch, capsys):
    import leaps_monitor as lm
    monkeypatch.setattr(lm.la, '_fetch_with_retry', lambda f: (_ for _ in ()).throw(ValueError('XYZW no existe')))
    assert lm.current_option_price('XYZW', 100.0, '2028-01-21') == (None,) * 5
    assert 'XYZW' not in capsys.readouterr().out
