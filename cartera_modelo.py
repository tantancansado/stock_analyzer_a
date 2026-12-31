"""La cartera modelo en vivo (3-dic-2026): la app seguida al pie de la letra desde el 9-nov-2026,
cuando empezó la regla de Prioridad de hoy. Es lo que decide si el usuario puede fiarse de ella
(«compro cosas que no salen en la app; mi idea es que sea así en el futuro cuando pueda fiarme»).

- Cada idea de Prioridad se compra el día que entra (el registro de portfolio_tracker), con el
  peso que la app le daba ESE día (position_sizing.csv); con peso 0 (tope por ciclo o por tema)
  no se compra, y si con ella las ideas pasaran de la mitad de la cartera, solo entra lo que cabe
  (position_sizer.TOPE_IDEAS_PCT, 31-dic-2026; hasta ese día nunca pasaron del 44 %). Se vende el día que la regla dice vender, al precio de ese día.
- Lo que no está en ideas va a la base: 80 % S&P (SPY) y 20 % oro (GLD), position_sizer.BASE_ORO_PCT.
  El dinero de cada compra sale de la base, y el de cada venta vuelve a ella. Sin rebalanceos.
- El libro de operaciones solo crece: el peso de una idea se apunta el día que entra y no se
  vuelve a tocar. El valor se recalcula entero cada día con los cierres de yfinance, así que un
  día que falle no deja la cartera mal para siempre. Todo queda en el historial de git.
- Precios sin dividendos, en los dos lados (la cartera y el S&P con el que se compara).

El criterio para fiarse se fija hoy, antes de saber el resultado, para que la meta no se mueva:
a los 12 meses en vivo, la cartera por delante del S&P después de impuestos estimados, y su
ventaja dentro del rango de lo que daba la simulación (percentiles 10-90 de sus 12 meses),
fijado en números ese día (RANGO_FIJADO_PTS) para que no cambie con la simulación de cada día.
"""
import json
from datetime import date
from pathlib import Path

import pandas as pd

DOCS = Path('docs')
SALIDA = DOCS / 'cartera_modelo.json'
INICIO = '2026-11-09'
TIPO_IMPUESTO = 0.21
DIAS_PARA_JUZGAR = 365
# El rango de la simulación a 12 meses (percentiles 10-90 de su ventaja sobre el S&P) el día que
# se fijó el criterio. Se calculaba cada día con la simulación de ese día: la meta se movía sola.
RANGO_FIJADO_PTS = (-5.3, 17.8)


def libro(ideas: pd.DataFrame, anterior: list[dict], pesos_hoy: dict[str, float], hoy: str) -> list[dict]:
    """El libro de operaciones: una entrada por idea de Prioridad del registro, con su peso de
    entrada. Lo ya apuntado no cambia de peso; una idea nueva toma el de hoy, y si no entró hoy
    (no se sabe qué peso tenía) se queda sin comprar en vez de inventarlo."""
    previo = {(o['ticker'], o['entrada']): o for o in anterior}
    out = []
    for _, r in ideas.sort_values('signal_date').iterrows():
        t, entrada = str(r['ticker']).upper(), pd.Timestamp(r['signal_date']).strftime('%Y-%m-%d')
        if entrada < INICIO:
            continue
        ya = previo.get((t, entrada))
        if ya is not None:
            peso = ya.get('peso_pct')
        elif entrada == hoy:
            peso = pesos_hoy.get(t, 0.0)
        else:
            peso = None
        cerrada = r.get('exit_reason') == 'VENTA_REGLA'
        out.append({'ticker': t, 'entrada': entrada, 'precio_entrada': float(r['signal_price']),
                    'peso_pct': None if peso is None or pd.isna(peso) else float(peso),
                    'salida': str(r.get('exit_date'))[:10] if cerrada else None,
                    'precio_salida': float(r['exit_price']) if cerrada else None,
                    'motivo': str(r.get('exit_motivo') or '') if cerrada else None})
    return out


def recalcular(operaciones: list[dict], cierres: pd.DataFrame, base_oro_pct: float, tope_ideas_pct: float = 100.0) -> dict:
    """Valor de cada día desde el inicio. `cierres`: columnas SPY, GLD y cada ticker, índice de días."""
    dias = cierres.index[cierres.index >= pd.Timestamp(INICIO)]
    if len(dias) == 0:
        return {'serie': [], 'posiciones': [], 'realizado': {}}
    d0 = dias[0]
    base = {'SPY': (100 - base_oro_pct) / cierres.at[d0, 'SPY'], 'GLD': base_oro_pct / cierres.at[d0, 'GLD']}
    coste_base = {'SPY': 100 - base_oro_pct, 'GLD': base_oro_pct}
    en_cartera: dict[tuple, dict] = {}
    realizado: dict[str, float] = {}

    def valor_base(d):
        return sum(u * cierres.at[d, k] for k, u in base.items())

    def precio(t, d):
        s = cierres[t].loc[:d].dropna() if t in cierres.columns else pd.Series(dtype=float)
        return float(s.iloc[-1]) if len(s) else None

    def a_la_base(importe, d):
        for k, frac in (('SPY', 1 - base_oro_pct / 100), ('GLD', base_oro_pct / 100)):
            base[k] += importe * frac / cierres.at[d, k]
            coste_base[k] += importe * frac

    def de_la_base(importe, d):
        vb = valor_base(d)
        for k in base:
            parte = base[k] * cierres.at[d, k] / vb
            vendido = importe * parte
            unidades = vendido / cierres.at[d, k]
            coste = coste_base[k] * unidades / base[k]
            realizado[str(d.year)] = realizado.get(str(d.year), 0.0) + vendido - coste
            coste_base[k] -= coste
            base[k] -= unidades

    serie = []
    hechas: set[tuple] = set()           # compras ya hechas (también las que no se compraron)
    # Cada compra y cada venta, el primer día de bolsa a partir de su fecha: el 26-nov-2026
    # (Acción de Gracias) no hubo cierre y la venta de BRO de ese día no se aplicaba.
    for d in dias:
        dia = d.strftime('%Y-%m-%d')
        for o in operaciones:
            clave = (o['ticker'], o['entrada'])
            if o.get('salida') and o['salida'] <= dia and clave in en_cartera:
                p = en_cartera.pop(clave)
                importe = p['unidades'] * o['precio_salida']
                realizado[str(d.year)] = realizado.get(str(d.year), 0.0) + importe - p['coste']
                a_la_base(importe, d)
        for o in operaciones:
            clave = (o['ticker'], o['entrada'])
            if clave in hechas or o['entrada'] > dia:
                continue
            hechas.add(clave)
            if (o.get('peso_pct') or 0) > 0 and not (o.get('salida') and o['salida'] <= dia):
                en_ideas = sum(p['unidades'] * (precio(t, d) or p['precio']) for (t, _), p in en_cartera.items())
                total = valor_base(d) + en_ideas
                importe = min(total * o['peso_pct'] / 100, valor_base(d), total * tope_ideas_pct / 100 - en_ideas)
                if importe <= 0:
                    continue
                de_la_base(importe, d)
                en_cartera[(o['ticker'], o['entrada'])] = {'unidades': importe / o['precio_entrada'], 'coste': importe,
                                                          'precio': o['precio_entrada']}
        ideas = sum(p['unidades'] * (precio(t, d) or p['precio']) for (t, _), p in en_cartera.items())
        total = valor_base(d) + ideas
        serie.append({'fecha': dia, 'valor': round(total, 3), 'sp500': round(100 * cierres.at[d, 'SPY'] / cierres.at[d0, 'SPY'], 3),
                      'en_ideas_pct': round(100 * ideas / total, 1)})
    ultimo = dias[-1]
    total = serie[-1]['valor']
    posiciones = [{'ticker': t, 'entrada': e, 'peso_hoy_pct': round(100 * p['unidades'] * (precio(t, ultimo) or p['precio']) / total, 1),
                   'resultado_pct': round(((precio(t, ultimo) or p['precio']) / p['precio'] - 1) * 100, 2)}
                  for (t, e), p in en_cartera.items()]
    return {'serie': serie, 'posiciones': posiciones, 'realizado': {k: round(v, 3) for k, v in realizado.items()}}


def criterio(serie: list[dict], realizado: dict[str, float]) -> dict:
    """El criterio para fiarse, fijado el 3-dic-2026, y cómo va."""
    if not serie:
        return {}
    ultimo = serie[-1]
    dias = (pd.Timestamp(ultimo['fecha']) - pd.Timestamp(INICIO)).days
    impuesto = TIPO_IMPUESTO * max(0.0, sum(realizado.values()))
    neto = ultimo['valor'] - impuesto
    rango = list(RANGO_FIJADO_PTS)
    ventaja_hoy = round(neto - ultimo['sp500'], 2)
    return {
        'texto': ('A los 12 meses en vivo (9-nov-2027): la cartera modelo por delante del S&P después de impuestos '
                  'estimados, y su ventaja dentro del rango de lo que daba la simulación en 12 meses.'),
        'fijado_el': '2026-12-03', 'juzgar_el': (pd.Timestamp(INICIO) + pd.Timedelta(days=DIAS_PARA_JUZGAR)).strftime('%Y-%m-%d'),
        'dias_en_vivo': dias, 'dias_que_faltan': max(0, DIAS_PARA_JUZGAR - dias),
        'valor_tras_impuestos': round(neto, 2), 'ventaja_tras_impuestos_pts': ventaja_hoy,
        'rango_simulacion_12m_pts': rango,
        'cumple_hoy': bool(ventaja_hoy > 0 and rango[0] <= ventaja_hoy <= rango[1]),
    }


def main() -> None:
    import yfinance as yf
    hoy = date.today().strftime('%Y-%m-%d')
    try:
        rec = pd.read_csv(DOCS / 'portfolio_tracker' / 'recommendations.csv', low_memory=False)
    except OSError:
        print('  ⚠️ Sin registro de ideas: no se reescribe la cartera modelo')
        return
    ideas = rec[(rec['strategy'] == 'VALUE') & (rec.get('value_grupo') == 'PRIORIDAD')]
    try:
        anterior = json.loads(SALIDA.read_text()).get('operaciones') or []
    except (OSError, ValueError):
        anterior = []
    try:
        ps = pd.read_csv(DOCS / 'position_sizing.csv')
        pesos_hoy = dict(zip(ps['ticker'].astype(str).str.upper(), pd.to_numeric(ps['peso_objetivo_pct'], errors='coerce').fillna(0)))
    except (OSError, ValueError, KeyError):
        pesos_hoy = {}
    ops = libro(ideas, anterior, pesos_hoy, hoy)
    tickers = sorted({o['ticker'] for o in ops if (o.get('peso_pct') or 0) > 0})
    crudo = yf.download(tickers + ['SPY', 'GLD'], start=INICIO, auto_adjust=False, progress=False)['Close']
    if crudo is None or crudo.empty:
        print('  ⚠️ Sin precios: no se reescribe la cartera modelo')
        return
    cierres = crudo if isinstance(crudo, pd.DataFrame) else crudo.to_frame()
    cierres.index = pd.to_datetime(cierres.index).tz_localize(None)
    from position_sizer import BASE_ORO_PCT, TOPE_IDEAS_PCT
    r = recalcular(ops, cierres.dropna(subset=['SPY', 'GLD']), BASE_ORO_PCT, TOPE_IDEAS_PCT)
    salida = {'generado': hoy, 'inicio': INICIO, 'base_oro_pct': BASE_ORO_PCT, 'operaciones': ops, **r,
              'criterio': criterio(r['serie'], r['realizado'])}
    SALIDA.write_text(json.dumps(salida, ensure_ascii=False, indent=1, allow_nan=False))
    u = r['serie'][-1] if r['serie'] else {}
    print(f"  Cartera modelo desde {INICIO}: {u.get('valor', 0) - 100:+.2f} % · S&P {u.get('sp500', 0) - 100:+.2f} % "
          f"· {len(r['posiciones'])} ideas abiertas")


if __name__ == '__main__':
    main()
