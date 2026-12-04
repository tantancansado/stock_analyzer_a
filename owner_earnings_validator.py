#!/usr/bin/env python3
"""
Owner Earnings Validator — IA doble-check sobre docs/owner_earnings_batch.json.

Valida:
  1. Calidad del dato subyacente (FCF, shares, supuestos)
  2. Corrección de la tesis implícita (BUY/WATCH/AVOID)

Modelo: openai/gpt-oss-120b (Groq) — llama-3.3-70b-versatile retirado 16-ago-2026.
Razonamiento: español, 2-3 frases.
"""
from __future__ import annotations

import argparse
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import pandas as pd
from groq import Groq

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
MODEL = "openai/gpt-oss-120b"

INPUT_PATH = Path("docs/owner_earnings_batch.json")
OUT_CSV = Path("docs/owner_earnings_ai_validated.csv")
OUT_JSON = Path("docs/owner_earnings_ai_validated.json")

RATE_LIMIT_SECONDS = 1.0

ADJUSTMENT_MATRIX = {
    ("RELIABLE",   "BUY"):    8,
    ("RELIABLE",   "WATCH"):  2,
    ("RELIABLE",   "AVOID"): -8,
    ("MIXED",      "BUY"):    3,
    ("MIXED",      "WATCH"):  0,
    ("MIXED",      "AVOID"): -5,
}


def compute_adjustment(data_quality: str, thesis_verdict: str) -> int:
    dq = (data_quality or "").upper()
    tv = (thesis_verdict or "").upper()
    if tv == "INSUFFICIENT":
        return 0
    if dq == "UNRELIABLE":
        return -10
    return ADJUSTMENT_MATRIX.get((dq, tv), 0)


def format_verdict(data_quality: str, thesis_verdict: str, adjustment: int) -> str:
    dq = (data_quality or "").upper()
    tv = (thesis_verdict or "").upper()
    sign = f"+{adjustment}" if adjustment > 0 else f"{adjustment}"
    return f"{dq}/{tv} ({sign})"


def _fmt(v, digits: int = 2) -> str:
    if v is None:
        return "n/d"
    try:
        return f"{float(v):.{digits}f}"
    except (TypeError, ValueError):
        return "n/d"


def _signal_from_upside(upside_pct: Optional[float]) -> str:
    if upside_pct is None:
        return "NO_DATA"
    if upside_pct >= 15:
        return "BUY"
    if upside_pct >= 0:
        return "WATCH"
    if upside_pct >= -20:
        return "HOLD"
    return "AVOID"


def build_prompt(oe: dict) -> str:
    ticker = oe.get("ticker", "?")
    company = oe.get("company_name", "")
    price = oe.get("current_price")
    mc = oe.get("market_cap")
    tev = oe.get("tev")

    hist_fcf = oe.get("historical_fcf", {}) or {}
    hist_years = sorted(hist_fcf.keys(), reverse=True)[:5]
    hist_fcf_str = ", ".join(f"{y}: {_fmt(hist_fcf[y], 1)}" for y in hist_years) or "n/d"

    fwd_fcf = oe.get("forward_fcf", {}) or {}
    fwd_years = sorted(fwd_fcf.keys())
    fwd_str_parts = []
    for y in fwd_years:
        f = fwd_fcf[y] or {}
        proj_flag = " (proyectado sin consenso)" if f.get("projected") else ""
        fwd_str_parts.append(f"{y}: FCF {_fmt(f.get('fcf'), 1)}M / {_fmt(f.get('fcf_per_share'), 2)}/sh{proj_flag}")
    fwd_str = " | ".join(fwd_str_parts) or "n/d"

    red_flags = oe.get("red_flags", []) or []
    rf_lines = []
    for rf in red_flags[:6]:
        rf_lines.append(f"- [{rf.get('severity','?').upper()}] {rf.get('msg','')}")
    rf_str = "\n".join(rf_lines) if rf_lines else "- ninguna"

    bp = oe.get("buy_price")
    ep = oe.get("exit_price")
    ey = oe.get("exit_year")
    yrs = oe.get("years_to_exit")
    up = oe.get("upside_pct")
    sm = oe.get("safety_margin_pct")
    tr = oe.get("target_return_pct")
    med_evfcf = oe.get("median_ev_fcf")
    ev_fcf_tgt = oe.get("ev_fcf_target")
    ntm_yield = oe.get("ntm_fcf_yield_pct")
    capex_pct = oe.get("capex_pct_sales_median")

    hist_roic = oe.get("historical_roic", {}) or {}
    last_roic_yr = max(hist_roic.keys()) if hist_roic else None
    roic_pct = hist_roic[last_roic_yr].get("roic_pct") if last_roic_yr else None

    implied_signal = oe.get("signal") or _signal_from_upside(up)

    pci = oe.get("price_consistency_issue")
    consistency_block = ""
    if pci:
        consistency_block = f"""
⚠ ANÁLISIS A FONDO REQUERIDO — INCONSISTENCIA DE PRECIO/CAPITALIZACIÓN

La cap. de mercado implícita (precio de cotización × acciones en circulación)
es ${pci.get('implied_mc'):,.0f}M, pero TIKR reporta la cap. de mercado de la
empresa en ${pci.get('stated_mc'):,.0f}M — un ratio de {pci.get('ratio')}x
entre ambas. Esto no es un matiz menor: significa que el precio de cotización
y los datos fundamentales (FCF, EPS, etc. de más arriba) casi con toda
seguridad están en bases distintas — divisa no convertida (típico en ADRs no
patrocinados, donde TIKR guarda los fundamentales en la divisa nativa de la
empresa pero cotiza en USD), un ratio de ADR sin resolver (ej. 1 ADR = X
acciones ordinarias), o una clase de acciones distinta a la que cotiza.

Antes de evaluar nada más, razona en tu campo "reasoning":
1. ¿Cuál es la causa más probable del ratio {pci.get('ratio')}x (divisa,
   ratio de ADR, clase de acciones, otra)? Si puedes, estima el factor de
   conversión aproximado que explicaría el ratio.
2. Con esa lectura, ¿el negocio subyacente (fundamentales, no las cifras de
   valoración ya anuladas) parece sólido en su divisa nativa, o hay señales
   de deterioro real más allá del problema de datos?

Por este motivo, buy_price/upside_pct/safety_margin_pct del modelo se han
puesto a null — no hay cifra de valoración que evaluar, solo la fiabilidad
del dato. data_quality debe ser UNRELIABLE salvo que tengas una razón de
peso para pensar que, pese al ratio, el resto de cifras SÍ son coherentes
entre sí (explica por qué en ese caso). thesis_verdict debe ser INSUFFICIENT.
"""

    conversion_block = ""
    cv = oe.get("conversion_divisa")
    if cv:
        conversion_block = f"""
NOTA DE DIVISA: las cuentas de esta empresa están en {cv.get('de')} y por acción
ordinaria; el precio de cotización es el de un ADR en {cv.get('a')} (1 ADR =
1/{cv.get('adr_por_accion'):g} acción ordinaria, tipo de cambio {cv.get('fx')}).
buy_price, exit_price y los precios objetivo YA están convertidos a esa base,
así que son comparables con el precio. El resto de cifras (FCF, EPS, market
cap, deuda, FCF por acción) siguen en {cv.get('de')} y por acción ordinaria:
no las tomes por un desajuste, es la conversión. Ya se ha comprobado que el
ratio de ADR cuadra con el market cap de TIKR.
"""

    minoritarios_block = ""
    pct_min = oe.get("fcf_minoritarios_pct")
    if pct_min:
        minoritarios_block = f"""
AVISO — SOCIOS MINORITARIOS: aproximadamente el {pct_min:.0f}% del FCF de arriba
se reparte a socios minoritarios de filiales consolidadas (p. ej. médicos
socios de centros quirúrgicos) y NO es del accionista. Las cifras de FCF y el
precio de compra del modelo van en bruto, así que están sobrestimados en esa
proporción. Tenlo en cuenta en la tesis; no lo trates como un dato malo por sí
solo (data_quality no baja por esto).
"""

    return f"""Eres un analista VALUE/GARP (estilo Lynch). Valida un modelo de Owner Earnings (FCF-based) para determinar SI el dato es fiable y SI la tesis implícita es correcta.

TICKER: {ticker} — {company}
Precio actual: {_fmt(price)} | Market cap: {_fmt(mc, 0)}M | TEV: {_fmt(tev, 0)}M
{consistency_block}{conversion_block}{minoritarios_block}
FCF histórico (M):
{hist_fcf_str}

FCF forward (consenso / proyección):
{fwd_str}

Supuestos valoración:
- Target return anual: {_fmt(tr, 1)}%
- EV/FCF mediana histórica: {_fmt(med_evfcf, 1)}x
- EV/FCF target aplicado: {_fmt(ev_fcf_tgt, 1)}x
- NTM FCF yield: {_fmt(ntm_yield, 1)}%
- CapEx/Sales mediana: {_fmt(capex_pct, 1)}%
- ROIC último año: {_fmt(roic_pct, 1)}%

Resultado modelo:
- Precio compra (para {_fmt(tr, 1)}% anual): {_fmt(bp)}
- Exit {ey} ({yrs} años): {_fmt(ep)}
- Upside vs precio actual: {_fmt(up, 1)}%
- Margen de seguridad: {_fmt(sm, 1)}%
- Tesis implícita: {implied_signal}

Red flags detectadas:
{rf_str}

EVALÚA DOS COSAS INDEPENDIENTES:

1. data_quality — ¿Es fiable el dato subyacente?
   - RELIABLE: FCF coherente, shares razonables, histórico ≥3 años, red flags leves
   - MIXED: algún dato dudoso (FCF volátil, forward sin consenso, sector difícil de modelar por FCF)
   - UNRELIABLE: dato sospechoso o inadecuado para este modelo (bancos/REITs/ADRs con FCF extraño, histórico <2 años, FCF negativo persistente sin contexto, o la inconsistencia de precio/capitalización de arriba si aplica). Si UNRELIABLE el modelo NO sirve para decidir.

2. thesis_verdict — Dado el dato, ¿la tesis {implied_signal} es correcta?
   - BUY: upside sólido con margen de seguridad y fundamentales que lo respaldan
   - WATCH: cerca del fair value, esperar mejor precio
   - AVOID: sobrevalorado o red flags graves
   - INSUFFICIENT: no hay suficiente información para opinar

Responde SOLO con JSON (sin markdown):
{{"data_quality": "RELIABLE"|"MIXED"|"UNRELIABLE", "thesis_verdict": "BUY"|"WATCH"|"AVOID"|"INSUFFICIENT", "reasoning": "{'4-6 frases en español: causa probable del ratio + estado del negocio en su divisa nativa' if pci else '2-3 frases en español'}", "confidence": 0-100}}"""


def _default_result() -> dict:
    return {
        "data_quality": "MIXED",
        "thesis_verdict": "INSUFFICIENT",
        "reasoning": "IA no pudo validar",
        "confidence": 0,
    }


def validate_one(client: Groq, oe: dict) -> dict:
    prompt = build_prompt(oe)
    # Análisis a fondo: cuando hay inconsistencia de precio/capitalización el
    # razonamiento pedido es más largo (causa probable + estado del negocio
    # en su divisa nativa), no las 2-3 frases estándar — dale más margen.
    max_tokens = 500 if oe.get("price_consistency_issue") else 300
    try:
        from groq_utils import groq_chat as _groq_chat
        resp = _groq_chat(
            client,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=max_tokens,
            response_format={"type": "json_object"},
        )
        text = resp.choices[0].message.content.strip()
        if "```" in text:
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
            text = text.strip()
        parsed = json.loads(text)
        dq = str(parsed.get("data_quality", "MIXED")).upper()
        tv = str(parsed.get("thesis_verdict", "INSUFFICIENT")).upper()
        if dq not in {"RELIABLE", "MIXED", "UNRELIABLE"}:
            dq = "MIXED"
        if tv not in {"BUY", "WATCH", "AVOID", "INSUFFICIENT"}:
            tv = "INSUFFICIENT"
        try:
            conf = int(parsed.get("confidence", 0))
        except (TypeError, ValueError):
            conf = 0
        conf = max(0, min(100, conf))
        reasoning = str(parsed.get("reasoning", "")).strip() or "Sin razonamiento"
        return {
            "data_quality": dq,
            "thesis_verdict": tv,
            "reasoning": reasoning,
            "confidence": conf,
        }
    except Exception as e:
        print(f"   ⚠️  {oe.get('ticker','?')}: fallback ({e})")
        return _default_result()


def load_batch() -> list[dict]:
    if not INPUT_PATH.exists():
        raise FileNotFoundError(f"{INPUT_PATH} no existe. Ejecuta owner_earnings.py primero.")
    raw = json.loads(INPUT_PATH.read_text())
    return raw.get("results", []) or []


# Cuánto puede pasar sin revalidar aunque las cuentas no cambien: por si cambia el
# criterio del validador. Y lo que no está en la lista guarda su veredicto lo mismo.
REVALIDAR_CADA_DIAS = 30
LISTA = Path("docs/value_opportunities.csv")
# La entrada lleva el precio del día, así que la huella del fichero entero cambiaba
# cada día y se volvían a preguntar las 180 empresas: 21 de los 55 minutos del cálculo
# crítico (4-dic-2026). Lo que se usa del veredicto, si la caja libre es fiable, no
# depende del precio.
CAMPOS_DE_PRECIO = {"current_price", "market_cap", "tev", "ntm_fcf_yield_pct", "ntm_pe", "ntm_ev_ebitda",
                    "upside_pct", "safety_margin_pct", "signal", "price_consistency_issue"}


def _huella_ticker(oe: dict) -> str:
    """Huella de las cuentas de una empresa, sin lo que cambia con el precio."""
    import hashlib
    crudo = json.dumps({k: v for k, v in oe.items() if k not in CAMPOS_DE_PRECIO}, sort_keys=True, default=str)
    return hashlib.sha256(crudo.encode()).hexdigest()[:16]


def _de_la_lista() -> set[str] | None:
    """Las empresas de la lista de Value US de hoy, que es donde el veredicto se usa."""
    try:
        return set(pd.read_csv(LISTA, usecols=["ticker"])["ticker"].astype(str).str.upper())
    except (OSError, ValueError):
        return None


def _previos() -> dict:
    try:
        previo = json.loads(OUT_JSON.read_text())
    except (OSError, ValueError):
        return {}
    return (previo.get("results") or {}) if previo.get("model") == MODEL else {}


def que_validar(results: list[dict], previos: dict, lista: set[str] | None,
                ahora: datetime) -> tuple[list[dict], dict]:
    """(lo que hay que preguntar, lo que sirve de antes).

    Se pregunta por una empresa de la lista si sus cuentas cambiaron o su veredicto
    tiene más de REVALIDAR_CADA_DIAS. Las de fuera de la lista no se preguntan:
    conservan el veredicto anterior mientras no caduque. Sin lista, todas cuentan
    como de la lista.
    """
    preguntar, sirven = [], {}
    for oe in results:
        t = str(oe.get("ticker", "")).upper()
        prev = previos.get(t) or {}
        try:
            cuando = datetime.fromisoformat(str(prev.get("validated_at")))
            if cuando.tzinfo is None:
                cuando = cuando.replace(tzinfo=timezone.utc)
            vigente = (ahora - cuando).days <= REVALIDAR_CADA_DIAS
        except ValueError:
            vigente = False
        en_lista = lista is None or t in lista
        if vigente and (not en_lista or prev.get("huella") == _huella_ticker(oe)):
            sirven[t] = prev
        elif en_lista:
            preguntar.append(oe)
    return preguntar, sirven


def run(ticker_filter: Optional[str] = None, dry_run: bool = False,
        forzar: bool = False) -> None:
    results = load_batch()

    sirven: dict = {}
    if not forzar and not ticker_filter:
        lista = _de_la_lista()
        if lista is None:
            print(f"⚠️  Sin {LISTA}: se valida todo el universo")
        results, sirven = que_validar(results, _previos(), lista, datetime.now(timezone.utc))
        print(f"   {len(sirven)} veredictos siguen valiendo · {len(results)} por preguntar")
    if ticker_filter:
        results = [r for r in results if r.get("ticker", "").upper() == ticker_filter.upper()]
        # Validar una sola no borra el veredicto de las demás.
        sirven = {k: v for k, v in _previos().items() if k != ticker_filter.upper()}
        if not results:
            print(f"❌ Ticker {ticker_filter} no encontrado en {INPUT_PATH}")
            return

    if not results and sirven and not dry_run:
        _escribir([], dict(sirven))
        return
    if not GROQ_API_KEY:
        print("❌ GROQ_API_KEY no definido — abortando")
        return

    client = Groq(api_key=GROQ_API_KEY)

    print(f"🤖 Validando {len(results)} tickers con {MODEL}")
    print(f"   Rate limit: {RATE_LIMIT_SECONDS}s entre llamadas")
    print("-" * 80)

    validated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows: list[dict] = []
    by_ticker: dict[str, dict] = {}

    for i, oe in enumerate(results):
        ticker = oe.get("ticker", "?")
        result = validate_one(client, oe)
        adj = compute_adjustment(result["data_quality"], result["thesis_verdict"])
        verdict_str = format_verdict(result["data_quality"], result["thesis_verdict"], adj)
        row = {
            "ticker": ticker,
            "data_quality": result["data_quality"],
            "thesis_verdict": result["thesis_verdict"],
            "reasoning": result["reasoning"],
            "confidence": result["confidence"],
            "score_adjustment": adj,
            "validated_at": validated_at,
        }
        rows.append(row)
        by_ticker[ticker] = {
            "data_quality": result["data_quality"],
            "thesis_verdict": result["thesis_verdict"],
            "reasoning": result["reasoning"],
            "confidence": result["confidence"],
            "score_adjustment": adj,
            "oe_ai_verdict": verdict_str,
            "validated_at": validated_at,
            "huella": _huella_ticker(oe),
        }

        emoji = {"RELIABLE": "🟢", "MIXED": "🟡", "UNRELIABLE": "🔴"}.get(result["data_quality"], "⚪")
        print(f"{emoji} {ticker:<8} {verdict_str:<28} conf={result['confidence']:>3}  {result['reasoning'][:80]}")

        if i < len(results) - 1:
            time.sleep(RATE_LIMIT_SECONDS)

    print("-" * 80)
    summary = pd.DataFrame(rows)
    if not summary.empty:
        print("Resumen calidad datos:", dict(summary["data_quality"].value_counts()))
        print("Resumen tesis:        ", dict(summary["thesis_verdict"].value_counts()))
        print(f"Ajuste medio: {summary['score_adjustment'].mean():+.2f} pts")

    if dry_run:
        print("\n💡 dry-run — no se escriben archivos")
        return

    _escribir(rows, {**sirven, **by_ticker})


def _escribir(rows: list[dict], by_ticker: dict) -> None:
    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    columnas = ["ticker", "data_quality", "thesis_verdict", "reasoning", "confidence", "score_adjustment", "validated_at"]
    pd.DataFrame([{"ticker": t, **{c: r.get(c) for c in columnas[1:]}} for t, r in sorted(by_ticker.items())],
                 columns=columnas).to_csv(OUT_CSV, index=False)
    OUT_JSON.write_text(json.dumps({
        "model": MODEL,
        "validated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "total": len(by_ticker),
        "preguntados_hoy": len(rows),
        "results": by_ticker,
    }, ensure_ascii=False, indent=2))
    print(f"\n💾 CSV:  {OUT_CSV}")
    print(f"💾 JSON: {OUT_JSON}")


def main():
    parser = argparse.ArgumentParser(description="AI validator para owner_earnings_batch.json")
    parser.add_argument("--ticker", type=str, default=None, help="Validar un único ticker")
    parser.add_argument("--dry-run", action="store_true", help="No escribir archivos de salida")
    parser.add_argument("--force", action="store_true",
                        help="Revalidar aunque la entrada no haya cambiado")
    args = parser.parse_args()
    run(ticker_filter=args.ticker, dry_run=args.dry_run, forzar=args.force)


if __name__ == "__main__":
    main()
