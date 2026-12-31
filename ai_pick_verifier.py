#!/usr/bin/env python3
"""
AI Pick Verifier — Claude revisa la ficha de cada recomendación antes de que
salga a la lista o a Telegram.

Es la segunda capa. La primera (data_integrity) son rangos fijos y coge lo
imposible; esta coge lo *incoherente*, que ninguna regla fija anticipa: un score
alto sostenido por fundamentales flojos, un "suelo confirmado" con el precio bajo
la MA200, un múltiplo que no cuadra con el sector, una cifra que huele a error de
unidad o de divisa.

REGLA INNEGOCIABLE: Claude NO aporta ni un solo número. Solo juzga si la ficha
que se le enseña es coherente consigo misma. Pedirle a un modelo el FCF de una
empresa es pedirle que se lo invente, y ese es justo el problema que venimos a
resolver — los datos salen de yfinance o no salen.

Si la API no está disponible el pipeline sigue (fail-open) y lo dice: bloquear
toda la lista porque falta una API key sería peor que publicarla, ya que
data_integrity ya ha filtrado lo imposible.
"""
from __future__ import annotations

import json
from typing import Any

from groq_utils import CLAUDE_HAIKU, claude_chat

# Por encima de esta proporción de fichas bloqueadas, el sospechoso es el
# formato de la ficha, no la lista de valores.
BLOQUEO_MASIVO = 0.25

# Campos que se le enseñan al verificador. Solo lectura: ninguno se sustituye
# con lo que responda.
FICHA_FIELDS = (
    'ticker', 'company_name', 'sector', 'industry', 'current_price',
    'fundamental_score', 'piotroski_score',
    'analyst_upside_pct', 'target_price_dcf_upside_pct', 'target_price_pe_upside_pct',
    'upside_triangulated_pct', 'upside_divergence',
    'modelos_dispersion_pts', 'modelos_acuerdo',
    'upside_requiere_verificacion',
    # Por qué falta un modelo propio. Sin esto, el 25-nov-2026 sacó a ADBE por
    # «DCF +102 % contra analistas +15 %, sin modelos_acuerdo»: el P/E no estaba
    # porque daba +192 % y el código no lo publica, y eso no se le decía.
    'pe_sin_ancla_motivo', 'dcf_no_aplicable',
    # Para poder juzgar si un descuento grande es real: si los ingresos
    # crecen, el mercado puede estar castigando un miedo y no un deterioro.
    'revenue_growth_pct', 'rev_growth_yoy', 'ventas_anual_pct',
    'per_norm', 'per_mediana_10a', 'per_z',
    'fcf_yield_pct', 'ebit_ev_yield', 'peg_ratio', 'dividend_yield_pct',
    'proximity_to_52w_high', 'relative_strength_6m',
    'entry_readiness', 'entry_readiness_reason', 'ma_filter_pass', 'ma_filter_reason',
    'tech_stage', 'trend_direction', 'price_currency', 'financial_currency',
)

SYSTEM = """Eres un auditor de datos financieros. Tu único trabajo es decidir si la
ficha de un valor es COHERENTE CONSIGO MISMA.

NO aportas datos. NO corriges cifras. NO estimas valores que falten. Si un dato no
está, eso en sí mismo puede ser un problema que señalas, pero jamás lo rellenas.

Buscas exactamente esto:
- Cifras imposibles o que sugieren error de unidad/divisa (FCF yield de dos
  dígitos altos, múltiplos absurdos, ratios que solo cuadran con otro factor de
  escala como 10, 100 o un tipo de cambio).
- Contradicciones internas: un texto que afirma algo que otro campo desmiente
  (p.ej. "sobre MA200 ascendente" cuando el filtro de medias dice lo contrario,
  o "suelo confirmado" con tendencia lateral o bajista).
- Valoraciones que se contradicen entre sí sin que nada lo señale.

Qué NO es un problema (contrato de la ficha, respétalo):
- `modelos_acuerdo` compara los dos modelos PROPIOS entre sí (DCF contra P/E).
  `upside_divergence` compara el analista contra esos modelos. Miden cosas
  distintas: que una diga COHERENTES y la otra ALTA no es una contradicción.
- Cuando `modelos_acuerdo` es CONTRADICEN, `upside_triangulated_pct` viene
  vacío A PROPÓSITO, y el propio campo lo explica. No hay valor verdadero entre
  «un 50% barata» y «un 45% cara», así que no se publica ninguno. Eso es el
  sistema funcionando, no un dato que falte.
- Un campo ausente de la ficha es un dato que no se pudo obtener. Señálalo solo
  si su ausencia invalida la recomendación, no por estar ausente.
- Si falta el objetivo por P/E o el DCF, `pe_sin_ancla_motivo` o `dcf_no_aplicable`
  dicen por qué, y entonces `modelos_acuerdo` va vacío: con un solo modelo propio no
  hay dos que comparar. Que ese modelo y el analista difieran mucho es justo lo que
  mide `upside_divergence`, no una avería.
- `upside_triangulated_pct` es la MEDIANA de las valoraciones que hay (analista, DCF
  y P/E). Si falta una, es la de las otras dos, es decir, su punto medio: la que
  falta no está dentro, ni de forma implícita.
- `modelos_acuerdo` DISPERSOS quiere decir que DCF y P/E ven los dos barata (o los dos
  cara), con distinta fuerza: ya va señalado con ese campo y con `modelos_dispersion_pts`.
  Que el analista quede entre los dos es lo normal, no una contradicción: los dos modelos
  propios lo SOSTIENEN (ADSK, 31-dic-2026: DCF +20,5 %, analistas +42 %, P/E +70,2 %).
- `ma_filter_pass` y la tendencia del precio dicen cómo va la acción, no si la valoración
  cuadra: una empresa barata suele venir de caer. No son un problema por sí mismos.

Cuando `upside_requiere_verificacion` es verdadero, el analista ve un descuento
grande (>=30%). Eso NO es motivo de rechazo por sí solo: puede ser la
oportunidad, y puede ser una trampa. Lo que se te pide es mirar si la propia
ficha lo sostiene o lo desmiente:
- lo SOSTIENE si los ingresos siguen creciendo, el margen aguanta y los
  modelos propios no lo contradicen — un negocio que factura y crece con el
  precio hundido es un descuento, no una avería;
- lo DESMIENTE si el crecimiento se ha dado la vuelta, el margen se hunde o
  los múltiplos solo cuadran con un beneficio que la ficha no enseña.
Marca BLOCK solo en el segundo caso, y di cuál de los dos ves.

Severidad:
- "BLOCK": el dato es erróneo o la contradicción invalida la recomendación.
- "WARN": llamativo pero defendible.
- "OK": la ficha es coherente.

Respondes SOLO con un JSON válido, sin markdown ni explicación fuera del JSON:
{"resultados": [{"ticker": "XXX", "veredicto": "OK|WARN|BLOCK", "problemas": ["..."]}]}"""


# Vacíos que son una DECISIÓN, no un dato que falte. Sin esto el auditor los
# lee como avería y bloquea la ficha: el 17-sep-2026 sacó de la lista a BR
# (87,8/100, la segunda mejor), MSFT, MA, COST, V, INTU y cinco más — once de
# veinticinco fichas— todas con el mismo motivo, «upside_triangulated_pct es
# NaN pero modelos_acuerdo dice CONTRADICEN». Y tenía razón en que el hueco
# estaba: lo que no sabía es que lo pusimos nosotros a propósito.
_VACIO_DELIBERADO = {
    'upside_triangulated_pct': (
        lambda r: str(r.get('modelos_acuerdo') or '') == 'CONTRADICEN',
        'sin triangular a propósito: DCF y P/E se contradicen en el signo y su '
        'mediana no estimaría nada',
    ),
}


def _es_nan(v) -> bool:
    return isinstance(v, float) and v != v


def _ficha(row: dict) -> dict:
    ficha = {}
    for k in FICHA_FIELDS:
        v = row.get(k)
        if v is None or v == '' or _es_nan(v):
            # Un NaN no puede ir tal cual: `json.dumps` lo escribe como el
            # literal NaN, que no es JSON válido, y el modelo lo ve como un
            # agujero sin explicar.
            regla = _VACIO_DELIBERADO.get(k)
            if regla and regla[0](row):
                ficha[k] = regla[1]
            continue
        ficha[k] = v
    return ficha


def verify_picks(rows: list[dict], model: str = CLAUDE_HAIKU,
                 max_picks: int = 25) -> dict[str, dict[str, Any]]:
    """Verifica una lista de picks. Devuelve {ticker: {veredicto, problemas}}.

    Un ticker ausente del resultado es un ticker sin verificar (API caída,
    respuesta ilegible): el consumidor lo trata como no verificado, no como
    aprobado ni como rechazado.
    """
    if not rows:
        return {}

    fichas = [_ficha(r) for r in rows[:max_picks]]
    prompt = (
        'Audita la coherencia de estas fichas. Una entrada por ticker en el JSON '
        'de salida, con el mismo ticker que recibes.\n\n'
        + json.dumps(fichas, ensure_ascii=False, default=str)
    )

    raw = claude_chat(
        [{'role': 'user', 'content': prompt}],
        model=model, system=SYSTEM, max_tokens=6000, temperature=0.0,
    )
    if not raw:
        print('   ⚠️  Verificador IA no disponible — se publica solo con el guard determinista')
        return {}

    try:
        text = raw.strip()
        if text.startswith('```'):
            text = text.split('```')[1].lstrip('json').strip()
        data = json.loads(text)
    except (ValueError, IndexError) as e:
        print(f'   ⚠️  Respuesta del verificador ilegible ({e}) — no se bloquea nada por ello')
        return {}

    out: dict[str, dict[str, Any]] = {}
    for item in data.get('resultados', []):
        ticker = str(item.get('ticker', '')).upper()
        if not ticker:
            continue
        veredicto = str(item.get('veredicto', 'OK')).upper()
        if veredicto not in ('OK', 'WARN', 'BLOCK'):
            veredicto = 'WARN'
        out[ticker] = {'veredicto': veredicto, 'problemas': item.get('problemas', [])}

    n_block = sum(1 for v in out.values() if v['veredicto'] == 'BLOCK')
    n_warn  = sum(1 for v in out.values() if v['veredicto'] == 'WARN')
    print(f'   🤖 Verificador IA: {len(out)} fichas · {n_block} bloqueadas · {n_warn} con avisos')
    if out and n_block / len(out) >= BLOQUEO_MASIVO:
        # Once de veinticinco el 17-sep-2026, y las once por el mismo motivo:
        # no eran once empresas malas, era un campo de la ficha mal explicado.
        # Cuando se bloquea a este ritmo, sospecha de la ficha antes que de los
        # valores.
        print(f'   🔔 ATENCIÓN: bloqueado el {n_block / len(out):.0%} de la lista. '
              f'Cuando el auditor veta a este ritmo suele fallar la FICHA, no los valores '
              f'— mira si el motivo se repite.')
    for t, v in out.items():
        if v['veredicto'] != 'OK':
            for p in v['problemas'][:2]:
                print(f"      {'🚫' if v['veredicto'] == 'BLOCK' else '⚠️ '} {t}: {p}")
    return out


def motivo_del_bloqueo(verdicts: dict[str, dict], ticker: str) -> str:
    """Las dos primeras pegas del verificador, en una línea."""
    return ' · '.join(str(x) for x in (verdicts.get(str(ticker).upper(), {}).get('problemas') or [])[:2])


def bloquear_salvo_prioridad(df, verdicts: dict[str, dict]):
    """(df, sacadas, en_revision): lo que el verificador marca BLOCK sale de la lista,
    salvo una PRIORIDAD, que se queda con su pega en `en_revision`.

    El usuario (1-dic-2026), tras ver a ADBE desaparecer dos días sueltos por pegas a
    la ficha, no al dato: que se enseñe marcada y que se abra una incidencia (lo hace
    revisor_nocturno). Lo demás sigue fail-closed, como se decidió el 25-ago.
    """
    df, bloqueadas = apply_verdicts(df, verdicts, block_only=False)
    df = df.copy()
    df['en_revision'] = ''
    if not bloqueadas or df.empty:
        return df, [], []
    tickers = df['ticker'].astype(str).str.upper()
    grupo = df['value_grupo'].astype(str) if 'value_grupo' in df.columns else ''
    bloqueada = tickers.isin(bloqueadas)
    revisar = bloqueada & (grupo == 'PRIORIDAD')
    df.loc[revisar, 'en_revision'] = [motivo_del_bloqueo(verdicts, t) for t in tickers[revisar]]
    return (df[~(bloqueada & ~revisar)].copy(), sorted(tickers[bloqueada & ~revisar]), sorted(tickers[revisar]))


def apply_verdicts(df, verdicts: dict[str, dict], block_only: bool = True):
    """Quita del DataFrame los tickers que la IA marcó BLOCK.

    Lo no verificado se queda: la IA veta, no autoriza. Así una caída de la API
    nunca vacía la lista.
    """
    if df is None or df.empty or not verdicts:
        return df, []
    blocked = [t for t, v in verdicts.items() if v['veredicto'] == 'BLOCK']
    if not blocked:
        return df, []
    if block_only:
        keep = ~df['ticker'].astype(str).str.upper().isin(blocked)
        return df[keep].copy(), blocked
    return df, blocked
