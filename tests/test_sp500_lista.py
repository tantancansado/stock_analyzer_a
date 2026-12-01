"""La lista del S&P 500: de Wikipedia, y si falla, la última buena con su fecha."""
import json
from datetime import date

import pytest

import market_configs as mc

HOY = date(2026, 12, 1)
TABLA = '<table><tr><th>Symbol</th></tr>' + ''.join(f'<tr><td>T{i}</td></tr>' for i in range(500)) + \
        '<tr><td>BRK.B</td></tr></table>'


class _Resp:
    def __init__(self, texto='', estado=200):
        self.text, self.status_code = texto, estado

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f'{self.status_code} Client Error')


@pytest.fixture
def wikipedia(monkeypatch):
    llamadas = []

    def poner(resp):
        def get(url, headers=None, timeout=None):
            llamadas.append(headers or {})
            return resp
        monkeypatch.setattr('requests.get', get)
        return llamadas
    return poner


def test_de_wikipedia_se_guarda_con_fecha(tmp_path, wikipedia):
    llamadas = wikipedia(_Resp(TABLA))
    ruta = tmp_path / 'sp500.json'
    t = mc.sp500_tickers(str(ruta), HOY)
    assert len(t) == 501 and 'BRK-B' in t
    assert json.loads(ruta.read_text())['fecha'] == '2026-12-01'


def test_dice_que_programa_es_y_no_finge_un_navegador(tmp_path, wikipedia):
    """El 30-nov-2026, con un Chrome fingido: «We suspect this request is automated» (429)."""
    llamadas = wikipedia(_Resp(TABLA))
    mc.sp500_tickers(str(tmp_path / 'sp500.json'), HOY)
    agente = llamadas[0]['User-Agent']
    assert 'Mozilla' not in agente and 'Chrome' not in agente and 'stock-analyzer' in agente


def test_si_falla_usa_la_guardada_reciente(tmp_path, wikipedia):
    wikipedia(_Resp(estado=429))
    ruta = tmp_path / 'sp500.json'
    ruta.write_text(json.dumps({'fecha': '2026-11-20', 'tickers': ['AAPL', 'MSFT']}))
    assert mc.sp500_tickers(str(ruta), HOY) == ['AAPL', 'MSFT']


def test_una_guardada_vieja_no_vale(tmp_path, wikipedia):
    wikipedia(_Resp(estado=403))
    ruta = tmp_path / 'sp500.json'
    ruta.write_text(json.dumps({'fecha': '2026-09-01', 'tickers': ['AAPL']}))
    assert mc.sp500_tickers(str(ruta), HOY) == []


def test_sin_wikipedia_ni_guardada_no_se_inventa(tmp_path, wikipedia):
    wikipedia(_Resp(estado=403))
    assert mc.sp500_tickers(str(tmp_path / 'no_hay.json'), HOY) == []


def test_una_tabla_que_ha_cambiado_no_pisa_la_buena(tmp_path, wikipedia):
    wikipedia(_Resp('<table><tr><th>Symbol</th></tr><tr><td>AAPL</td></tr></table>'))
    ruta = tmp_path / 'sp500.json'
    ruta.write_text(json.dumps({'fecha': '2026-11-30', 'tickers': ['AAPL', 'MSFT', 'NVDA']}))
    assert mc.sp500_tickers(str(ruta), HOY) == ['AAPL', 'MSFT', 'NVDA']
    assert json.loads(ruta.read_text())['fecha'] == '2026-11-30'
