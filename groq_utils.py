"""
AI API helpers: Groq (free, with model fallback) + Anthropic Claude (paid).

Groq fallback chain on 429 rate_limit_exceeded:
  1. openai/gpt-oss-120b   (primary)
  2. openai/gpt-oss-20b    (fallback — separate quota)

31-ago-2026: la cadena entera apuntaba a modelos ya retirados por Groq —
llama-3.3-70b-versatile y llama-3.1-8b-instant murieron el 16-ago-2026,
meta-llama/llama-4-scout-17b-16e-instruct el 17-jul-2026, y el "último
recurso" llama-3.1-70b-specdec llevaba MUERTO DESDE ENERO DE 2025 (su propio
reemplazo recomendado, llama-3.3-70b-specdec, también está deprecado desde
abr-2025 — una cadena de reemplazos apuntando unos a otros, todos muertos).
Se vio en el log del pipeline del 27-ago-2026: "404 model_not_found" para
varios tickers EU/asiáticos. Reemplazo verificado contra
console.groq.com/docs/deprecations, no adivinado — se quita el tercer nivel
de fallback en vez de perseguir otro reemplazo de un reemplazo ya muerto.

Claude usage by task:
  - thesis_generator: Haiku 4.5  (~$5.5/mes for ~40k output tokens/day)
  - cerebro exits + daily_plan:  Sonnet 4.6 (~$1.5/mes for ~1.5k output tokens/day)
"""
from __future__ import annotations
import os
import time
import logging
from typing import Any

logger = logging.getLogger(__name__)

PRIMARY_MODEL   = "openai/gpt-oss-120b"
FALLBACK_MODELS = [
    "openai/gpt-oss-20b",         # separate quota bucket del primario
]

# Modelo con cupo separado del primario, para diversificar cuando el
# primario está agotado — no puede ser el mismo que PRIMARY_MODEL o pierde
# el sentido de tener un segundo nivel.
#
# El 17-sep-2026 este nombre estaba caducado (`qwen3.6-27b`) y Groq devolvía
# 404 model_not_found en CADA llamada. Efecto: el gate europeo excluyó los 32
# picks —«no pude verificar» es exclusión, por diseño fail-closed— y
# `european_value_opportunities_filtered.csv` se publicó con la cabecera y
# nada más. El sistema lo dijo con todas las letras en el log («25 NO
# EVALUADOS, no rechazados: esto es una avería») y nadie lo leyó.
#
# Un nombre de modelo caduca sin avisar: los proveedores los retiran. Por eso
# la cadena de respaldo de abajo importa más que el nombre de arriba.
SCOUT_PRIMARY  = "qwen/qwen3.8-27b"
SCOUT_FALLBACK = ["openai/gpt-oss-20b", PRIMARY_MODEL]


def _is_rate_limit(exc: Exception) -> bool:
    msg = str(exc)
    return "rate_limit_exceeded" in msg or "429" in msg


# Todos los modelos de la cadena (gpt-oss y qwen3) son de RAZONAMIENTO: los
# tokens de pensamiento salen del mismo presupuesto que la respuesta. Con
# `response_format=json_object` y un tope corto, el razonamiento se come el
# presupuesto entero y la generación sale VACÍA -> Groq devuelve 400
# `json_validate_failed` con `failed_generation: ''`. El 11-sep-2026 eso
# rompía 8 pasos del pipeline a la vez (203 llamadas en un solo run) y el
# gate europeo al 100% (0/33). Es el mismo bug que max_tokens=300 con Sonnet 5
# en ai_quality_filter, con otro proveedor.
#
# Se ataca por los dos lados: se baja el razonamiento al mínimo que cada
# modelo admite y se garantiza suelo de presupuesto para el JSON.
#
# OJO con el valor: los dos grupos aceptan conjuntos DISTINTOS y disjuntos
# (docs de Groq, /docs/reasoning). Mandar el del otro grupo es un 400:
#   qwen3.6-27b  -> solo "none" | "default"          (NO acepta low/medium/high)
#   gpt-oss 20b/120b -> solo "low" | "medium" | "high"   (NO acepta "none")
# Como groq_chat hace fallback qwen -> gpt-oss sobre la marcha, el valor se
# resuelve por modelo dentro del bucle, nunca una sola vez fuera.
_ESFUERZO_MINIMO = {'qwen': 'none', 'openai/gpt-oss': 'low'}


def _es_modelo_inexistente(exc: Exception) -> bool:
    """404 model_not_found: el nombre ha caducado, no es un fallo pasajero.

    Se distingue del rate-limit a propósito: ante un 429 tiene sentido esperar
    y reintentar con el mismo modelo; ante un 404 no, hay que saltar al
    siguiente de la cadena ya. Mezclarlos fue lo que dejó la lista europea
    vacía un día entero.
    """
    msg = str(exc)
    return 'model_not_found' in msg or 'does not exist' in msg

# Suelo cuando se pide JSON. Groq documenta 1024 como tope por defecto para
# tareas de razonamiento; se deja margen por encima. No cuesta nada: lo que
# no se genera, no se gasta.
MIN_TOKENS_JSON = 2048


def _esfuerzo_para(modelo: str) -> str | None:
    """Mínimo razonamiento que ACEPTA este modelo, o None si no se reconoce.

    Fail-safe hacia no mandar el parámetro: un modelo desconocido se queda
    como está (lento pero funcionando) en vez de comerse un 400 por un valor
    que no admite.
    """
    for prefijo, valor in _ESFUERZO_MINIMO.items():
        if modelo.startswith(prefijo):
            return valor
    return None


def groq_chat(
    client,
    messages: list[dict],
    model: str = PRIMARY_MODEL,
    max_tokens: int = 500,
    temperature: float = 0.3,
    response_format: dict | None = None,
    fallback_chain: list[str] | None = None,
) -> Any:
    """
    Calls client.chat.completions.create with automatic model fallback on 429.

    Returns the raw response object (same as the Groq SDK).
    Raises the last exception if all models are exhausted.
    """
    if fallback_chain is None:
        fallback_chain = FALLBACK_MODELS if model == PRIMARY_MODEL else SCOUT_FALLBACK

    models_to_try = [model] + [m for m in fallback_chain if m != model]

    last_exc: Exception | None = None
    for attempt, m in enumerate(models_to_try):
        try:
            kwargs: dict[str, Any] = dict(
                model=m,
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature,
            )
            if response_format:
                kwargs["response_format"] = response_format
                # Ver _ESFUERZO_MINIMO: sin esto el JSON no cabe.
                kwargs["max_tokens"] = max(max_tokens, MIN_TOKENS_JSON)
                esfuerzo = _esfuerzo_para(m)
                if esfuerzo:
                    kwargs["reasoning_effort"] = esfuerzo
            resp = client.chat.completions.create(**kwargs)
            if attempt > 0:
                logger.warning("groq_chat: used fallback model %s (primary %s exhausted)", m, model)
                print(f"  ⚡ Groq fallback: {model} → {m}")
            return resp
        except Exception as exc:
            last_exc = exc
            if _is_rate_limit(exc):
                print(f"  ⚠️  {m} rate-limited — {'trying next model' if attempt + 1 < len(models_to_try) else 'all models exhausted'}")
                time.sleep(1)
                continue
            # Un nombre de modelo caducado TAMBIÉN pasa al siguiente. Antes se
            # propagaba como cualquier otro error, así que la cadena de
            # respaldo no servía de nada justo en el caso para el que existe:
            # el 17-sep-2026 `qwen3.6-27b` dejó de existir y las 32 llamadas
            # del gate europeo murieron con el mismo 404 sin llegar a probar
            # gpt-oss. La lista europea se publicó vacía.
            if _es_modelo_inexistente(exc):
                print(f"  ⚠️  {m} ya no existe en Groq (404) — "
                      f"{'probando el siguiente' if attempt + 1 < len(models_to_try) else 'no queda ninguno'}")
                continue
            raise  # non-rate-limit error → propagate immediately

    raise last_exc  # type: ignore[misc]


# ── Anthropic Claude helpers ──────────────────────────────────────────────────

CLAUDE_HAIKU   = "claude-haiku-4-5"
CLAUDE_SONNET  = "claude-sonnet-5"
CLAUDE_OPUS    = "claude-opus-5"

# Estos modelos rechazan temperature/top_p/top_k con un 400 y usan adaptive
# thinking. No basta con mirar si pone "opus": Sonnet 5 también los rechaza, y
# daily_briefing.py lo usa — mandarle temperature habría hecho que el briefing
# fallara en su primer envío sin que nadie supiera por qué.
_SIN_SAMPLING = ('opus-5', 'opus-4-8', 'opus-4-7', 'sonnet-5', 'fable-5', 'mythos-5')

# En esos modelos el razonamiento gasta del mismo max_tokens que la respuesta,
# así que el tope que cada llamada calculó para su JSON se lo comía el pensar:
# el 8-sep vació el gate de VALUE y hasta el 28-oct el plan del día salía de
# reglas fijas 15 de cada 25 días, con la llamada cobrada. Quien llama dice
# cuánto ocupa la respuesta; el margen para pensar se pone aquí, una vez.
MARGEN_RAZONAMIENTO = 3000

# 'haiku-4-5' NO va en _SIN_SAMPLING — no es un tercer "sonnet-5 más". El
# 31-ago-2026 se metió ahí porque rechazaba temperature (log del 27-ago:
# "unexpected keyword argument 'temperature'"), pero el 2-sep-2026 salió que
# TAMPOCO acepta `thinking: adaptive`: "Error code: 400 - adaptive thinking
# is not supported on this model". No pertenece a NINGUNO de los dos grupos
# — hay que llamarlo sin mandar ninguno de los dos parámetros. Costó 96
# picks de VALUE excluidos de golpe (81 de ellos por este bug, no por datos
# dudosos de verdad) antes de que se detectara — arreglar un 400 sin
# confirmar la causa exacta contra la doc de Anthropic creó uno nuevo.
#
# Confirmado el 8-sep contra la tabla de drift de la API: "adaptive" solo
# existe en modelos 4.6+; los pre-4.6 (Haiku 4.5 lo es) que soportan
# thinking usan el formato viejo `{type: "enabled", budget_tokens: N}" — eso
# explica el 400 del 2-sep sin ambigüedad. No se añade ese formato aquí
# porque ai_pick_verifier no necesita extended thinking (es una
# clasificación corta, no razonamiento largo); pedirlo sería complejidad sin
# beneficio y un cuarto sitio donde el parámetro puede volver a romperse.
# Sin temperature explícita, Haiku usa su default (1.0 en vez de 0.3) —
# algo menos determinista, precio aceptable por no volver a adivinar.
_SIN_CONTROL_MUESTREO = ('haiku-4-5',)

# Sin timeout el cliente espera 10 minutos por petición, y claude_chat corre
# dentro de pasos críticos del pipeline (ai_pick_verifier). Ver el incidente
# del 3-ago-2026: 75 min de job agotados por llamadas sin acotar.
_TIMEOUT_SEG = 120.0

_anthropic_client = None

# Por qué el último claude_chat devolvió None (None si fue bien). Deja a quien
# llama distinguir un fallo transitorio ('timeout'/'api', se arregla solo en la
# próxima pasada) de uno estructural ('sin_clave'/'sin_presupuesto'/'sin_saldo'/
# 'cortada_pensando', accionable) y decidir si escalar en vez de adivinar.
_ULTIMO_MOTIVO_FALLO: str | None = None


def motivo_ultimo_fallo() -> str | None:
    """Clasifica el último None de claude_chat; None si la última llamada fue bien."""
    return _ULTIMO_MOTIVO_FALLO


def _get_anthropic_client():
    global _anthropic_client
    if _anthropic_client is not None:
        return _anthropic_client
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        # Único camino de claude_chat que devolvía None sin dejar rastro. El
        # 27-ago-2026 esto pasó (probablemente) en el paso de AI Quality
        # Filter mientras OTRO paso del mismo job, segundos antes, sí tenía
        # la clave — 65 picks VALUE excluidos en cascada sin ninguna pista en
        # el log de por qué. Con esta línea, la próxima vez se ve al momento.
        logger.warning("ANTHROPIC_API_KEY no está en el entorno — Claude no disponible este proceso")
        return None
    try:
        import anthropic
        _anthropic_client = anthropic.Anthropic(
            api_key=api_key, timeout=_TIMEOUT_SEG, max_retries=1)
        return _anthropic_client
    except ImportError:
        logger.warning("anthropic package not installed — Claude unavailable")
        return None
    except Exception as exc:
        logger.warning("Failed to init Anthropic client: %s", exc)
        return None


def claude_chat(
    messages: list[dict],
    model: str = CLAUDE_HAIKU,
    max_tokens: int = 800,
    temperature: float = 0.3,
    system: str | None = None,
    esencial: bool = False,
    esfuerzo: str | None = None,
    timeout: float | None = None,
) -> str | None:
    """
    Calls Anthropic Messages API. Returns text content or None on failure.

    `esfuerzo` (low/medium/high) acota cuánto piensa un modelo de adaptive
    thinking. Sin él piensa lo que quiera y puede gastar el max_tokens entero
    sin escribir la respuesta: el revisor nocturno del 13-nov-2026 se cortó en
    11.000 tokens sin una línea, y el aviso decía «presupuesto, crédito o API».

    messages: list of {"role": "user"|"assistant", "content": "..."}
    system:   optional system prompt (Anthropic separates it from messages)

    Los modelos de _SIN_SAMPLING rechazan `temperature` con un 400 y usan
    adaptive thinking; los de _SIN_CONTROL_MUESTREO (Haiku 4.5) rechazan
    AMBOS y no llevan ninguno de los dos; el resto (Sonnet 4.6 y anteriores)
    siguen aceptando `temperature`. Se decide por lista explícita y no por
    "¿pone opus?", porque Sonnet 5 también la rechaza.
    """
    global _ULTIMO_MOTIVO_FALLO
    client = _get_anthropic_client()
    if client is None:
        _ULTIMO_MOTIVO_FALLO = 'sin_clave'
        return None
    # Tope de gasto mensual. `esencial` deja pasar el briefing diario aunque
    # quede poco margen: es el único mensaje del día y perderlo se nota.
    from claude_budget import hay_presupuesto, registrar_uso, resumen
    if not hay_presupuesto(coste_estimado=0.05, esencial=esencial):
        logger.warning("claude_chat: sin presupuesto este mes. %s", resumen())
        _ULTIMO_MOTIVO_FALLO = 'sin_presupuesto'
        return None
    modelo = model.lower()
    sin_sampling = any(m in modelo for m in _SIN_SAMPLING)
    sin_control_muestreo = any(m in modelo for m in _SIN_CONTROL_MUESTREO)
    try:
        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens + MARGEN_RAZONAMIENTO if sin_sampling else max_tokens,
            "messages": messages,
        }
        if sin_sampling:
            kwargs["thinking"] = {"type": "adaptive"}
            if esfuerzo:
                kwargs["output_config"] = {"effort": esfuerzo}
        elif not sin_control_muestreo:
            kwargs["temperature"] = temperature
        if system:
            kwargs["system"] = system
        # Timeout por llamada: el revisor nocturno hace una generación larga
        # (lista entera + 16k tokens + pensamiento) para la que 120s se queda
        # corto; en el paso crítico (ai_pick_verifier) 120s es lo que protege el
        # job. with_options no muta el cliente compartido, crea una copia.
        cliente = client.with_options(timeout=timeout) if timeout is not None else client
        resp = cliente.messages.create(**kwargs)
        registrar_uso(resp, model)
        cortada = getattr(resp, "stop_reason", None) == "max_tokens"
        if cortada:
            logger.warning("claude_chat(%s): respuesta cortada en max_tokens=%s",
                           model, kwargs["max_tokens"])
        # Con adaptive thinking los bloques de pensamiento van primero: se
        # coge el de texto, no content[0].
        text = next((b.text for b in resp.content if getattr(b, "type", None) == "text"), None)
        _ULTIMO_MOTIVO_FALLO = None if text else ('cortada_pensando' if cortada else 'api')
        return text
    except Exception as exc:
        # Devuelve None, no propaga: quien llama (ai_pick_verifier, cerebro,
        # daily_briefing) trata la ausencia de respuesta como "sin veredicto" y
        # sigue. Propagar aquí haría que una caída de la API tumbase el paso
        # crítico del pipeline, que es justo lo que pasó el 3-ago-2026.
        from claude_budget import es_error_de_credito, registrar_fallo_credito
        if es_error_de_credito(exc):
            registrar_fallo_credito(str(exc))
            logger.error("claude_chat(%s): SIN SALDO — %s", model, exc)
            _ULTIMO_MOTIVO_FALLO = 'sin_saldo'
        else:
            logger.warning("claude_chat(%s): %s", model, exc)
            es_timeout = 'timeout' in type(exc).__name__.lower() or 'timed out' in str(exc).lower()
            _ULTIMO_MOTIVO_FALLO = 'timeout' if es_timeout else 'api'
        return None
