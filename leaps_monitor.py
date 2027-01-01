#!/usr/bin/env python3
"""
LEAPS MONITOR — vigila las posiciones LEAPS guardadas y avisa por Telegram.

Lee las opciones del usuario de Supabase (personal_portfolio_positions con
asset_type='option', option_type='call') y, para cada LEAPS:
  - precio actual de la opción (cadena en vivo) y P&L vs prima pagada
  - días a vencimiento, break-even, tesis (target del analista vs break-even)
  - señales de acción y las manda a Telegram (con dedup para no repetir)

Alertas:
  🟢 TAKE-PROFIT   P&L >= +{TAKE_PROFIT_PCT}%   → asegura parte
  🔴 STOP / REVISAR P&L <= {STOP_PCT}%          → reevalúa la tesis
  🟡 ROLAR         quedan < {ROLL_DTE}d         → rola antes de que el valor temporal se acelere
  🔴 TESIS ROTA    target <= break-even, o deterioro fundamental

Escribe docs/leaps_positions_status.json para que el frontend muestre el estado.

Env: SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, SUPABASE_MONITOR_USER_ID (opcional),
     TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
"""
import html
import json
import logging
import os
import urllib.request
from datetime import date, datetime
from pathlib import Path

import leaps_analyzer as la

# El log de Actions es público y yfinance escribe en él el ticker que no encuentra.
logging.getLogger('yfinance').setLevel(logging.CRITICAL)

DOCS = Path('docs')
# PRIVADO: el repo es público. Con la cartera sincronizada desde IBKR este
# fichero llevaba tus contratos, precio medio y P&L a GitHub (27-oct-2026).
# Vive fuera de docs/ y está en .gitignore; quien lo necesite lo recalcula.
STATUS_OUT = Path('privado') / 'leaps_positions_status.json'
SENT_LOG = DOCS / '.leaps_alerts_sent.json'
OPORTUNIDADES = DOCS / 'leaps_opportunities.json'

# Clave dentro de SENT_LOG con los tickers ya anunciados que SIGUEN en la
# lista. No es un dedup por tiempo como el de las posiciones: aquí el evento
# es "aparece una oportunidad nueva", así que se avisa una vez al entrar y
# vuelve a avisarse si desaparece y reaparece semanas después.
CLAVE_OPORTUNIDADES = '_oportunidades_anunciadas'
# Tickers de la lista que ya estaban en ENTRADA la última vez que se miró: avisa
# la transición ESPERAR/VIGILAR -> ENTRADA de algo que ya se había anunciado.
CLAVE_ENTRADA = '_oportunidades_en_entrada'

ROLL_DTE        = 270     # < 9 meses → conviene rolar
TAKE_PROFIT_PCT = 50.0
STOP_PCT        = -40.0
DEDUP_DAYS      = 5
FUND_COLLAPSE   = 45.0    # fundamental_score por debajo → deterioro
DELTA_FLOOR     = 0.65    # delta por debajo → ya no es stock-replacement,
                          # es apuesta direccional (el subyacente cayó hacia
                          # el strike); decide: añadir, rolar de strike o cerrar

BOT_TOKEN = os.environ.get('TELEGRAM_BOT_TOKEN', '')
CHAT_ID   = os.environ.get('TELEGRAM_CHAT_ID', '')


# ── Supabase ──────────────────────────────────────────────────────────────────


def _huella(texto: str) -> str:
    """Huella corta e irreversible de un contrato, para el registro público."""
    import hashlib
    return 'pos-' + hashlib.sha256(texto.encode()).hexdigest()[:12]

def load_option_positions() -> list[dict]:
    """Lee las posiciones de opciones (calls) del usuario desde Supabase."""
    from supabase_positions import fetch_position_rows
    cols = 'ticker,shares,avg_price,asset_type,option_type,option_strike,option_expiry'
    rows = fetch_position_rows(cols, extra_filter='&asset_type=eq.option')
    if rows is None:
        print('  Supabase no configurado / no responde — nada que vigilar')
        return []
    out = []
    for r in rows:
        if (r.get('option_type') or '').lower() != 'call':
            continue
        if not r.get('ticker') or not r.get('option_strike') or not r.get('option_expiry'):
            continue
        out.append({
            'ticker': str(r['ticker']).upper(),
            'strike': float(r['option_strike']),
            'expiry': str(r['option_expiry'])[:10],
            'contracts': float(r.get('shares') or 1),
            'avg_price': float(r['avg_price']) if r.get('avg_price') else None,
        })
    print(f'  Supabase: {len(out)} posiciones LEAPS (call) cargadas')
    return out


# ── Precio en vivo del contrato ──────────────────────────────────────────────

def current_option_price(ticker: str, strike: float, expiry: str):
    """Devuelve (mid, bid, ask, last, iv) del contrato concreto, o (None,...)."""
    import yfinance as yf
    try:
        t = yf.Ticker(ticker)
        chain = la._fetch_with_retry(lambda: t.option_chain(expiry))
        if chain is None or chain.calls is None or chain.calls.empty:
            return None, None, None, None, None
        row = chain.calls[chain.calls['strike'] == strike]
        if row.empty:
            return None, None, None, None, None
        r = row.iloc[0]
        bid = float(r['bid'] or 0); ask = float(r['ask'] or 0); last = float(r['lastPrice'] or 0)
        mid = (bid + ask) / 2 if (bid > 0 and ask > 0) else last
        iv = float(r.get('impliedVolatility', 0) or 0) or None
        return mid, bid, ask, last, iv
    except Exception as e:
        print(f'    error al leer el precio de una opción ({type(e).__name__})')   # log público: sin decir cuál
        return None, None, None, None, None


# ── Análisis de una posición ─────────────────────────────────────────────────

def analyze_position(pos: dict, signals: dict) -> dict:
    import yfinance as yf
    t = yf.Ticker(pos['ticker'])
    spot = la._get_spot(t)
    mid, bid, ask, last, iv = current_option_price(pos['ticker'], pos['strike'], pos['expiry'])
    dte = (datetime.strptime(pos['expiry'], '%Y-%m-%d').date() - date.today()).days

    # Delta actual: si cayó bajo DELTA_FLOOR ya no replica la acción
    delta = None
    if spot and iv and dte > 0:
        try:
            delta = la.bs_call_delta(spot, pos['strike'], dte / 365.0,
                                     la.FALLBACK_RF, iv,
                                     la._get_dividend_yield(t))
        except Exception:
            delta = None
    avg = pos['avg_price']
    pnl_pct = ((mid - avg) / avg * 100) if (mid and avg) else None
    breakeven = pos['strike'] + avg if avg else None
    sig = signals.get(pos['ticker'], {})
    target = la._get_analyst_target(t, sig)
    # Tres estados, no dos. Con `fund` en NaN la cadena de comparaciones
    # daba `fund_ok = True`, porque CUALQUIER comparación con NaN es False:
    #
    #     fund is not None  → True
    #     fund != 50.0      → True
    #     fund < COLLAPSE   → False   ← aquí se caía
    #
    # O sea que «no sé cómo está el negocio» se publicaba como «el negocio
    # está bien», y un monitor cuyo único trabajo es avisar de una tesis rota
    # se quedaba callado. Desde que el scorer emite vacío cuando más de la
    # mitad del score no tiene respaldo, esto pasó a ser posible de verdad.
    fund = sig.get('fundamental_score')
    try:
        fund = float(fund) if fund is not None else None
        if fund is not None and fund != fund:      # NaN
            fund = None
    except (TypeError, ValueError):
        fund = None
    # 50.0 es el centinela de «dato ausente» del repo, no una nota mediocre.
    fund_desconocido = fund is None or fund == 50.0
    fund_roto = (not fund_desconocido) and fund < FUND_COLLAPSE

    alerts = []
    if pnl_pct is not None and pnl_pct >= TAKE_PROFIT_PCT:
        alerts.append(('TAKE_PROFIT', f'+{pnl_pct:.0f}% de ganancia — considera asegurar parte'))
    if pnl_pct is not None and pnl_pct <= STOP_PCT:
        alerts.append(('STOP', f'{pnl_pct:.0f}% — pérdida grande, reevalúa la tesis'))
    if 0 <= dte < ROLL_DTE:
        alerts.append(('ROLL', f'quedan {dte}d (<9 meses) — rola a un vencimiento más largo antes de que el valor temporal se acelere'))
    if breakeven and target and target <= breakeven:
        alerts.append(('THESIS_BREAK', f'el target del analista (${target:.0f}) ya no supera tu break-even (${breakeven:.2f}) — sin recorrido'))
    if fund_roto:
        alerts.append(('THESIS_BREAK', f'fundamental_score se ha deteriorado a {fund:.0f} — vigila el negocio'))
    elif fund_desconocido:
        # No es una alarma sobre la empresa: es que esta vigilancia concreta
        # está ciega. Callarlo daría a entender que el negocio se ha revisado
        # y está bien, que es justo lo contrario.
        alerts.append(('SIN_VIGILANCIA',
                       'sin fundamental_score utilizable: el deterioro del '
                       'negocio NO se está vigilando en esta posición'))
    if delta is not None and delta < DELTA_FLOOR:
        alerts.append(('DELTA_DRIFT',
                       f'delta {delta:.3f} (mínimo {DELTA_FLOOR}) — el LEAPS ya no replica la acción, '
                       f'es apuesta direccional: añade, rola de strike o cierra'))

    return {
        'ticker': pos['ticker'], 'strike': pos['strike'], 'expiry': pos['expiry'],
        'contracts': pos['contracts'], 'avg_price': avg,
        'spot': round(spot, 2) if spot else None,
        'current_price': round(mid, 2) if mid else None,
        'pnl_pct': round(pnl_pct, 1) if pnl_pct is not None else None,
        'delta': round(delta, 3) if delta is not None else None,
        'dte': dte, 'breakeven': round(breakeven, 2) if breakeven else None,
        'analyst_target': round(target, 2) if target else None,
        'alerts': alerts,
    }


# ── Telegram + dedup ─────────────────────────────────────────────────────────

def _load_sent() -> dict:
    try:
        return json.loads(SENT_LOG.read_text()) if SENT_LOG.exists() else {}
    except Exception:
        return {}


def _save_sent(d: dict) -> None:
    try:
        SENT_LOG.write_text(json.dumps(d, indent=2))
    except Exception as e:
        print(f'  no se pudo guardar el log de alertas: {e}')


def _send_telegram(text: str) -> None:
    if not BOT_TOKEN or not CHAT_ID:
        print('  Sin credenciales Telegram — dry run:\n' + text)
        return
    import requests
    try:
        r = requests.post(
            f'https://api.telegram.org/bot{BOT_TOKEN}/sendMessage',
            data={'chat_id': CHAT_ID, 'text': text, 'parse_mode': 'HTML',
                  'disable_web_page_preview': 'true'}, timeout=10)
        if r.ok:
            print('  Telegram enviado')
        else:
            print(f'  Telegram falló: {r.status_code} {r.text}')
    except Exception as e:
        print(f'  Telegram falló: {e}')


# SIN_VIGILANCIA no es rojo a propósito: no dice que la empresa vaya mal,
# dice que este control no puede opinar. Pintarlo de alarma sería inventar
# un juicio igual que callarlo sería inventar el contrario.
EMOJI = {'TAKE_PROFIT': '🟢', 'STOP': '🔴', 'ROLL': '🟡', 'THESIS_BREAK': '🔴',
         'DELTA_DRIFT': '🟡', 'SIN_VIGILANCIA': '⚪'}


def _bloque_oportunidades(titulo: str, lista: list) -> str:
    lista = sorted(lista, key=lambda o: o.get('opportunity_score') or 0, reverse=True)
    lineas = [f'<b>{titulo}</b>', '']
    for o in lista:
        c = o.get('recommended_contract') or {}
        tk = html.escape(str(o.get('ticker', '?')))
        strike, exp = c.get('strike'), str(c.get('expiry', ''))[:7]
        cabecera = f"<b>{tk} ${strike:.0f} {exp}</b>" if strike else f"<b>{tk}</b>"
        coste = c.get('cost_per_contract')
        if coste:
            cabecera += f" · {coste:,.0f}$".replace(',', '.')
        lineas.append(cabecera)

        sit = str(o.get('situation', '')).replace('_', ' ').capitalize()
        dmax = o.get('pct_from_52w_high')
        ctx = [x for x in (sit, f"{dmax:+.0f}% del máximo" if dmax is not None else None) if x]
        if ctx:
            lineas.append('   ' + html.escape(' · '.join(ctx)))

        be, mov, lev = c.get('breakeven'), c.get('breakeven_move_pct'), c.get('leverage')
        det = []
        if be is not None and mov is not None:
            det.append(f"Breakeven {be:.0f} (+{mov:.1f}%)")
        if lev:
            det.append(f"apalancamiento {lev:.1f}x")
        if c.get('iv_richness'):
            det.append(f"IV {html.escape(str(c['iv_richness']))}")
        if det:
            lineas.append('   ' + ' · '.join(det))

        # Sin esto el aviso presenta como oportunidad limpia una acción que la
        # propia app marca «esperar» (MCD, 1-oct-2026: bajo una MA200 que cae).
        estado = str(o.get('entry_readiness') or '').strip()
        if estado:
            motivo = str(o.get('entry_readiness_reason') or '').strip()
            linea = f"Entrada: {estado.lower()}"
            if motivo:
                linea += f" — {motivo}"
            lineas.append('   ' + html.escape(linea))
        lineas.append('')

    return '\n'.join(lineas).strip()


def _bloque_rotas(rotas: list) -> str:
    lineas = ['<b>🔻 LEAPS que ya no valen</b>', '']
    for r in rotas:
        lineas.append(f"<b>{html.escape(str(r.get('ticker', '?')))}</b> — "
                      f"{html.escape(str(r.get('motivo', '')))}")
    lineas.append('')
    lineas.append('Si lo compraste al verlo, revisa la posición.')
    return '\n'.join(lineas)


def alertar_oportunidades_nuevas(sent: dict) -> int:
    """Avisa de LEAPS que ENTRAN hoy en la lista. Devuelve cuántas.

    Hueco detectado el 10-sep-2026: de las tres cosas que el usuario quiere
    por Telegram —value nuevo, LEAPS nuevos y rebotes reales— la segunda no
    tenía alerta ninguna. `leaps_monitor` solo vigilaba posiciones ABIERTAS
    (y no tiene ninguna), y el escaneo corre a las 18:02, seis horas después
    del briefing diario, así que sus hallazgos no entraban en el único
    mensaje del día. Encontraba oportunidades y no las contaba.
    """
    try:
        datos = json.loads(OPORTUNIDADES.read_text())
    except Exception as e:
        print(f'  sin lista de oportunidades ({e})')
        return 0

    opos = datos.get('opportunities') or []
    hoy = {str(o.get('ticker')) for o in opos if o.get('ticker')}
    ya = set(sent.get(CLAVE_OPORTUNIDADES) or [])
    nuevas = [o for o in opos if str(o.get('ticker')) in (hoy - ya)]

    # Se guarda SIEMPRE la foto de hoy, aunque no haya nuevas: así los
    # tickers que se caen de la lista se olvidan y pueden volver a avisar
    # si reaparecen, en vez de quedar silenciados para siempre.
    sent[CLAVE_OPORTUNIDADES] = sorted(hoy)

    # Un LEAPS que entró en ESPERAR no vuelve a ser «nuevo» el día que por fin
    # se puede comprar, y ese es justo el aviso que importa.
    en_entrada = {str(o.get('ticker')) for o in opos
                  if str(o.get('entry_readiness') or '').upper() == 'ENTRADA'}
    ya_entrada = set(sent.get(CLAVE_ENTRADA) or [])
    ids_nuevas = {str(o.get('ticker')) for o in nuevas}
    ahora_entrables = [o for o in opos if str(o.get('ticker')) in
                       (en_entrada - ya_entrada - ids_nuevas)]
    sent[CLAVE_ENTRADA] = sorted(en_entrada)

    # Una idea publicada que hoy deja de valer porque se ha roto su tesis. Si
    # alguien la compró al verla, este es el aviso que importa.
    rotas = [r for r in (datos.get('retiradas') or []) if r.get('rompe')]

    if not nuevas and not ahora_entrables and not rotas:
        print(f'  {len(hoy)} oportunidades en lista · ninguna nueva')
        return 0

    bloques = []
    if nuevas:
        bloques.append(_bloque_oportunidades('🚀 LEAPS nuevos', nuevas))
    if ahora_entrables:
        bloques.append(_bloque_oportunidades('🚀 LEAPS ya entrables', ahora_entrables))
    if rotas:
        bloques.append(_bloque_rotas(rotas))
    _send_telegram('\n\n'.join(bloques))
    print(f'  {len(nuevas)} NUEVAS, {len(ahora_entrables)} ya entrables y {len(rotas)} rotas anunciadas')
    return len(nuevas) + len(ahora_entrables) + len(rotas)


def main():
    print('=' * 60)
    print('LEAPS MONITOR — seguimiento de posiciones')
    print(f'  {datetime.now():%Y-%m-%d %H:%M}')
    print('=' * 60)

    # Las oportunidades nuevas se anuncian TENGAS O NO posiciones abiertas —
    # antes esto vivía detrás del return de abajo y por eso no salía nunca.
    sent = _load_sent()
    nuevas = alertar_oportunidades_nuevas(sent)

    positions = load_option_positions()
    if not positions:
        if nuevas:
            _save_sent(sent)
        STATUS_OUT.parent.mkdir(exist_ok=True)
        STATUS_OUT.write_text(json.dumps(
            {'generated_at': datetime.now().isoformat(), 'positions': []}, indent=2))
        return

    signals = la.load_app_signals()
    today = date.today().isoformat()
    statuses, fresh_alerts = [], []

    for pos in positions:
        st = analyze_position(pos, signals)
        statuses.append(st)
        # El registro de avisos se commitea (si no, se repetirían a diario), así
        # que la clave no puede llevar el contrato en claro: va su huella.
        tag = _huella(f"{st['ticker']}-{st['strike']:.0f}-{st['expiry']}")
        for atype, msg in st['alerts']:
            key = f"{tag}:{atype}"
            last_sent = sent.get(key)
            if last_sent and (date.today() - date.fromisoformat(last_sent)).days < DEDUP_DAYS:
                continue                      # ya avisado hace poco
            fresh_alerts.append((st, atype, msg))
            sent[key] = today

    if fresh_alerts:
        lines = ['<b>🚀 LEAPS — alertas de seguimiento</b>', '']
        for st, atype, msg in fresh_alerts:
            head = f"{EMOJI.get(atype, '•')} <b>{html.escape(st['ticker'])} ${st['strike']:.0f} {st['expiry']}</b>"
            pnl = f" · P&amp;L {st['pnl_pct']:+.0f}%" if st['pnl_pct'] is not None else ''
            lines.append(f"{head}{pnl}")
            lines.append(f"   {html.escape(msg)}")
            lines.append('')
        _send_telegram('\n'.join(lines).strip())
        _save_sent(sent)
    else:
        print('  Sin alertas de seguimiento')
        if nuevas:
            _save_sent(sent)

    STATUS_OUT.parent.mkdir(exist_ok=True)
    STATUS_OUT.write_text(json.dumps(
        {'generated_at': datetime.now().isoformat(), 'positions': statuses},
        indent=2, ensure_ascii=False, default=str))
    print(f'  {len(statuses)} posiciones · {len(fresh_alerts)} alertas nuevas → {STATUS_OUT}')


if __name__ == '__main__':
    main()
