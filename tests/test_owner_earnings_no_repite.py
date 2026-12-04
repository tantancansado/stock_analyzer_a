"""
El paso más caro del pipeline repetía el mismo trabajo cada día.

Primero (15-sep-2026) era la huella del fichero entero, que solo cambiaba con TIKR, los
lunes. Luego la entrada pasó a llevar el precio del día y la huella cambiaba siempre:
el 4-dic-2026 se preguntaban las 180 empresas cada día, 21 de los 55 minutos del
cálculo crítico. Ahora se pregunta solo por las de la lista de Value US (donde el
veredicto se usa) cuyas cuentas cambiaron o cuyo veredicto caducó. El resto conserva
el suyo mientras no caduque.
"""
import sys
import types
from datetime import datetime, timedelta, timezone

import pytest

sys.modules.setdefault('groq', types.SimpleNamespace(Groq=object))
import owner_earnings_validator as v  # noqa: E402

AHORA = datetime(2026, 12, 4, tzinfo=timezone.utc)


@pytest.fixture
def entrada():
    return [{'ticker': 'MCO', 'current_price': 466.98, 'historical_fcf': {'2025': 2575.0}},
            {'ticker': 'CBOE', 'current_price': 267.4, 'historical_fcf': {'2025': 1153.1}}]


def _previo(oe, dias=1, **extra):
    return {'validated_at': (AHORA - timedelta(days=dias)).isoformat(), 'huella': v._huella_ticker(oe),
            'data_quality': 'RELIABLE', **extra}


def test_el_precio_no_cambia_la_huella(entrada):
    assert v._huella_ticker(entrada[0]) == v._huella_ticker(dict(entrada[0], current_price=470.0, upside_pct=3.0))


def test_las_cuentas_si(entrada):
    assert v._huella_ticker(entrada[0]) != v._huella_ticker(dict(entrada[0], historical_fcf={'2025': 2600.0}))


def test_con_las_mismas_cuentas_no_se_pregunta(entrada):
    previos = {'MCO': _previo(entrada[0]), 'CBOE': _previo(entrada[1])}
    otra = [dict(entrada[0], current_price=480.0), entrada[1]]
    preguntar, sirven = v.que_validar(otra, previos, {'MCO', 'CBOE'}, AHORA)
    assert preguntar == [] and set(sirven) == {'MCO', 'CBOE'}


def test_si_cambian_las_cuentas_se_pregunta_ese_mismo_dia(entrada):
    previos = {'MCO': _previo(entrada[0]), 'CBOE': _previo(entrada[1])}
    otra = [dict(entrada[0], historical_fcf={'2025': 1.0}), entrada[1]]
    preguntar, _ = v.que_validar(otra, previos, {'MCO', 'CBOE'}, AHORA)
    assert [o['ticker'] for o in preguntar] == ['MCO']


def test_fuera_de_la_lista_no_se_pregunta_y_guarda_el_suyo(entrada):
    previos = {'CBOE': _previo(entrada[1])}
    otra = [entrada[0], dict(entrada[1], historical_fcf={'2025': 1.0})]
    preguntar, sirven = v.que_validar(otra, previos, {'MCO'}, AHORA)
    assert [o['ticker'] for o in preguntar] == ['MCO'] and 'CBOE' in sirven


def test_al_caducar_se_pregunta_si_esta_en_la_lista_y_se_suelta_si_no(entrada):
    viejo = v.REVALIDAR_CADA_DIAS + 1
    previos = {'MCO': _previo(entrada[0], viejo), 'CBOE': _previo(entrada[1], viejo)}
    preguntar, sirven = v.que_validar(entrada, previos, {'MCO'}, AHORA)
    assert [o['ticker'] for o in preguntar] == ['MCO'] and sirven == {}


def test_sin_lista_cuenta_todo(entrada):
    preguntar, _ = v.que_validar(entrada, {}, None, AHORA)
    assert len(preguntar) == 2


def test_otro_modelo_invalida_lo_anterior(tmp_path, monkeypatch):
    f = tmp_path / 'validated.json'
    f.write_text('{"model": "otro-modelo", "results": {"MCO": {}}}')
    monkeypatch.setattr(v, 'OUT_JSON', f)
    assert v._previos() == {}
