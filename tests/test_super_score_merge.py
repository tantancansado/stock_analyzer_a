"""Regresión del merge de _merge_scores.

Del 8-may al 3-jul-2026, _load_vcp_scores renombraba 'precio' →
'current_price' y el merge con fundamental_df (que ya trae current_price)
producía current_price_x/_y SIN current_price a secas. Consecuencias en
cascada, todas silenciosas: ai_quality_filter crasheaba a diario (KeyError
'current_price' bajo continue-on-error → value_opportunities_filtered.csv
congelado 8 semanas), el R:R no se calculaba, y portfolio_tracker descartaba
todas las señales US VALUE (price=0).
"""
import sys
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from super_score_integrator import SuperScoreIntegrator  # noqa: E402


def _integrator():
    with patch.object(SuperScoreIntegrator, '__init__', lambda self: None):
        return SuperScoreIntegrator()


def _base_frames():
    vcp = pd.DataFrame({
        'ticker': ['AAA', 'BBB'],
        'vcp_score': [80.0, 60.0],
        'vcp_price': [10.0, 20.0],
    })
    fund = pd.DataFrame({
        'ticker': ['AAA', 'CCC'],
        'fundamental_score': [70.0, 65.0],
        'current_price': [11.0, 30.0],
    })
    empty = pd.DataFrame()
    return vcp, fund, empty


def test_merge_produces_single_current_price():
    integ = _integrator()
    vcp, fund, empty = _base_frames()
    result = integ._merge_scores(vcp, empty, fund, empty)

    assert 'current_price' in result.columns
    assert 'current_price_x' not in result.columns
    assert 'current_price_y' not in result.columns
    assert 'vcp_price' not in result.columns


def test_fundamental_price_wins_and_vcp_fills_gaps():
    integ = _integrator()
    vcp, fund, empty = _base_frames()
    result = integ._merge_scores(vcp, empty, fund, empty).set_index('ticker')

    # AAA está en ambos → manda el precio de fundamentals (11.0, no 10.0)
    assert result.loc['AAA', 'current_price'] == 11.0
    # BBB es VCP-only → rellena con vcp_price
    assert result.loc['BBB', 'current_price'] == 20.0
    # CCC es fundamental-only
    assert result.loc['CCC', 'current_price'] == 30.0


def test_upside_triangulation_flags_divergence():
    """Caso real UBER 3-jul-2026: analistas +36.3, DCF -38.4, P/E -47.5 —
    los modelos propios contradecían al sell-side y nada lo señalaba."""
    from super_score_integrator import add_upside_triangulation
    df = pd.DataFrame({
        'ticker': ['UBER', 'KO', 'NODCF'],
        'analyst_upside_pct': [36.3, 15.0, 12.0],
        'target_price_dcf_upside_pct': [-38.4, 10.0, None],
        'target_price_pe_upside_pct': [-47.5, 18.0, None],
    })
    out = add_upside_triangulation(df).set_index('ticker')

    assert out.loc['UBER', 'upside_divergence'] == 'ALTA'
    assert out.loc['UBER', 'upside_triangulated_pct'] == -38.4  # mediana de las 3
    # KO: analistas 15 vs mediana propia 14 → sin divergencia
    assert out.loc['KO', 'upside_divergence'] == ''
    # Sin modelos propios → sin flag (no inventar)
    assert out.loc['NODCF', 'upside_divergence'] == ''
    # ...y sin triangulado: devolver el upside del analista como si fuera la
    # mediana de tres fuentes sería inventarse la triangulación
    assert pd.isna(out.loc['NODCF', 'upside_triangulated_pct'])


def test_broken_currency_models_are_discarded():
    """ADR con divisa sin convertir: ATLKY 31-jul-2026 daba DCF +569.9% y
    P/E -72.2% sobre el mismo precio. Ninguno de los dos vale."""
    from super_score_integrator import add_upside_triangulation
    df = pd.DataFrame({
        'ticker': ['ATLKY', 'SANE'],
        'analyst_upside_pct': [22.5, 22.5],
        # SANE llevaba DCF +30 y P/E −72,2, que se contradicen en el SIGNO —
        # y desde el 16-sep-2026 eso anula la triangulación igual que la anula
        # no tener ningún modelo válido (ver test_modelos_que_se_contradicen).
        # Para seguir probando lo que este test quiere probar —que el vecino
        # con los dos modelos EN RANGO se evalúa con normalidad— los dos
        # apuntan ahora al mismo lado.
        'target_price_dcf_upside_pct': [569.9, -10.0],
        'target_price_pe_upside_pct': [-72.2, -72.2],
        'price_currency': ['USD', 'USD'],
        'financial_currency': ['SEK', 'USD'],
    })
    out = add_upside_triangulation(df).set_index('ticker')

    # El DCF delira → se invalidan ambos modelos, no queda veredicto
    assert out.loc['ATLKY', 'upside_divergence'] == ''
    assert pd.isna(out.loc['ATLKY', 'upside_triangulated_pct'])
    # El de al lado tiene los dos modelos en rango y de acuerdo en el signo:
    # se evalúa con normalidad (analista 22.5 vs mediana propia -41.1)
    assert out.loc['SANE', 'upside_divergence'] == 'ALTA'
    assert out.loc['SANE', 'upside_triangulated_pct'] == -10.0


def test_entry_readiness_classifier():
    from technical_filter import _entry_readiness

    assert _entry_readiness('stage4', 'downtrend', -30, True)[0] == 'ESPERAR'
    assert _entry_readiness('stage1', 'downtrend', 5, True)[0] == 'ESPERAR'   # trend manda
    assert _entry_readiness('stage2', 'uptrend', 5, True)[0] == 'ENTRADA'
    assert _entry_readiness('stage2', 'uptrend', -30, True)[0] == 'VIGILAR'   # RS débil
    assert _entry_readiness('stage3', 'uptrend', 10, True)[0] == 'VIGILAR'    # extendida
    assert _entry_readiness('stage1', 'sideways', None, True)[0] == 'VIGILAR' # base
    # Caso MCO/TT/AI.PA 31-jul-2026: sobre MA200 pero medias sin apilar —
    # tech_stage decía stage2 y el filtro de medias lo desmentía
    assert _entry_readiness('stage2', 'sideways', -9.8, False)[0] == 'VIGILAR'


def test_ml_prob_label_anchored_to_50pct():
    """Una probabilidad por debajo del 50% no puede etiquetarse ALTA."""
    from ml_win_predictor import _prob_label

    assert _prob_label(0.476) == 'MEDIA'   # NDAQ, antes salía ALTA
    assert _prob_label(0.492) == 'MEDIA'   # EXPN.L, antes ALTA
    assert _prob_label(0.62) == 'ALTA'
    assert _prob_label(0.31) == 'BAJA'     # antes MEDIA


def test_collision_coalesce_belt_and_braces():
    """Si otro loader vuelve a colisionar en current_price, el coalesce lo salva."""
    integ = _integrator()
    vcp = pd.DataFrame({
        'ticker': ['AAA'],
        'vcp_score': [80.0],
        'current_price': [10.0],  # colisión deliberada (el bug original)
    })
    fund = pd.DataFrame({
        'ticker': ['AAA'],
        'fundamental_score': [70.0],
        'current_price': [11.0],
    })
    empty = pd.DataFrame()
    result = integ._merge_scores(vcp, empty, fund, empty)

    assert 'current_price' in result.columns
    assert 'current_price_x' not in result.columns
    assert 'current_price_y' not in result.columns
    assert result.iloc[0]['current_price'] == 11.0


def test_el_motivo_del_timing_no_afirma_una_pendiente_que_no_ha_mirado():
    """«En caída (bajo MA200 descendente)» se emitía sin comprobar la pendiente.

    `_compute_tech_stage` calculaba `ma200_trending_up` pero solo lo usaba en la
    rama de «precio POR ENCIMA de la MA200». Debajo, todo era stage4, subiera o
    bajara la media — y el motivo afirmaba «descendente».

    CBOE el 16-sep-2026: cotizaba un 6% por debajo de una MA200 que subía un
    1,6% en el mes y un 4,5% en el trimestre. El veredicto (ESPERAR) es el
    mismo —el tracker midió esa banda con esta definición y no hay muestra para
    separar los dos casos— pero lo que se le dice al usuario no puede ser falso:
    una caída con la media girada a la baja y una corrección brusca dentro de
    una tendencia intacta no son la misma situación.
    """
    from technical_filter import _entry_readiness

    caida, motivo_caida = _entry_readiness('stage4', 'sideways', -10, False)
    correc, motivo_correc = _entry_readiness('stage4_ma_alcista', 'sideways', -10, False)

    assert caida == correc == 'ESPERAR', 'el veredicto no cambia: no hay muestra para separarlos'
    assert 'descendente' in motivo_caida
    assert 'descendente' not in motivo_correc, 'no se afirma una pendiente que aquí sube'
    assert 'sigue subiendo' in motivo_correc


def test_bajo_una_ma200_que_sube_no_se_clasifica_como_caida():
    import numpy as np
    import pandas as pd

    from technical_filter import _compute_tech_stage

    # Tendencia alcista larga y un desplome reciente: la MA200 sigue subiendo
    # porque arrastra 200 sesiones, pero el precio ya está por debajo.
    subida = np.linspace(100, 300, 240)
    desplome = np.linspace(300, 195, 20)
    close = pd.Series(np.concatenate([subida, desplome]))
    precio = float(close.iloc[-1])
    ma200_4sem = float(close.rolling(200).mean().iloc[-21])
    ma200_hoy = float(close.rolling(200).mean().iloc[-1])
    assert precio < ma200_hoy and ma200_hoy > ma200_4sem, 'el caso que se quiere probar'

    etapa = _compute_tech_stage(close, precio, ma200_4sem,
                                pct_from_52w_high=-35.0, pct_from_52w_low=60.0)
    assert etapa == 'stage4_ma_alcista', etapa


class TestSinHistoricoNoHayTiming:
    """El 15-sep-2026 la lista europea ENTERA salió con timing inventado.

    34 de 34 filas con `stage1` / `sideways` / `VIGILAR`, y con RS, ATR y
    distancia al máximo todos nulos — la firma de un `_fetch_history` que
    devolvió pocas filas. El 16 seguían 31 de 33. Dos días publicando
    «VIGILAR — construyendo base (lateral), espera la reconquista de las
    medias» sobre acciones cuyo precio no se había podido descargar.

    La causa: `_compute_tech_stage` devolvía "stage1" cuando faltaba histórico.
    Pero stage1 es una etapa REAL de Weinstein, así que el fallo salía como un
    diagnóstico legítimo y `_entry_readiness` le ponía una frase con criterio.
    """

    def test_sin_histórico_la_etapa_es_desconocida_no_stage1(self):
        import numpy as np
        import pandas as pd

        from technical_filter import _compute_tech_stage
        corta = pd.Series(np.linspace(100, 120, 45))
        etapa = _compute_tech_stage(corta, 120.0, None, -5.0, 20.0)
        assert etapa == 'unknown', \
            'stage1 es una etapa real: usarla de comodín convierte un fallo en un diagnóstico'

    def test_sin_etapa_no_se_emite_veredicto(self):
        from technical_filter import _entry_readiness
        veredicto, motivo = _entry_readiness('unknown', 'sideways', None, False)
        assert veredicto is None
        assert 'histórico' in motivo.lower()

    def test_la_rama_por_defecto_sigue_funcionando_para_etapas_reales(self):
        """El arreglo no debe tragarse los casos legítimos."""
        from technical_filter import _entry_readiness
        assert _entry_readiness('stage2', 'uptrend', 5.0, True)[0] == 'ENTRADA'
        assert _entry_readiness('stage1', 'sideways', 5.0, False)[0] == 'VIGILAR'
        assert _entry_readiness('stage4', 'downtrend', -30, False)[0] == 'ESPERAR'

    def test_no_se_publica_media_ficha(self):
        """Con menos sesiones de las que necesita la MA200 y su pendiente, se
        marca `insufficient_data` en vez de rellenar lo que se pueda y dejar el
        resto en blanco."""
        import inspect

        import technical_filter as tf
        fuente = inspect.getsource(tf.compute_technical_signals)
        assert 'len(close) < 220' in fuente, \
            '220 = lo que necesitan la MA200 (200) y su pendiente a 4 semanas (21)'


def test_modelos_altos_con_misma_divisa_triangulan():
    """17-dic-2026: con la cotización y las cuentas en la misma divisa, un modelo
    propio por encima de +200 % es lo barata que está (INTU: DCF +205,5, P/E +252,
    analistas +32) y cuenta como valoración propia."""
    from super_score_integrator import add_upside_triangulation
    from value_bands import recorrido_propio, respaldo_propio
    df = pd.DataFrame({'ticker': ['INTU'], 'analyst_upside_pct': [32.0],
                       'target_price_dcf_upside_pct': [205.5], 'target_price_pe_upside_pct': [252.0],
                       'price_currency': ['USD'], 'financial_currency': ['USD']})
    out = add_upside_triangulation(df)
    assert out.loc[0, 'upside_triangulated_pct'] == 205.5
    assert out.loc[0, 'upside_divergence'] == ''
    assert bool(respaldo_propio(out).iloc[0])
    assert recorrido_propio(out).iloc[0] > 200
