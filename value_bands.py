"""Banda canónica de analyst_upside_pct para señales VALUE — única fuente.

Calibrada con señales reales. Recalibrada el 17-sep-2026 sobre 152 señales
del periodo limpio con retorno a 90 días ya cerrado:

  [10, 25)  → 61% win / +2.78% media   (28 señales)
  [25, 30)  → 62% win / +3.73% media   (24 señales)   ← IGUAL que la dorada
  >= 30     → 28% win / -3.26% media  (100 señales)   ← la trampa, y es real

El corte de la zona dorada estaba en 25 por un «n pequeño, sin evidencia
clara» que ya no es cierto: con 24 señales cerradas, [25,30) rinde lo mismo
que [10,25). No es que sea mejor — es que no hay NINGUNA diferencia, así que
penalizarla no tenía respaldo. El usuario lo dijo antes que los datos: «si
está barata está barata, no sospechamos porque sí». Tenía razón.

Lo que sigue en pie, y con la muestra más grande de las tres, es el ≥30%.

Antes cada consumidor tenía su propia banda (integrator ≥30 reject,
portfolio_tracker 10-45, conviction_filter 10-55) y el mismo ticker podía
ser trampa en un módulo y pick en otro. Cualquier cambio de banda se hace
AQUÍ y en ningún otro sitio.
"""

# Por debajo: upside demasiado justo para compensar el riesgo de la posición
UPSIDE_MIN = 10.0

# Fin de la zona dorada [10, 30): el bonus de score premia esta banda. Estaba
# en 25 y se sube a 30 el 17-sep-2026 — ver la nota de arriba: [25,30) rinde
# igual que [10,25) sobre 24 señales cerradas, y el corte dejaba fuera del
# bonus a picks indistinguibles de los premiados.
UPSIDE_GOLDEN_MAX = 30.0

# Upside ALTO: a partir de aquí el objetivo del analista no basta por sí solo y
# necesita el respaldo de la valoración propia (DCF / P-E). NO es un descarte.
#
# Fue un hard-reject («value trap, 0% de acierto») hasta el 27-oct-2026. El
# usuario: «las valoraciones de los analistas están bien, pero nosotros también
# calculamos precio objetivo y sabemos hacerlo». Y la evidencia del rechazo era
# débil: las «100 señales con 28% de acierto» eran 14 empresas de software y
# datos, una sola (EXPN.L) con 24 (desglose del 18-sep-2026). Un upside alto se
# investiga con nuestros números; solo se castiga si nuestros modelos lo niegan.
UPSIDE_ALTO = 30.0


def tiene_respaldo_propio(triangulado, divergencia) -> bool:
    """¿Respalda la valoración propia un upside alto del analista?

    Sí si la triangulación (mediana de analista, DCF y P/E) deja al menos
    UPSIDE_MIN de recorrido y los modelos propios no contradicen de lleno al
    analista (divergencia ALTA). Sin modelos propios no hay respaldo: un dato
    que no tenemos no confirma nada.
    """
    try:
        t = float(triangulado)
    except (TypeError, ValueError):
        return False
    return t == t and t >= UPSIDE_MIN and str(divergencia or '').upper() != 'ALTA'


def respaldo_propio(df):
    """Versión por filas de `tiene_respaldo_propio` (Serie booleana)."""
    import pandas as pd
    tri = (pd.to_numeric(df['upside_triangulated_pct'], errors='coerce')
           if 'upside_triangulated_pct' in df.columns else pd.Series(float('nan'), index=df.index))
    div = (df['upside_divergence'].fillna('').astype(str).str.upper()
           if 'upside_divergence' in df.columns else pd.Series('', index=df.index))
    return tri.notna() & (tri >= UPSIDE_MIN) & (div != 'ALTA')

# ── Qué es una idea VALUE (5-nov-2026) ───────────────────────────────────
# El usuario: «la filosofía no es comprar empresas cercanas a máximos a no ser
# que sus datos sean increíbles, tipo Microsoft [...] normalmente buscamos
# acciones que estén baratas sin que empeore el negocio ni los números,
# circunstanciales». La lista puntuaba sobre todo calidad y el upside solo
# sumaba o restaba unos puntos, así que mezclaba esas ideas con buenas empresas
# a precio justo: el 5-nov, en 6 de las 11 publicadas nuestra valoración no
# veía recorrido (WST -7,6%, EFX -13%, NDAQ -3,2%, FCNCA -1,3%, PG y TT 0%).
#
# Dos condiciones, y las dos son de entrada, no de puntuación:
#   1. Barata según NUESTRA valoración: `respaldo_propio` (triangulado ≥
#      UPSIDE_MIN y sin divergencia ALTA). Sin modelos propios no hay respaldo.
#   2. Que el negocio no empeore: ventas que no caen frente al año anterior.
#
# La segunda fue primero «cerca de máximos solo si es excepcional» y se cambió
# el mismo día, al medirla. Reconstruida la lista VALUE US de cada día desde
# git (174 días, 457 empresas, feb-nov 2026), con su precio después y contra el
# universo del que elige la app, a 180 días:
#
#                                  feb-mar      abr+     (puntos vs universo)
#   barata, ventas CAEN             -10,5      -16,1    IC <0 en todos los cortes,
#                                                       también sin financieras
#   barata, ventas no caen           +5,3       +5,0
#   barata y cerca de máximos        +8,0       +2,6    no era el problema
#   la regla de máximos entera       +1,8       +1,3    no mejoraba a la de solo barata
#
# El umbral no está afinado: con ventas ≥0, ≥5 o ≥10 la ventaja es la misma
# (+5 en los dos periodos); el escalón está en caer. Es lo que decía el usuario
# —«baratas sin que empeore el negocio»— medido con el dato que lo dice, en vez
# de con la distancia al máximo, que mide el precio y no el negocio.
VENTAS_MINIMAS = 0.0
CUARTIL_ALTO = 0.75
# Crecer a doble dígito separa a la lista (ver la nota de abajo) y, en la venta
# (portfolio_price_alerts), con margen del cuartil alto también es ser
# excepcional (MSFT), no solo el ROE (MCO).
CRECIMIENTO_QUE_JUSTIFICA = 10.0

# ── La nota de la lista VALUE US (7-nov-2026) ────────────────────────────────
# La puerta de arriba decide quién entra; esto decide el orden. Sustituye a una
# suma de más de 25 ajustes cuyos máximos daban unos 200 sobre 100, que medida
# casi no miraba el precio (correlación 0,10 con nuestra valoración), repartía
# el 34 % del orden entre Cerebro y opciones sin predecir a 180 días, y dejaba
# fuera del corte de 30 a las que mejor lo hicieron.
#
# Medido contra el universo actual en dos periodos independientes, con el P/E de
# BPA normalizado de TIKR y las ventas del último año cerrado:
#
#                                  2020-25, 12 meses    2026, 90 y 180 días
#   ventas >=10% y PER < -1σ       +8,8 (SPY +5,5)      +6,4 y +13,1     PRIORIDAD
#   ventas >=10%, PER no tan bajo  -7,5 (SPY -11,8)     -4,1 y  (sin muestra)
#   ventas de 0 a 10%              -3,1 (SPY  -6,3)     +1,2 y  +1,1
#
# Solo la combinación tiene ventaja, y en los dos periodos. Crecer sin estar barata
# contra su propia historia salió peor que no crecer, así que no hay un grupo
# intermedio: el resto pasa la puerta y se queda en observación, diciendo qué le
# falta. La puerta sola no aporta (-0,4 y -0,2 en 2026 contra este universo; el «+5»
# de la nota de arriba era contra el universo más amplio y peor de entonces).
#
# Son 31 empresas y 2024 salió -17: es lo mejor medido, no una garantía. Y son
# empresas que siguen vivas hoy, lo que favorece a todo lo que ha caído.
PER_BAJO_SU_MEDIA = -1.0     # σ contra su historia, hasta 10 años (bandas_per)


def anios_de_historia(meses) -> str:
    """«10 años», o los que tenga si tiene menos (UBER, 46 meses: «4 años»)."""
    try:
        m = float(meses)
    except (TypeError, ValueError):
        return '10 años'
    return '10 años' if m != m else f'{max(round(m / 12), 2)} años'
NOTA_PRIORIDAD = 80.0
NOTA_OBSERVAR = 40.0
PUNTOS_POR_BARATA = 20.0     # dentro de cada grupo; nunca alcanza al siguiente
PER_Z_TOPE = 3.0             # 3σ por debajo de su media ya es lo más barato
FCF_YIELD_TOPE = 8.0
# Avisos de PRIORIDAD: se dicen, no puntúan. Medido en 2026 dentro del grupo, lo que se
# frena más de 10 puntos rinde +4,1 a 90 días frente a +7,6 (los dos ganan al universo).
# Recortar consenso va en la misma dirección (-5 a 0: +3,0; sin recorte: +7,0), pero de
# recortes mayores aún no hay retorno medido. Es poco para vetar y demasiado para callarlo:
# en noviembre las «ventas del último año» son un ejercicio cerrado hace diez meses.
FRENAZO_PUNTOS = 10.0
# Deuda neta por encima de 2 veces el EBITDA (3-dic-2026): dentro de PRIORIDAD salió peor
# en las dos auditorías (noviembre: >=4x, -21 y -9; diciembre: >2x, -14,9 y -4,2 a 12 meses
# contra el universo), pero la arrastran pocas empresas (CHTR, BRO). Se dice; no veta.
# En bancos y aseguradoras la deuda es el negocio: no se avisa.
DEUDA_ALTA = 2.0
RECORTE_CONSENSO = -5.0

# Rango en que el múltiplo histórico propio sirve de ancla para el «P/E justo». Por
# encima es burbuja y por debajo suele ser un beneficio raro: en los dos casos no
# hay objetivo por P/E. El techo lo confirmó el usuario el 29-oct-2026 («no quiero
# precios de burbuja»), sabiendo que deja fuera a NOW aun con datos limpios.
PER_ANCLA_MIN, PER_ANCLA_MAX = 8.0, 45.0
# Tope de sensatez del objetivo por P/E. No es una banda de inversión: es el
# punto a partir del cual el número dice más del dato que de la empresa.
#
# Desde el 17-dic-2026 solo se aplica donde nació: el BPA de yfinance que no
# cuadra (MKC, en el scorer, donde TIKR no llega) y las empresas cuya cotización y
# cuyas cuentas van en divisas distintas (`divisa_distinta`). En las de dólar con
# cuentas en dólar dejaba sin valoración propia a lo más barato frente a su propia
# historia: INTU a 11 veces beneficios con 40 de mediana daba +252 % por P/E y
# +205 % por DCF, y quedaba fuera «sin valoración propia» junto con ADBE, FICO,
# ISRG, NOW y otras 15. El usuario: «quita filtros absurdos». Medido antes con la
# simulación (2021-26): sin los topes, ideas cerradas +6,3 y +5,0 de mediana
# contra el S&P (antes +5,0 y +4,2), cartera 17,9 y 18,7 % al año (17,2 y 18,3),
# misma peor caída; peor solo en las abiertas (10 en vez de 8, media -17,7).
UPSIDE_PE_ABSURDO = 150.0


def divisa_distinta(df):
    """Serie booleana: la cotización y las cuentas van en divisas distintas (ADR y
    bolsas de fuera). Ahí un modelo propio disparado suele ser la divisa o el ratio
    del ADR mal puestos (ATLKY +570 %, VCISY +214 %), no una ganga. Sin las columnas,
    se da por misma divisa."""
    import pandas as pd
    if 'price_currency' not in df.columns or 'financial_currency' not in df.columns:
        return pd.Series(False, index=df.index)
    p = df['price_currency'].astype(str).str.upper().str.strip()
    f = df['financial_currency'].astype(str).str.upper().str.strip()
    hay = df['price_currency'].notna() & df['financial_currency'].notna()
    return hay & (p != f)


def _detalle(raw) -> dict:
    import ast
    if isinstance(raw, dict):
        return raw
    try:
        d = ast.literal_eval(str(raw))
        return d if isinstance(d, dict) else {}
    except (ValueError, SyntaxError):
        return {}


def calidad_negocio(df):
    """Margen operativo y ROE (%) de cada fila, sacados de `health_details`."""
    import pandas as pd
    salud = df.get('health_details', pd.Series(index=df.index, dtype=object)).map(_detalle)
    return pd.DataFrame({
        'margen': pd.to_numeric(salud.map(lambda d: d.get('operating_margin_pct')), errors='coerce'),
        'roe': pd.to_numeric(salud.map(lambda d: d.get('roe_pct')), errors='coerce'),
    }, index=df.index)


def motivo_fuera_de_value(df):
    """Por qué cada fila NO es una idea VALUE ('' si lo es)."""
    import pandas as pd
    motivo = pd.Series('', index=df.index, dtype=object)
    tri = (pd.to_numeric(df['upside_triangulated_pct'], errors='coerce')
           if 'upside_triangulated_pct' in df.columns else pd.Series(float('nan'), index=df.index))
    sin_margen = ~respaldo_propio(df)
    motivo[sin_margen & tri.isna()] = 'sin valoración propia que la respalde'
    motivo[sin_margen & tri.notna()] = [
        f'nuestra valoración solo le ve {int(round(v)):+d}%' for v in tri[sin_margen & tri.notna()]]
    # Con el triangulado por encima del mínimo, lo que la deja fuera es la
    # divergencia: «solo le ve +67 %» (NOW, 17-dic) no se entendía.
    an = (pd.to_numeric(df['analyst_upside_pct'], errors='coerce')
          if 'analyst_upside_pct' in df.columns else pd.Series(float('nan'), index=df.index))
    gap = (pd.to_numeric(df['upside_divergence_pts'], errors='coerce')
           if 'upside_divergence_pts' in df.columns else pd.Series(float('nan'), index=df.index))
    diverge = sin_margen & (tri >= UPSIDE_MIN) & an.notna() & gap.notna()
    motivo[diverge] = [
        f'los analistas le ven {int(round(a)):+d}%, {int(round(g))} puntos más que nuestros modelos '
        f'({int(round(a - g)):+d}%): no hay valoración propia que lo respalde'
        for a, g in zip(an[diverge], gap[diverge])]

    crece = (pd.to_numeric(df['rev_growth_yoy'], errors='coerce')
             if 'rev_growth_yoy' in df.columns else pd.Series(float('nan'), index=df.index))
    cae = (motivo == '') & (crece < VENTAS_MINIMAS)
    motivo[cae] = [f'ventas cayendo ({v:+.1f}%): el negocio empeora' for v in crece[cae]]
    # Sin el dato no se puede decir que el negocio no empeora, y eso es lo que
    # separa una barata de una trampa: no se presume.
    motivo[(motivo == '') & crece.isna()] = 'sin dato de ventas para ver si el negocio empeora'
    # Un trimestre no basta: HHH daba +330 % con el año en -16 % (ventas de suelo a
    # golpes). Con el año cayendo, -3,0 y -5,7 contra el universo a 90 y 180 días
    # en 2026. Solo se mira donde bandas_per lo aporta: Europa no lo tiene.
    if 'ventas_anual_pct' in df.columns:
        anual = pd.to_numeric(df['ventas_anual_pct'], errors='coerce')
        cae_anual = (motivo == '') & (anual < VENTAS_MINIMAS)
        motivo[cae_anual] = [f'ventas cayendo en el último año ({v:+.1f}%): el negocio empeora' for v in anual[cae_anual]]
    return motivo


def estado_de_ayer(docs='docs') -> tuple[set, dict]:
    """(lo que ayer era PRIORIDAD según `value_estado.csv`, {ticker: veredicto de why_cheap}).

    Se lee antes de que el integrador reescriba el fichero. Sin él, ningún mantener:
    se entra con la regla de entrada, como antes."""
    import json
    from pathlib import Path

    import pandas as pd
    try:
        e = pd.read_csv(Path(docs) / 'value_estado.csv')
        ayer = set(e.loc[e['value_grupo'] == 'PRIORIDAD', 'ticker'].astype(str).str.upper())
    except (OSError, ValueError, KeyError):
        ayer = set()
    try:
        cache = json.loads((Path(docs) / 'why_cheap_cache.json').read_text())
    except (OSError, ValueError):
        cache = {}
    return ayer, {str(t).upper(): str((v or {}).get('veredicto') or '') for t, v in cache.items()}


def nota_value(df, ayer: set | None = None, veredictos: dict | None = None):
    """Grupo, lo barata que está, qué le falta y nota de cada fila.

    PRIORIDAD: ventas del último año >=10 % y PER a más de 1σ bajo su media, o que
    pueda doblar con el beneficio en su tendencia (`value_dobla`, ver `puede_doblar`).
    Y la que ayer era PRIORIDAD (`ayer`) se mantiene mientras no tenga motivo de
    venta (`value_mantiene`): se entra a -1σ y se sale a -0,75σ, en la lista igual
    que en la cartera. ADSK entró y salió cuatro veces en dos semanas con el PER
    entre -0,91 y -1,06σ (el usuario, 1-dic-2026: «me preocupa que entren y salgan»).
    Por lo mismo, para entrar el objetivo de los analistas tiene que estar un 5 % sobre
    el precio (`MARGEN_ANALISTAS_PARA_ENTRAR`), y se vende solo cuando queda por debajo.
    El resto de la puerta queda en OBSERVAR y `value_falta` dice por qué. Fuera de la
    puerta, nota 0. Lo que falta no se rellena: sin historia de PER o sin ventas
    anuales no se puede ser PRIORIDAD. El FCF no cuenta donde no es caja libre
    (bancos, aseguradoras, REIT) ni donde el validador de Owner Earnings no se fía.
    """
    import re

    import pandas as pd
    salida = df.copy()
    nan = pd.Series(float('nan'), index=df.index)
    anual = pd.to_numeric(df['ventas_anual_pct'], errors='coerce') if 'ventas_anual_pct' in df.columns else nan
    z = pd.to_numeric(df['per_z'], errors='coerce') if 'per_z' in df.columns else nan
    fcf = pd.to_numeric(df['fcf_yield_pct'], errors='coerce') if 'fcf_yield_pct' in df.columns else nan
    if 'fcf_es_caja_libre' in df.columns:
        fcf = fcf.where(df['fcf_es_caja_libre'].astype(str).str.strip().str.lower() != 'false')
    if 'oe_fcf_no_fiable' in df.columns:
        fcf = fcf.where(df['oe_fcf_no_fiable'].astype(str).str.strip().str.lower() != 'true')

    barata = pd.concat([(-z / PER_Z_TOPE).clip(0, 1), (fcf / FCF_YIELD_TOPE).clip(0, 1)], axis=1).mean(axis=1).fillna(0.0)
    dobla = puede_doblar(df)[0]
    analistas = pd.to_numeric(df['analyst_upside_pct'], errors='coerce') if 'analyst_upside_pct' in df.columns else nan
    prioridad = ((((anual >= CRECIMIENTO_QUE_JUSTIFICA) & (z < PER_BAJO_SU_MEDIA)) | dobla)
                 & ~(analistas < MARGEN_ANALISTAS_PARA_ENTRAR))
    dentro = motivo_fuera_de_value(df) == ''
    mantiene = pd.Series(False, index=df.index)
    if ayer and 'ticker' in df.columns:
        de_ayer = df['ticker'].astype(str).str.upper().isin({str(t).upper() for t in ayer})
        candidata = de_ayer & dentro & ~prioridad
        if candidata.any():
            # Lo mismo que decide la venta, sobre la fila de hoy tal como entra.
            estado = df.loc[candidata].assign(value_grupo='OBSERVAR', motivo_fuera='')
            mantiene.loc[candidata] = (motivo_de_venta(estado, veredictos) == '').to_numpy()
    prioridad = prioridad | mantiene
    base = pd.Series(NOTA_OBSERVAR, index=df.index)
    base[prioridad] = NOTA_PRIORIDAD

    trimestre = pd.to_numeric(df['rev_growth_yoy'], errors='coerce') if 'rev_growth_yoy' in df.columns else nan
    revision = pd.to_numeric(df['revision_13s_pct'], errors='coerce') if 'revision_13s_pct' in df.columns else nan
    per = pd.to_numeric(df['per_norm'], errors='coerce') if 'per_norm' in df.columns else nan
    per_historia = pd.to_numeric(df['per_mediana_10a'], errors='coerce') if 'per_mediana_10a' in df.columns else nan
    motivo_per = df['per_sin_dato_motivo'] if 'per_sin_dato_motivo' in df.columns else nan
    meses_per = df['per_meses'] if 'per_meses' in df.columns else nan

    # Los textos se leen sin saber la regla (12-nov: «PER a -0,57σ» o «consenso de BPA»
    # no le dicen nada a quien abre la app). Los leen la web, el briefing y la tesis.
    def _avisos(a, q, r, d, financiera):
        partes = []
        if a == a and q == q and q < a - FRENAZO_PUNTOS:
            # Con los dos números: «último trimestre +10 %» a secas se leyó como que el
            # trimestre ANTERIOR crecía al 10 % (briefing del 12-nov, BRO).
            partes.append(f'sus ventas se frenan: {q:+.1f} % el último trimestre frente a {a:+.1f} % '
                          f'el último año'.replace('.', ','))
        if r == r and r <= RECORTE_CONSENSO:
            partes.append(f'los analistas le han bajado un {abs(r):.0f} % el beneficio esperado en tres meses')
        if d == d and d > DEUDA_ALTA and not financiera:
            partes.append(f'deuda alta: debe {d:.1f} veces su EBITDA de un año'.replace('.', ','))
        return ' · '.join(partes)

    def _falta(a, zeta, p, h, motivo_per, meses, analista):
        partes = []
        if a != a:
            partes.append('sin el dato de ventas anuales')
        elif a < CRECIMIENTO_QUE_JUSTIFICA:
            partes.append(f'ventas anuales {a:+.1f} %, le falta crecer al {CRECIMIENTO_QUE_JUSTIFICA:.0f} %'.replace('.', ','))
        if zeta != zeta:
            meses = re.search(r'solo (\d+) meses', str(motivo_per))
            # Con la divisa distinta la historia se omite a propósito (el BPA de TIKR de
            # fuera no tiene base fija), y decirlo sin más contradecía al objetivo por
            # P/E de la ficha, que sale de Yahoo (SAP, 12-dic-2026).
            divisa = 'divisas distintas' in str(motivo_per)
            partes.append((f'PER {p:.0f} hoy, ' if p == p else '') + 'sin historia de PER con que compararla'
                          + (f' (solo {meses.group(1)} meses)' if meses else '')
                          + (': cotiza y presenta cuentas en divisas distintas' if divisa else ''))
        elif zeta >= PER_BAJO_SU_MEDIA:
            partes.append(f'PER {p:.0f} frente a {h:.0f} de mediana en {anios_de_historia(meses)}: '
                          'aún no está barata frente a su historia'
                          if p == p and h == h else
                          f'PER a {zeta:+.2f}σ, le falta bajar de {PER_BAJO_SU_MEDIA:+.0f}σ'.replace('.', ','))
        if analista < MARGEN_ANALISTAS_PARA_ENTRAR:
            # Sin la palabra «Prioridad»: la fila de una OBSERVAR diría los dos grupos (la prueba de
            # humo lo cazó el 4-dic-2026 con BRO).
            partes.append(f'los analistas solo le ven un {analista:+.1f} % hasta su objetivo, y para entrar '
                          f'hace falta un {MARGEN_ANALISTAS_PARA_ENTRAR:.0f} %'.replace('.', ','))
        return ' · '.join(partes)

    salida['value_grupo'] = pd.Series('OBSERVAR', index=df.index, dtype=object).where(~prioridad, 'PRIORIDAD').where(dentro, '')
    salida['value_mantiene'] = mantiene
    salida['value_barata'] = barata.round(3)
    salida['value_falta'] = [_falta(a, zeta, pe, h, m, n, an) if d and not p else ''
                             for a, zeta, pe, h, m, n, an, d, p in zip(anual, z, per, per_historia, motivo_per,
                                                                       meses_per, analistas, dentro, prioridad)]
    deuda = pd.to_numeric(df['deuda_neta_ebitda'], errors='coerce') if 'deuda_neta_ebitda' in df.columns else nan
    financiera = (df['sector'].astype(str) == 'Financial Services') if 'sector' in df.columns else pd.Series(False, index=df.index)
    salida['value_avisos'] = [_avisos(a, q, r, dn, fi) if d and p else ''
                              for a, q, r, dn, fi, d, p in zip(anual, trimestre, revision, deuda, financiera, dentro, prioridad)]
    salida['recorrido_propio_pct'] = recorrido_propio(df).round(1)
    salida['value_dobla'] = dobla & dentro
    salida['value_score'] = (base + PUNTOS_POR_BARATA * barata).round(1).where(dentro, 0.0)
    return salida


# Sin saber por qué ha caído no hay PRIORIDAD (11-nov-2026). INTU estuvo en PRIORIDAD
# desde septiembre sin que la búsqueda trajera nada, y BSX volvió a ella el 9-nov porque
# un refresco vacío borró su DETERIORO. Es fail-closed, como el gate de datos: lo que no
# se ha estudiado no se propone comprar. Lo aplica enrich_why_cheap, que es quien estudia.
FALTA_ESTUDIO = 'falta saber por qué ha caído: la búsqueda de noticias aún no ha dado resultado'
CAUSAS_ESTUDIADAS = ('DETERIORO', 'CICLICO', 'EVENTO', 'SENTIMIENTO')


def sin_estudio_a_observar(df):
    """Las de PRIORIDAD sin causa de la caída estudiada pasan a OBSERVAR, con su nota
    en el tramo de OBSERVAR y `value_falta` diciendo qué falta. Devuelve (df, tickers)."""
    import pandas as pd
    if df is None or df.empty or 'value_grupo' not in df.columns:
        return df, []
    causa = df['why_cheap'] if 'why_cheap' in df.columns else pd.Series('', index=df.index)
    estudiada = causa.fillna('').astype(str).str.strip().str.upper().isin(CAUSAS_ESTUDIADAS)
    bajar = (df['value_grupo'] == 'PRIORIDAD') & ~estudiada
    if not bajar.any():
        return df, []
    df = df.copy()
    # Leída de un CSV donde nadie tiene nada que le falte, la columna llega como float.
    df['value_falta'] = df['value_falta'].astype(object) if 'value_falta' in df.columns else ''
    df.loc[bajar, 'value_grupo'] = 'OBSERVAR'
    df.loc[bajar, 'value_score'] = (pd.to_numeric(df.loc[bajar, 'value_score'], errors='coerce')
                                    - (NOTA_PRIORIDAD - NOTA_OBSERVAR)).round(1)
    df.loc[bajar, 'value_falta'] = FALTA_ESTUDIO
    return df, df.loc[bajar, 'ticker'].astype(str).tolist()


# ── Las que pueden doblar (8-nov-2026) ───────────────────────────────────────
# El usuario: «hay veces que se ve claro que una empresa puede doblar [...] no
# deberíamos obviarlas, pero haciéndolo con cabeza». Medido reconstruyendo cada mes
# de 2020-26 nuestro P/E (bandas_per con la fecha de entonces) y el DCF, contra el
# universo actual, dentro de la puerta y con nuestros modelos viéndole +100 % o más:
#
#                                   2020-23, 12m    2024-26, 12m / 6m
#   beneficio >50 % sobre tendencia   -9,9 (9)       -28,5 (4) / -15,8 (4)
#   beneficio en su tendencia        +23,5 (6)       +21,6 (2) / +10,1 (8)
#
# Más recorrido no da más ganancia en general (10-30 %: -1,2; >=100 %: -4,9): lo que
# separa es si el beneficio es de pico. Con el BPA muy por encima de su tendencia, el
# PER parece bajo porque el beneficio está arriba (la trampa de las cíclicas que
# describe Lynch): pierden ALLY, COF, CVX, NUE, OXY, PGR y LPX, todas a +59 % o más;
# ganan META, UNH, IT, FDS, LEN o THC, todas a +37 % o menos. Ningún caso cae entre
# 37 y 59, así que el corte en 50 no está afinado: cualquiera en ese hueco separa igual.
#
# Las de pico estaban casi todas en PRIORIDAD (8 de 11): se vetan. Las sanas en
# OBSERVAR también ganan en los dos periodos (+9,7 a 12m en 2020-23; +11,6 a 6m en
# 2024-26, 7 empresas) frente al -2 del grupo: suben a PRIORIDAD. Es lo más fino de lo
# medido —pocas empresas y supervivientes, que favorece a lo que cayó—, así que en
# febrero el tracker por grupos tiene que confirmarlo. Sin tendencia del BPA no se
# presume que el beneficio sea sano (CHTR: -14).
RECORRIDO_DE_DOBLAR = 100.0
BENEFICIO_DE_PICO = 50.0     # % del BPA sobre su tendencia de seis años (bandas_per)


def recorrido_propio(df):
    """Lo que nuestros modelos (DCF y P/E) le ven a cada fila, en %. Sin el analista.

    Mediana de los dos que haya; NaN si se contradicen en el signo o si alguno delira
    con la divisa distinta (fuera de ±MODEL_UPSIDE_SANE_MAX), igual que la triangulación.
    """
    import numpy as np
    import pandas as pd
    from upside_triangulation import MODEL_UPSIDE_SANE_MAX
    nan = pd.Series(float('nan'), index=df.index)
    dcf = pd.to_numeric(df['target_price_dcf_upside_pct'], errors='coerce') if 'target_price_dcf_upside_pct' in df.columns else nan
    pe = pd.to_numeric(df['target_price_pe_upside_pct'], errors='coerce') if 'target_price_pe_upside_pct' in df.columns else nan
    roto = (((dcf.abs() > MODEL_UPSIDE_SANE_MAX) | (pe.abs() > MODEL_UPSIDE_SANE_MAX)).fillna(False)
            & divisa_distinta(df))
    contradicen = dcf.notna() & pe.notna() & (np.sign(dcf) != np.sign(pe))
    return pd.concat([dcf, pe], axis=1).median(axis=1, skipna=True).where(~(roto | contradicen))


def puede_doblar(df):
    """(sana, de_pico): nuestros modelos le ven +100 % o más, con el beneficio en su
    tendencia o más de un 50 % por encima. Dos Series booleanas."""
    import pandas as pd
    tendencia = (pd.to_numeric(df['bpa_sobre_tendencia_pct'], errors='coerce')
                 if 'bpa_sobre_tendencia_pct' in df.columns else pd.Series(float('nan'), index=df.index))
    dobla = recorrido_propio(df) >= RECORRIDO_DE_DOBLAR
    return dobla & (tendencia <= BENEFICIO_DE_PICO), dobla & (tendencia > BENEFICIO_DE_PICO)


def vetos_value(df):
    """Descartes duros, sean del grupo que sean (Serie booleana).

    ROE negativo, analistas por debajo del precio (dentro de PRIORIDAD, en 2026:
    -6,0 a 90 días, con solo 8 observaciones, contra +6,4 del resto del grupo) y
    el beneficio de pico, tenga el recorrido que tenga.
    Cerebro vetó aquí hasta el 7-nov-2026 con su AVOID y dejó de hacerlo al medirlo:
    lo vetado rindió +8,6 a 90 días frente a -1,5 de lo neutro.

    El pico se vetaba solo en «puede doblar» (8-nov) y el 10-nov PGR salió en
    PRIORIDAD con el BPA un 98 % sobre su tendencia, porque nuestros modelos le veían
    +73 % y no +100 %. Medido con la misma reconstrucción mensual, a 12 meses contra el
    universo, 2020-23 y 2024-26:

        PRIORIDAD con el BPA >50 % sobre su tendencia   -10,2 (8 emp.)   -14,1 (6)
        PRIORIDAD con el BPA en su tendencia (<=20 %)   +17,6 (14)       +8,9 (11)
        OBSERVAR con el BPA >50 % sobre su tendencia     -2,6 (8)         -7,3 (2)
        toda la puerta con el BPA >50 %                   -6,9 (13)       -11,9 (6)

    Sin el pico, PRIORIDAD pasa de +0,7 a +8,9 en 2024-26. Sin tendencia no se veta:
    «no lo sé» no es pico.
    """
    import pandas as pd
    veto = pd.Series(False, index=df.index)
    if 'negative_roe' in df.columns:
        # Leído de un CSV es texto, y bool('False') es True: compararlo como texto.
        veto |= df['negative_roe'].astype(str).str.strip().str.lower() == 'true'
    if 'analyst_upside_pct' in df.columns:
        veto |= pd.to_numeric(df['analyst_upside_pct'], errors='coerce') < 0
    if 'bpa_sobre_tendencia_pct' in df.columns:
        veto |= pd.to_numeric(df['bpa_sobre_tendencia_pct'], errors='coerce') > BENEFICIO_DE_PICO
    return veto


# Cuándo se vende una que fue PRIORIDAD (decisión del usuario, 11-nov-2026): cuando deja
# de serlo, no al llegar al precio objetivo. Medido con la reconstrucción mensual
# 2020-26, solo EE. UU., cartera al 10 % por idea y el resto en el S&P:
#
#                                       al año   gana al S&P a 12m   peor 12m vs S&P   ventas/año
#   al objetivo o con la tesis rota      +19,9 %        75 %              -28              4
#   cuando deja de ser Prioridad         +21,1 %        89 %              -13              9
#   ídem, con el PER saliendo en -0,75σ  +20,9 %        87 %              -16              8
#
# La rentabilidad casi no cambia (+0,9 al año, intervalo del 90 % de -2,5 a +5,2); lo
# que mejora es la constancia. Lo que más pesa es el PER: cuando deja de estar barato
# contra su historia, lo que queda rinde como el índice. Entra por debajo de -1σ y sale
# por encima de -0,75σ, porque sin margen un PER en el borde haría vender y recomprar
# cada semana; esperar dos meses fuera, en cambio, perdía la constancia (75 %). Las
# ventas anuales cambian una vez al año y no necesitan margen.
# «No lo sé» no vende: sin valoración, sin ventas o sin historia de PER se mantiene.
PER_DE_SALIDA = -0.75
# Lo mismo con los analistas (3-dic-2026, decisión del usuario): con el objetivo por
# debajo del precio se vende, así que para ENTRAR se pide un 5 % de margen. Desde el
# 9-nov, todo lo que entró con menos salió pronto (PAYX en 7 días, BRO en 17 y luego
# en 1, con +0,7 %); lo que entró con más no salió nunca por esto. No está medido si
# gana más o menos dinero: no hay objetivos de analistas antes de abril de 2026. Sin
# analistas no hay nada de lo que quedarse pegado y no se pide.
MARGEN_ANALISTAS_PARA_ENTRAR = 5.0
_DATO_QUE_FALTA = ('sin valoración propia', 'sin dato de ventas')
# Con el DCF inverso, para poder medirlo en todo el universo cuando haya historia.
ESTADO_COLUMNAS = ('ticker', 'value_grupo', 'motivo_fuera', 'per_z', 'ventas_anual_pct',
                   'negative_roe', 'analyst_upside_pct', 'bpa_sobre_tendencia_pct',
                   'crecimiento_descontado_pct', 'crecimiento_analistas_pct')


def estado_value(df, fuera=None):
    """Lo que hace falta para decidir la venta, de TODO el universo (las listas solo
    llevan lo que pasa la puerta, y una que sale de ella tiene que poder decir por qué)."""
    e = df.assign(motivo_fuera=motivo_fuera_de_value(df) if fuera is None else fuera)
    return e[[c for c in ESTADO_COLUMNAS if c in e.columns]].reset_index(drop=True)


def motivo_de_venta(estado, veredictos: dict | None = None):
    """Por qué vender hoy una que FUE Prioridad; '' si se mantiene. Serie de texto.

    `estado`: filas de `estado_value`. `veredictos`: {ticker: veredicto de why_cheap};
    un DETERIORO vende aunque el integrador aún la tenga en PRIORIDAD.
    """
    import pandas as pd
    veredictos = veredictos or {}
    nan = pd.Series(float('nan'), index=estado.index)

    def num(c):
        return pd.to_numeric(estado[c], errors='coerce') if c in estado.columns else nan

    def txt(c):
        if c not in estado.columns:
            return pd.Series('', index=estado.index)
        # Leído de un CSV, una columna vacía es float: fillna('') sobre float deja de valer.
        return estado[c].astype(object).where(estado[c].notna(), '').astype(str).str.strip()

    grupo, fuera, roe_neg = txt('value_grupo'), txt('motivo_fuera'), txt('negative_roe').str.lower() == 'true'
    z, anual = num('per_z'), num('ventas_anual_pct')
    tendencia, analistas = num('bpa_sobre_tendencia_pct'), num('analyst_upside_pct')
    tickers = txt('ticker').str.upper()

    def uno(i):
        if veredictos.get(tickers[i]) == 'DETERIORO':
            return 'las noticias dicen que la caída es deterioro del negocio'
        if grupo[i] == 'PRIORIDAD':
            return ''
        if fuera[i]:
            return '' if fuera[i].startswith(_DATO_QUE_FALTA) else fuera[i]
        if roe_neg[i]:
            return 'el ROE se ha vuelto negativo'
        if tendencia[i] > BENEFICIO_DE_PICO:
            return f'el beneficio es de pico: un {tendencia[i]:.0f} % sobre su tendencia'
        if analistas[i] < 0:
            return 'los analistas la ven por debajo del precio'
        if z[i] >= PER_DE_SALIDA:
            return f'su PER ya no está barato contra su historia ({z[i]:+.2f}σ)'.replace('.', ',')
        if anual[i] < CRECIMIENTO_QUE_JUSTIFICA:
            return (f'las ventas del último año crecen un {anual[i]:+.1f} %, menos del '
                    f'{CRECIMIENTO_QUE_JUSTIFICA:.0f} %').replace('.', ',')
        return ''

    return pd.Series([uno(i) for i in estado.index], index=estado.index, dtype=object)


# Red de seguridad, no un criterio: lo que pasa la puerta sale con 40 o más. Lo
# siguen usando Europa y global, que puntúan con su propia suma.
VALUE_SCORE_MIN = 30.0


def solo_politica_vigente(df, columna: str = 'analyst_upside_pct'):
    """Quita del histórico las señales que el sistema YA NO emitiría.

    Medir "desde el periodo limpio" no basta: en abril-2026 todavía se emitían
    señales con upside >= UPSIDE_ALTO sin ninguna comprobación propia. Desde el
    27-oct-2026 solo se aceptan si la valoración propia las respalda, y el
    histórico no guarda ese dato: se siguen apartando hasta que haya historial
    de la política nueva. Eran 59 de las 120 limpias y las peores con
    diferencia — 1,7% de acierto a 30d y -8,28% de media — así que mezclarlas
    describe una política MUERTA y hunde el resultado del sistema actual:

        a 30d   con ellas 21,0% / -4,68%   ·   sin ellas 48,8% / +0,51%
        a 90d   con ellas 33,7% / -2,68%   ·   sin ellas 66,7% / +3,46%

    Vive aquí, junto a las bandas, porque el fallo fue tenerlo duplicado: el
    tracker y signal_postmortem filtraban cada uno por su cuenta y solo por
    fecha, y publicaban cifras que se contradecían entre sí (35,6% contra 61,5%
    de acierto a 90d, detectado por coherence_check el 12-ago-2026).

    Al añadir un filtro duro nuevo al integrator, añadirlo TAMBIÉN aquí.

    Excepción: `motivo_fuera_de_value` (5-nov-2026) no se puede aplicar hacia
    atrás sobre el tracker, porque no guardaba ni el triangulado ni las ventas.
    Desde ese día los guarda (`upside_triangulated_pct`, `rev_growth_yoy`); hasta
    que haya historial, las señales anteriores al 5-nov mezclan las dos
    políticas. (La regla sí se midió hacia atrás, pero sobre los snapshots
    diarios de git, no sobre el tracker.)
    """
    import pandas as pd
    if df is None or len(df) == 0 or columna not in df.columns:
        return df
    up = pd.to_numeric(df[columna], errors='coerce')
    # NaN se conserva: "sin dato de upside" no es lo mismo que "upside alto",
    # y descartarlo sesgaría la muestra hacia las que sí tienen cobertura.
    # Con grupo guardado (desde 7-nov-2026) ya pasó la puerta: sí es política vigente.
    con_grupo = (df['value_grupo'].fillna('').astype(str) != '') if 'value_grupo' in df.columns else False
    return df[~(up >= UPSIDE_ALTO) | con_grupo]
