#!/usr/bin/env python3
"""Tests del cuadre contable — el caso ATLKY del 3-ago-2026."""
import os
import sys

import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from financial_cross_check import check_coherence, derive_from_statements


class TestSharesPriceCoherence:
    def test_us_stock_cuadra(self):
        # MCO real: 173.180.984 × 478.38 = 82.846.319.126 ≈ marketCap
        info = {'sharesOutstanding': 173180984, 'currentPrice': 478.38,
                'marketCap': 82846326784}
        res = check_coherence(info, 'MCO')
        assert res['per_share_reliable'] is True
        assert abs(res['shares_price_ratio'] - 1.0) < 0.001

    def test_adr_no_cuadra(self):
        # ATLKY real: acciones ordinarias suecas contra precio del ADS
        info = {'sharesOutstanding': 3317744716, 'currentPrice': 21.25,
                'marketCap': 103670685696}
        res = check_coherence(info, 'ATLKY')
        assert res['per_share_reliable'] is False
        assert res['shares_price_ratio'] == 0.6801
        assert 'ADR' in res['issues'][0]

    def test_datos_incompletos_no_bloquean(self):
        # Sin los tres datos no hay cuadre que hacer; no se asume lo peor
        assert check_coherence({'currentPrice': 10.0})['per_share_reliable'] is True

    def test_desviacion_pequena_tolerada(self):
        # Recompras entre el corte del dato y el precio de hoy
        info = {'sharesOutstanding': 100, 'currentPrice': 10.0, 'marketCap': 1020}
        assert check_coherence(info)['per_share_reliable'] is True


class TestFcfCrossCheck:
    def test_fcf_declarado_coherente_con_ocf_menos_capex(self):
        info = {'freeCashflow': 2579124992, 'operatingCashflow': 3319000064,
                'capitalExpenditure': -739875072}
        assert check_coherence(info)['issues'] == []

    def test_fcf_declarado_divergente_se_reporta(self):
        info = {'freeCashflow': 9000000000, 'operatingCashflow': 3319000064,
                'capitalExpenditure': -739875072}
        res = check_coherence(info, 'X')
        assert any('derivado' in i for i in res['issues'])
        # Divergencia se reporta pero no invalida los ratios por acción
        assert res['per_share_reliable'] is True


class _FakeStock:
    def __init__(self, cashflow=None):
        self.cashflow = cashflow if cashflow is not None else pd.DataFrame()
        self.financials = pd.DataFrame()
        self.balance_sheet = pd.DataFrame()


class TestDeriveFromStatements:
    def test_rellena_desde_el_estado_de_flujos(self):
        cf = pd.DataFrame(
            {pd.Timestamp('2025-12-31'): [25972000768.0, -3000000.0]},
            index=['Free Cash Flow', 'Capital Expenditure'],
        )
        info, filled = derive_from_statements(_FakeStock(cf), {'freeCashflow': None})
        assert info['freeCashflow'] == 25972000768.0
        assert 'freeCashflow' in filled

    def test_no_toca_lo_que_ya_existe(self):
        cf = pd.DataFrame({pd.Timestamp('2025-12-31'): [999.0]}, index=['Free Cash Flow'])
        info, filled = derive_from_statements(_FakeStock(cf), {'freeCashflow': 123.0})
        assert info['freeCashflow'] == 123.0 and filled == []

    def test_deriva_fcf_de_ocf_menos_capex(self):
        cf = pd.DataFrame(
            {pd.Timestamp('2025-12-31'): [3319000064.0, -739875072.0]},
            index=['Operating Cash Flow', 'Capital Expenditure'],
        )
        info, filled = derive_from_statements(_FakeStock(cf), {'freeCashflow': None})
        assert info['freeCashflow'] == 3319000064.0 - 739875072.0
        assert any('derivado' in f for f in filled)

    def test_estados_vacios_no_rompen(self):
        info, filled = derive_from_statements(_FakeStock(), {'freeCashflow': None})
        assert info['freeCashflow'] is None and filled == []


class TestElFcfDelEstadoDeFlujosManda:
    """`freeCashflow` de yfinance es un campo calculado por ellos, y se desvía.

    Medido el 17-sep-2026:
        YUM   declarado   833M  ·  operativo-capex  1.679M   (la MITAD)
        MCD   declarado 6.262M  ·  operativo-capex  7.761M   (-19%)
        CBOE  declarado   678M  ·  operativo-capex  1.874M

    Con 833M el FCF yield de YUM salía 2,22% cuando el real es 4,48%, y el DCF
    partía de la mitad del flujo — por eso decía «un 5,7% cara» mientras el
    modelo de P/E decía «+73,7% barata». Los dos modelos se contradecían porque
    los dos tenían el input roto, y el sistema respondía descartando los dos.

    `check_coherence` YA detectaba la discrepancia y la imprimía; luego se usaba
    el dato malo igualmente. Detectar sin actuar no sirve de nada.
    """

    def _stock(self, ocf_trim, capex_trim):
        import pandas as pd
        cols = pd.to_datetime(['2026-06-30', '2026-03-31', '2025-12-31', '2025-09-30'])
        qc = pd.DataFrame([ocf_trim, capex_trim], columns=cols,
                          index=['Operating Cash Flow', 'Capital Expenditure'])

        class _S:
            quarterly_cashflow = qc
            cashflow = pd.DataFrame()
            financials = pd.DataFrame()
            balance_sheet = pd.DataFrame()
        return _S()

    def test_el_caso_yum(self):
        st = self._stock([507e6, 416e6, 617e6, 543e6], [-100e6, -75e6, -135e6, -94e6])
        info, filled = derive_from_statements(st, {'freeCashflow': 833.25e6})
        assert info['freeCashflow'] == 1679e6
        assert any('833' in f for f in filled), 'el cambio tiene que quedar dicho'

    def test_tambien_cuando_el_desvio_es_pequeno(self):
        """MCD se colaba por poco: 19% de desvío contra un umbral del 25%, y
        seguía valorándose con un flujo un quinto más bajo del que genera."""
        st = self._stock([2807e6, 2412e6, 2697e6, 3428e6], [-831e6, -682e6, -1059e6, -1011e6])
        info, _ = derive_from_statements(st, {'freeCashflow': 6262e6})
        assert info['freeCashflow'] == 7761e6

    def test_suma_cuatro_trimestres_no_coge_el_ultimo(self):
        """El valor «más reciente» de un estado trimestral es un trimestre
        suelto, no un año."""
        st = self._stock([500e6]*4, [-100e6]*4)
        info, _ = derive_from_statements(st, {'freeCashflow': None})
        assert info['freeCashflow'] == 1600e6

    def test_con_menos_de_cuatro_trimestres_no_se_inventa_un_ttm(self):
        import pandas as pd
        cols = pd.to_datetime(['2026-06-30', '2026-03-31'])
        qc = pd.DataFrame([[500e6, 400e6], [-100e6, -80e6]], columns=cols,
                          index=['Operating Cash Flow', 'Capital Expenditure'])

        class _S:
            quarterly_cashflow = qc
            cashflow = pd.DataFrame()
            financials = pd.DataFrame()
            balance_sheet = pd.DataFrame()
        info, _ = derive_from_statements(_S(), {'freeCashflow': 900e6})
        assert info['freeCashflow'] == 900e6, 'sin TTM se respeta lo que había'


class TestElCapitalCirculanteNoEsFlujoDelNegocio:
    """Un movimiento de balance no es dinero que genere la empresa.

    Medido el 17-sep-2026 sobre el último año fiscal:

        CBOE   flujo 1.753M   circulante  +529M  (+30%)   -> lo INFLA
        V      flujo 23.059M  circulante -15.172M (-66%)  -> lo DEPRIME
        ADP    flujo  5.441M  circulante  -1.106M (-20%)

    Con el circulante de CBOE dentro, su FCF yield salía 6,04% cuando el real
    ronda el 4-5%, y parecía crecer al 27,6% cuando sus ingresos crecen al
    6,0%. Sobre eso la recomendé como el mejor candidato del día.

    Se toma el MENOR de los dos: al que se lo infla se le quita, y al que se lo
    deprime no se le regala un flujo que no ha entrado en caja.
    """

    def _stock(self, ocf, capex, wc):
        import pandas as pd
        cols = pd.to_datetime(['2026-06-30', '2026-03-31', '2025-12-31', '2025-09-30'])
        filas = {'Operating Cash Flow': ocf, 'Capital Expenditure': capex}
        if wc is not None:
            filas['Change In Working Capital'] = wc
        qc = pd.DataFrame(list(filas.values()), columns=cols, index=list(filas))

        class _S:
            quarterly_cashflow = qc
            cashflow = pd.DataFrame()
            financials = pd.DataFrame()
            balance_sheet = pd.DataFrame()
        return _S()

    def test_cuando_el_circulante_infla_se_quita(self):
        st = self._stock([500e6]*4, [-25e6]*4, [150e6]*4)   # +30% del flujo
        info, _ = derive_from_statements(st, {'freeCashflow': None})
        assert info['freeCashflow'] == (2000e6 - 600e6 - 100e6)

    def test_cuando_el_circulante_deprime_no_se_regala(self):
        """Visa: el circulante le resta 15.172M. Sumárselo daría un FCF que no
        ha entrado en caja."""
        st = self._stock([500e6]*4, [-25e6]*4, [-150e6]*4)
        info, _ = derive_from_statements(st, {'freeCashflow': None})
        assert info['freeCashflow'] == (2000e6 - 100e6)

    def test_sin_el_dato_de_circulante_se_usa_el_fcf_normal(self):
        st = self._stock([500e6]*4, [-25e6]*4, None)
        info, _ = derive_from_statements(st, {'freeCashflow': None})
        assert info['freeCashflow'] == (2000e6 - 100e6)


class TestFlujoYCapexDelMismoPeriodo:
    """El FCF restaba la inversión del último ejercicio al flujo de doce meses.

    17-nov-2026, con la inversión en IA disparada: GOOG salía con 88.150 M de
    FCF (yield 2,58 %) cuando en doce meses fueron 19.700 M, y AMZN con 36.500 M
    cuando su último ejercicio dio 7.700 M. El revisor lo vio porque el resumen
    de why_cheap citaba las cifras buenas.
    """

    def _stock(self, trimestres, anual):
        import pandas as pd
        qc = pd.DataFrame([[o for o, _ in trimestres.values()], [c for _, c in trimestres.values()]],
                          columns=pd.to_datetime(list(trimestres)),
                          index=['Operating Cash Flow', 'Capital Expenditure'])
        cf = pd.DataFrame([[o for o, _ in anual.values()], [c for _, c in anual.values()]],
                          columns=pd.to_datetime(list(anual)),
                          index=['Operating Cash Flow', 'Capital Expenditure'])

        class _S:
            quarterly_cashflow = qc
            cashflow = cf
            financials = pd.DataFrame()
            balance_sheet = pd.DataFrame()
        return _S()

    def test_capex_que_se_dispara_cuenta_el_de_doce_meses(self):
        from fundamental_scorer import fcf_fiable
        st = self._stock({'2026-09-30': (42.3e9, -51.4e9), '2026-06-30': (39.1e9, -44.9e9),
                          '2026-03-31': (45.8e9, -35.7e9), '2025-12-31': (52.4e9, -27.9e9)},
                         {'2025-12-31': (164.7e9, -91.4e9)})
        info, _ = derive_from_statements(st, {'operatingCashflow': 179.55e9, 'marketCap': 3.41e12})
        assert info['fcfPeriodo'] == 'ttm'
        assert fcf_fiable(info) == pytest.approx(179.6e9 - 159.9e9)

    def test_con_un_trimestre_vacio_el_par_es_del_ultimo_ejercicio(self):
        from fundamental_scorer import fcf_fiable
        st = self._stock({'2026-09-30': (42.4e9, -77.3e9), '2026-03-31': (26.0e9, -44.2e9),
                          '2025-12-31': (54.5e9, -39.5e9), '2025-09-30': (35.5e9, -35.1e9)},
                         {'2025-12-31': (139.5e9, -131.8e9), '2024-12-31': (115.9e9, -83.0e9)})
        info, _ = derive_from_statements(st, {'operatingCashflow': 168.3e9})
        assert info['fcfPeriodo'] == 'anual'
        assert fcf_fiable(info) == pytest.approx(139.5e9 - 131.8e9), 'no 168,3 menos 131,8'

    def test_lo_que_yahoo_no_tiene_lo_pone_la_sec(self, monkeypatch):
        """AMZN, 31-dic-2026: se quedaba con el ejercicio 2025 (+7.700 M) y va por -46.900."""
        import financial_cross_check as fcc
        from fundamental_scorer import fcf_fiable
        pedidos = []
        monkeypatch.setattr(fcc, 'flujo_al_dia', lambda t, f, c, h, hoy: pedidos.append((t, f, c, str(h)[:10])) or
                            (168.3e9, -215.192e9, pd.Timestamp('2026-09-30').date()))
        st = self._stock({}, {'2025-12-31': (139.514e9, -131.819e9)})
        st.ticker = 'AMZN'
        info, _ = derive_from_statements(st, {'operatingCashflow': 168.3e9})
        assert pedidos == [('AMZN', 139.514e9, -131.819e9, '2025-12-31')]
        assert info['fcfHasta'] == '2026-09-30' and info['fcfPeriodo'] == 'ttm'
        assert fcf_fiable(info) == pytest.approx(-46.892e9) == info['freeCashflow']

    def _con_inmovilizado(self, trimestres, anual):
        """Como `_stock`, con la compra de inmovilizado: trimestres {fecha: (flujo, capex, inmovilizado)}."""
        st = self._stock({f: (o, c) for f, (o, c, _) in trimestres.items()}, anual)
        st.quarterly_cashflow.loc['Purchase Of PPE'] = [p for _, _, p in trimestres.values()]
        return st

    def test_un_capex_que_no_es_inversion_no_cuenta(self):
        """BSX: los días que Yahoo traía su segundo trimestre de 2026, con 1.865 M de
        capex y 215 de inmovilizado, la caja libre bajaba de 3.400 a 1.500 M."""
        from fundamental_scorer import fcf_fiable
        st = self._con_inmovilizado(
            {'2026-09-30': (1048e6, -251e6, -180e6), '2026-06-30': (1474e6, -1865e6, -215e6),
             '2026-03-31': (348e6, -177e6, -177e6), '2025-12-31': (1364e6, -425e6, -351e6)},
            {'2025-12-31': (4534e6, -1130e6)})
        info, _ = derive_from_statements(st, {'operatingCashflow': 4234e6, 'marketCap': 65e9})
        assert info['fcfPeriodo'] == 'anual'
        assert fcf_fiable(info) == pytest.approx(4534e6 - 1130e6)

    def test_un_capex_algo_mayor_que_el_inmovilizado_es_lo_normal(self):
        """Software capitalizado y demás: hasta el doble sigue siendo inversión."""
        from fundamental_scorer import fcf_fiable
        st = self._con_inmovilizado({f: (1000e6, -260e6, -200e6) for f in
                                     ('2026-09-30', '2026-06-30', '2026-03-31', '2025-12-31')},
                                    {'2025-12-31': (3800e6, -900e6)})
        info, _ = derive_from_statements(st, {'operatingCashflow': 4000e6})
        assert info['fcfPeriodo'] == 'ttm' and fcf_fiable(info) == pytest.approx(4000e6 - 1040e6)

    def test_el_ejercicio_es_el_mismo_para_los_dos_datos(self):
        from fundamental_scorer import fcf_fiable
        st = self._stock({}, {'2025-12-31': (139.5e9, float('nan')), '2024-12-31': (115.9e9, -83.0e9)})
        info, _ = derive_from_statements(st, {'operatingCashflow': 168.3e9})
        assert fcf_fiable(info) == pytest.approx(115.9e9 - 83.0e9)

    def test_la_regla_del_dcf_mira_el_mismo_par(self):
        """Con el capex de doce meses, GOOG gasta el 89 % del flujo en invertir:
        lo que queda no es lo que gana el dueño."""
        from fundamental_scorer import dcf_aplicable
        st = self._stock({'2026-09-30': (42.3e9, -51.4e9), '2026-06-30': (39.1e9, -44.9e9),
                          '2026-03-31': (45.8e9, -35.7e9), '2025-12-31': (52.4e9, -27.9e9)},
                         {'2025-12-31': (164.7e9, -91.4e9)})
        info, _ = derive_from_statements(st, {'operatingCashflow': 179.55e9})
        assert dcf_aplicable(info)[0] is False


def test_con_ventas_usa_operating_revenue_si_yahoo_no_da_total_revenue():
    """7-dic-2026: Yahoo dejó de dar «Total Revenue» y las 172 empresas se quedaron
    sin crecimiento de ventas; la puerta echaba a 51 por «sin dato de ventas»."""
    import pandas as pd
    from financial_cross_check import con_ventas, mismo_periodo_hace
    fechas = pd.to_datetime(['2026-09-30', '2026-06-30', '2025-09-30'])
    q = pd.DataFrame([[110.0, 105.0, 100.0], [20.0, 19.0, 18.0]],
                     index=['Operating Revenue', 'Operating Income'], columns=fechas)
    r = con_ventas(q)
    assert mismo_periodo_hace(r.loc['Total Revenue']) == (110.0, 100.0)
    assert 'Total Revenue' not in q.index                       # no muta la entrada
    viejo = q.rename(index={'Operating Revenue': 'Total Revenue'})
    assert con_ventas(viejo) is viejo                           # si ya está, no se toca
    assert con_ventas(None) is None and con_ventas(pd.DataFrame()).empty
