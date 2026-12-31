#!/usr/bin/env python3
"""
FUNDAMENTAL SCORING SYSTEM
Sistema completo de análisis fundamental para complementar señales técnicas

Componentes (Weighted Score 0-100):
1. Earnings Quality (30%) - Calidad y crecimiento de ganancias
2. Growth Acceleration (25%) - Aceleración de crecimiento
3. Relative Strength (20%) - Fuerza relativa vs mercado
4. Financial Health (15%) - Salud financiera
5. Catalyst Timing (10%) - Timing de catalizadores

No requiere API keys externas - solo yfinance
"""
import yfinance as yf
import pandas as pd
import numpy as np
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import time
import random
import argparse
from typing import Dict, List, Optional

from cuentas_sec import ventas_al_dia
from currency_normalizer import normalize_info
from value_bands import PER_ANCLA_MAX, PER_ANCLA_MIN, UPSIDE_ALTO, UPSIDE_PE_ABSURDO
from financial_cross_check import (con_ventas, derive_from_statements, check_coherence, mismo_periodo_hace,
                                   tramo_seguido, ultimos_seguidos)

try:
    from ai_data_fetcher import fetch_missing_financials as _ai_fetch
except ImportError:
    _ai_fetch = None


def _yf_ticker_with_retry(ticker: str, max_retries: int = 4) -> yf.Ticker:
    """Return a yf.Ticker object, with a small initial delay to reduce 429s."""
    return yf.Ticker(ticker)


def _yf_info_with_retry(stock: yf.Ticker, max_retries: int = 4) -> dict:
    """Fetch .info with exponential backoff on 429 / rate-limit errors."""
    delay = 3.0
    for attempt in range(max_retries):
        try:
            info = stock.info
            # yfinance returns {} or {'trailingPegRatio': None, ...} on soft failures
            if info and len(info) > 5:
                return info
            # Short sleep and retry if response looks empty
            time.sleep(delay)
            delay = min(delay * 2, 30)
        except Exception as e:
            msg = str(e).lower()
            if '429' in msg or 'too many' in msg or 'rate' in msg:
                jitter = random.uniform(0, delay * 0.3)
                print(f"   ⏳ Rate limited — waiting {delay:.0f}s (attempt {attempt+1}/{max_retries})")
                time.sleep(delay + jitter)
                delay = min(delay * 2, 60)
            else:
                raise
    return {}

def _company_name(info: dict, fallback: str) -> str:
    """longName primero: shortName trae basura de formato de bolsa en tickers
    europeos (verificado en vivo): 'SAP SE                        I' en vez
    de 'SAP SE', 'UNILEVER PLC ORD 3.5P' en vez de 'Unilever PLC'. En US
    ambos suelen coincidir, así que no hay downside."""
    return str(info.get('longName') or info.get('shortName') or fallback).strip()


# Techo de crecimiento proyectable a cinco años en el DCF y el P/E justo. El
# anterior era del 30-35%: nadie crece un 30% anual durante cinco años, y la
# fuente del dato lo empeoraba (ver `crecimiento_sostenible`).
TECHO_CRECIMIENTO = 0.15
# El suelo estaba en +3%: a un negocio cuyos ingresos CAEN se le proyectaba
# crecimiento positivo igualmente. OXY, 17-sep-2026: ingresos -16,2% anual a
# tres años y el DCF la valoraba un 60% por encima del precio, porque el suelo
# le regalaba un +3%. Un negocio puede decrecer, y el modelo tiene que poder
# decirlo. -10% como suelo: por debajo, la empresa se está apagando y un DCF
# no es la herramienta para valorar eso.
SUELO_CRECIMIENTO = -0.10
# Techo del crecimiento con que se divide el P/E en el PEG. Más alto que el del
# DCF porque Lynch admite crecedores rápidos del 20-30%, pero con techo: el
# `earningsGrowth` de yfinance es de UN trimestre contra el mismo de hace un
# año, y sobre una base hundida sale 186,8% (THC) — PEG 0,06 —, o AMZN 0,10 y
# GOOG 0,08. Ninguno es un crecimiento que nadie espere sostener.
TECHO_CRECIMIENTO_PEG = 0.30

VENTANA_OBJETIVOS_DIAS = 90


def objetivo_minimo_vigente(minimo_yahoo, cambios, ahora=None, dias=VENTANA_OBJETIVOS_DIAS):
    """El objetivo más bajo entre el agregado de Yahoo y el último de cada casa.

    `targetLowPrice` de Yahoo es un agregado que tarda en reflejar los recortes:
    el 28-sep-2026 daba 250 para MCD cuando Melius acababa de bajar a 230
    (anterior 250). `upgrades_downgrades` trae el objetivo por casa y fecha, así
    que se toma el último de cada una dentro de la ventana y se queda el menor de
    los dos. Nunca sube el mínimo: si la tabla falla o está vacía, vale Yahoo.
    """
    candidatos = [float(minimo_yahoo)] if minimo_yahoo else []
    try:
        if cambios is not None and len(cambios):
            df = cambios.copy()
            df.index = pd.to_datetime(df.index, errors='coerce')
            if df.index.tz is not None:
                df.index = df.index.tz_localize(None)
            corte = (pd.Timestamp(ahora) if ahora is not None else pd.Timestamp.now()) \
                - pd.Timedelta(days=dias)
            df['currentPriceTarget'] = pd.to_numeric(df['currentPriceTarget'], errors='coerce')
            df = df[df.index.notna() & (df.index >= corte) & (df['currentPriceTarget'] > 0)]
            if len(df):
                ultimo = df.sort_index().groupby('Firm')['currentPriceTarget'].last()
                candidatos.append(float(ultimo.min()))
    except (KeyError, TypeError, ValueError):
        pass
    return min(candidatos) if candidatos else None



# Coste del capital propio por CAPM: tipo sin riesgo + beta × prima de riesgo.
# El tipo del bono a 10 años y la prima se revisan a mano; no valen un dato de
# mercado porque son supuestos del modelo, no observaciones.
TIPO_SIN_RIESGO = 0.043
PRIMA_DE_RIESGO = 0.045
# Suelo y techo. El suelo NO es el CAPM puro: con beta 0,41 el CAPM da 6,2%, y
# a ese descuento el valor terminal se dispara (con un terminal del 3%, el
# múltiplo implícito es 29x y CBOE salía valorada en 897$ cotizando a 270$).
# 7,5% es el orden del retorno histórico de la renta variable, y es el suelo de
# lo que tiene sentido exigirle a una acción por muy estable que sea.
DESCUENTO_MIN, DESCUENTO_MAX = 0.075, 0.12

# Cuánto del flujo operativo se puede comer el capex antes de que el «flujo de
# caja libre» deje de ser lo que gana el dueño.
#
# Un DCF sobre el FCF de los últimos doce meses trata el capex de CRECER como
# si fuera el de MANTENERSE. En una empresa en pleno ciclo inversor eso no
# valora el negocio: valora lo que sobra después de una decisión de inversión
# que precisamente se toma porque se espera que rente.
#
# Medido el 23-sep-2026 sobre una muestra aleatoria de 45 del universo:
#
#     capex/flujo operativo mediano   18%      (p75: 30%)
#     por encima del 50%              16% de las empresas · DCF mediano -77,4%
#     por debajo del 50%              84% de las empresas · DCF mediano -13,0%
#
# O sea: la sensación de que «el DCF dice que todo está caro» la producía ese
# 16%. MSFT (capex 63% del operativo) salía valorada en 179 $ cotizando a 498;
# AMZN (82%) en 41,51 $ cotizando a 255. El resto del universo da un -13%
# mediano, que es una postura conservadora normal, no un modelo roto.
CAPEX_SOBRE_OPERATIVO_MAX = 0.50

# El crecimiento no se mantiene cinco años y se corta de golpe: decae hacia el
# terminal. Sin este desvanecimiento, proyectar el 12-15% actual durante un
# lustro y luego pegarle una perpetuidad daba valores del doble del precio.
#
# 3,5% desde el 24-sep-2026, decisión del usuario. Estaba en 2,5% y eso metía
# en el modelo un margen de seguridad del ~20% SIN DECIRLO: medido el
# 23-sep-2026 sobre las 139 empresas con DCF publicado, el modelo consideraba
# valor justo 18,7x de FCF (a g=10%) mientras el mercado pagaba una mediana de
# 23,4x. De ahí salía el -19% de upside mediano, y de ahí que el aviso de
# «tus modelos contradicen al analista» saltara en 60 tickers de 139: una
# bandera que se levanta en el 43% de los casos no distingue nada.
#
# Múltiplo justo que da cada calibración a g=10%:
#
#     terminal 2,5%, fase de 5 años   18,7x   ← margen del 20% incorporado
#     terminal 3,5%, fase de 5 años   21,8x   ← esta
#     fase de 10 años                 21,5x
#     las dos juntas                  24,7x   ≈ mercado, sin margen
#
# 3,5% es el crecimiento nominal de una economía madura a largo plazo (real
# ~2% + inflación objetivo ~2%, con algo de descuento). Deja algo de colchón
# sin llamar cara a toda empresa de calidad.
#
# OJO al tope de abajo: con el descuento en su suelo (7,5%), `min(...)` deja
# el terminal justo en 3,5%, así que para los negocios más estables esta
# constante ya no muerde y manda el margen sobre el descuento.
CRECIMIENTO_TERMINAL = 0.035
MARGEN_SOBRE_TERMINAL = 0.04   # r - g_terminal nunca por debajo de esto


def coste_del_capital(info: Dict) -> float:
    """Lo que hay que exigirle a ESTA empresa, no a todas por igual.

    El DCF descontaba al 10% fijo. A McDonald's, con beta 0,414, le exigía lo
    mismo que a una tecnológica: su coste por CAPM es 6,2%, y con el 10% su
    valoración salía un 31% por debajo del precio. Ese "está cara" era el
    descuento, no la empresa. Me pasó a mí haciendo el análisis a mano el
    17-sep-2026 y llegué a decirle al usuario que McDonald's cotizaba por
    encima de su valor; la beta lo desmintió.

    Sin beta utilizable se usa 1,0, que devuelve el 8,8% — más exigente que la
    media del universo y por tanto conservador.
    """
    beta = info.get('beta')
    try:
        b = float(beta) if beta is not None else 1.0
    except (TypeError, ValueError):
        b = 1.0
    if not (0.1 < b < 3.0):
        b = 1.0
    return max(DESCUENTO_MIN, min(TIPO_SIN_RIESGO + b * PRIMA_DE_RIESGO, DESCUENTO_MAX))


# La beta de ayer vale mientras no tenga más de un mes: se mueve despacio (Yahoo la
# calcula con cinco años de datos mensuales).
BETA_VALIDA_DIAS = 30


def _beta_utilizable(beta) -> Optional[float]:
    try:
        b = float(beta)
    except (TypeError, ValueError):
        return None
    return b if 0.1 < b < 3.0 else None


def beta_con_memoria(info: Dict, anterior: Optional[tuple], hoy) -> tuple[Dict, Dict]:
    """La beta de hoy o, si Yahoo no la da, la última que dio.

    TJX, 20-nov-2026: Yahoo no devolvió la beta un día, el descuento pasó del 7,5 %
    al 8,8 % de la beta 1,0 y el DCF, de 147,58 $ a 111,29 $ con el mismo flujo; al
    día siguiente, vuelta a 147,58. La empresa no había cambiado.

    `anterior` es (beta, fecha en que Yahoo la dio). Devuelve el `info` que usar y
    las columnas que guardar, para que la de mañana tenga de dónde salir.
    """
    b = _beta_utilizable(info.get('beta'))
    if b is not None:
        return info, {'beta': b, 'beta_fecha': hoy.isoformat()}
    if anterior:
        b_ant, fecha = _beta_utilizable(anterior[0]), anterior[1]
        if b_ant is not None and fecha and 0 <= (hoy - fecha).days <= BETA_VALIDA_DIAS:
            return {**info, 'beta': b_ant}, {'beta': b_ant, 'beta_fecha': fecha.isoformat()}
    return info, {}


def _ultimo_periodo_con_ventas(estado):
    """Fecha del último periodo con ventas del estado, o None."""
    if not isinstance(estado, pd.DataFrame) or 'Total Revenue' not in estado.index:
        return None
    s = pd.to_numeric(estado.loc['Total Revenue'], errors='coerce').dropna()
    fechas = pd.to_datetime(pd.Index(s.index).astype(str), errors='coerce', format='mixed').dropna()
    return fechas.max().date() if len(fechas) else None


# Desde el 7-dic-2026 Yahoo alterna entre dos versiones de las cuentas: la que trae
# «Total Revenue», que cuadra con la SEC, y la que solo trae «Operating Revenue»,
# que a veces lleva el año anterior distinto. Gartner, 17 y 18-dic: con la primera,
# 1.505 contra 1.524 M$ (-1,3 %, lo que dice la SEC); con la segunda, contra 1.469
# (+2,4 %), y entró en Prioridad un día para salir al siguiente. Ese día cambió el
# crecimiento de 33 de las 172. La segunda no pisa lo que dio la primera para el
# mismo trimestre; si trae un trimestre nuevo, manda el dato nuevo.
VENTAS_VALIDAS_DIAS = 120


def ventas_con_memoria(crec, fuente: str, trimestre, anterior: Optional[tuple], hoy) -> Dict:
    """Las columnas de ventas que publicar.

    `crec`, `fuente` y `trimestre` son los de hoy (fuente: 'Total Revenue' u
    'Operating Revenue'; trimestre: fecha del último periodo con ventas).
    `anterior` es (crecimiento, fuente, trimestre, fecha) de la última ficha.
    """
    hoy_dato = {'rev_growth_yoy': crec, 'ventas_fuente': fuente,
                'ventas_trimestre': trimestre.isoformat() if trimestre else None,
                'ventas_fecha': hoy.isoformat()}
    if fuente != 'Operating Revenue' or not anterior:
        return hoy_dato
    c_ant, f_ant, t_ant, fecha_ant = anterior
    if (f_ant in ('Total Revenue', 'SEC') and c_ant is not None and not pd.isna(c_ant) and t_ant and fecha_ant
            and 0 <= (hoy - fecha_ant).days <= VENTAS_VALIDAS_DIAS
            and (trimestre is None or t_ant >= trimestre)):
        return {'rev_growth_yoy': float(c_ant), 'ventas_fuente': f_ant,
                'ventas_trimestre': t_ant.isoformat(), 'ventas_fecha': fecha_ant.isoformat()}
    return hoy_dato


def crecimiento_sostenible(info: Dict) -> Optional[float]:
    """La tasa que se puede proyectar cinco años, no la del último trimestre.

    `earningsGrowth` es el crecimiento del BENEFICIO, y se contamina con
    cualquier apunte de debajo de la línea operativa. YUM, 17-sep-2026: +131,6%
    — un crédito fiscal de 320M en un trimestre. Con el tope antiguo del 30%,
    el DCF proyectaba cinco años al 30% y valoraba la acción en 266$ cotizando
    a 137$. Ese +93,7% de upside era enteramente un apunte contable.

    El crecimiento de INGRESOS no tiene esa contaminación: una venta de activos
    o un ajuste fiscal no aparece en la línea de arriba. Se toma el MENOR de los
    dos, que es lo conservador: si el beneficio crece menos que las ventas, los
    márgenes se están estrechando y eso también hay que recogerlo.

    Comprobación: con esto el DCF de YUM da ~130$ contra los 132$ que sale de
    hacerlo a mano con el flujo de caja real. Antes daba 266$.

    Lo que el mínimo NO puede hacer es mezclar horizontes. Tres años contra un
    trimestre no miden lo mismo, y quedarse con el peor de los dos no es ser
    conservador: es dejar que un trimestre malo decida un lustro. Por eso los
    trimestrales solo votan cuando no hay ninguna serie anual.
    """
    # Tres años manda sobre el trimestre, y en los DOS sentidos.
    #
    # Esto ya estaba escrito para el lado de arriba: `revenueGrowth` es de un
    # trimestre y en un cíclico dispara la proyección (OXY +53,4% trimestral ->
    # DCF de 123 $ con la acción a 59 $). La solución de entonces fue meter
    # `revenueGrowth3y` como un candidato MÁS del mínimo, y eso solo arregla
    # el lado optimista: el mínimo sigue cogiendo el trimestre en cuanto el
    # trimestre es malo.
    #
    # Medido el 23-sep-2026 sobre 22 empresas, en NUEVE decidía un trimestre
    # suelto y en cinco lo mandaba al suelo del -10%. WMT crece un 5,3% anual
    # a tres años; un trimestre de beneficio a -9,1% hacía que el DCF la
    # proyectara encogiendo un lustro y la valorara en 31,64 $ cotizando a
    # 110 $. Lo mismo CP (+19,6% a tres años, -13,5% en un trimestre) y ETN
    # (+9,8% contra -15,9%).
    #
    # Coger el MENOR de ingresos y beneficio se mantiene, porque si el
    # beneficio crece menos que las ventas los márgenes se estrechan y eso hay
    # que recogerlo. Lo que no vale es comparar tres años contra un trimestre:
    # no miden lo mismo, así que el trimestral solo vota cuando no hay serie
    # anual con la que medir.
    largos, trimestrales = [], []
    for clave, destino in (('revenueGrowth3y', largos), ('earningsGrowth3y', largos),
                           ('earningsGrowth', trimestrales), ('revenueGrowth', trimestrales)):
        v = info.get(clave)
        try:
            if v is not None:
                destino.append(float(v))
        except (TypeError, ValueError):
            continue
    # Si las cuentas anuales no traen con qué calcular el BPA, el beneficio no
    # puede quedarse sin voto: las ventas solas son el lado optimista del mínimo.
    # El 17-dic-2026, con esas filas ausentes en toda la versión de Yahoo, PSA
    # pasó de un DCF de 233 $ a 334 $ y LEN de 35 $ a 45 $, y volvieron al día
    # siguiente. Ahí vota el beneficio del trimestre, como antes de leer las
    # ventas a 3 años. Con un BPA negativo en un extremo (filas presentes) no
    # cambia nada.
    if largos and info.get('bpaAnualSinFilas') and info.get('earningsGrowth') is not None:
        try:
            largos.append(float(info['earningsGrowth']))
        except (TypeError, ValueError):
            pass
    candidatos = largos or trimestrales
    if not candidatos:
        return None
    return max(SUELO_CRECIMIENTO, min(min(candidatos), TECHO_CRECIMIENTO))


def ultimo_split(info: Dict) -> Dict:
    """{'ultimo_split_fecha': 'AAAA-MM-DD', 'ultimo_split_factor': acciones nuevas por cada vieja}."""
    fecha, factor = info.get('lastSplitDate'), str(info.get('lastSplitFactor') or '')
    try:
        nuevas, viejas = (float(x) for x in factor.split(':'))
        return {'ultimo_split_fecha': datetime.fromtimestamp(fecha, tz=timezone.utc).date().isoformat(),
                'ultimo_split_factor': round(nuevas / viejas, 4)}
    except (TypeError, ValueError, ZeroDivisionError, OSError):
        return {'ultimo_split_fecha': None, 'ultimo_split_factor': None}


def flujo_y_capex_de(info: Dict) -> tuple:
    """Flujo operativo y capex del mismo periodo (`financial_cross_check.flujo_y_capex`).

    Sin ese par, los de `info`: es lo que llega cuando no se han leído los
    estados, y entonces no hay capex que mezclar.
    """
    if info.get('fcfOperativo') is not None and info.get('fcfCapex') is not None:
        return info['fcfOperativo'], info['fcfCapex']
    return info.get('operatingCashflow'), info.get('capitalExpenditure')


def fcf_fiable(info: Dict) -> Optional[float]:
    """El flujo de caja libre, prefiriendo el que sale del estado de flujos.

    `freeCashflow` de yfinance es un campo CALCULADO por ellos, y se desvía del
    estado de flujos con frecuencia y sin patrón. Medido el 17-sep-2026:

        YUM   declarado   833M   ·  operativo - capex  1.679M   (la MITAD)
        MCD   declarado 6.262M   ·  operativo - capex  7.761M   (-19%)

    No es un detalle: con 833M el FCF yield de YUM salía 2,22% cuando el real
    es 4,48%, y el DCF partía de la mitad del flujo — por eso decía que estaba
    un 5,7% cara mientras el modelo de P/E decía +73,7%. Los dos modelos se
    contradecían porque los dos tenían el input roto.

    `financial_cross_check` YA detectaba esta discrepancia y la imprimía; luego
    se usaba el dato malo igualmente. Detectar sin actuar no sirve de nada.

    Operativo menos capex es la definición, y sale de cifras que la empresa
    reporta. Ese manda; el declarado solo se usa si no hay estado de flujos.
    """
    ocf, capex = flujo_y_capex_de(info)
    declarado = info.get('freeCashflow')
    try:
        if ocf and capex:
            bruto = float(ocf) - abs(float(capex))
            # Lo que se lleva el socio minoritario de una filial consolidada no
            # es del accionista (ver `peso_de_minoritarios_en_fcf`).
            peso = float(info.get('minoritariosSobreFcf') or 0)
            return bruto * (1 - peso) if bruto > 0 else bruto
    except (TypeError, ValueError):
        pass
    try:
        return float(declarado) if declarado else None
    except (TypeError, ValueError):
        return None


# Cuánto puede crecer el BPA por encima del resultado operativo sin que la
# diferencia sea contable: recompras (~2-3%/año), apalancamiento operativo e
# impuestos. Por encima de esta holgura, el exceso no cuenta como calidad de
# beneficios. Ver la nota de YUM en `_calculate_earnings_quality_score`.
HOLGURA_BPA_SOBRE_OPERATIVO = 25.0


# Techo del score de calidad de beneficios cuando el crecimiento no viene del
# negocio. No es un castigo: es que el máximo significa «beneficios de máxima
# calidad» y eso no se puede decir de una venta de activos.
CALIDAD_MAX_SIN_RESPALDO = 85.0

# Separación máxima entre el P/E más alto y el más bajo de la serie, medida en
# veces la mediana. Por encima, la «mediana» no describe a qué múltiplo cotiza
# la empresa: la decide un año suelto.
#
# El corte sale de medir el universo publicado (131 empresas con objetivo por
# P/E, 23-sep-2026), no de elegir un número redondo:
#
#     dispersión < 1,0   117 empresas   |upside| mediano 14-20%   normal
#     dispersión 1,0-1,5   5 empresas   |upside| mediano 22%      aún sano
#     dispersión >= 1,5    9 empresas   |upside| mediano 52-59%   disparates
#
# Los nueve de arriba son los que daban objetivos como HRI 30,95 sobre un
# precio de 144 (-78%) con una dispersión de 251, o UBER -39% con 3,20. El
# `fragil` ya lo marcaba desde que se escribió `serie_per_historica` — pero
# NADIE leía la bandera: viajaba hasta el CSV publicado y ahí se quedaba,
# mientras el objetivo salía a la app como cualquier otro.
PER_ANCLA_DISPERSION_MAX = 1.5

# Reducción anual de acciones a partir de la cual la recompra cuenta como
# «activa». Con cualquier recompra valía y la etiqueta salía True en 41 de 42
# picks: casi toda empresa grande recompra algo, aunque solo sea para tapar la
# emisión a empleados.
RECOMPRA_MATERIAL_PCT = 1.0

# Una cotización que ya no se negocia sigue dando precio: el último. Ashtead se
# fue a Nueva York el 2-mar-2026 (SUNB) y Yahoo siguió sirviendo AHT.L a 5.328
# peniques, con el historial parado desde el 27-feb. CRH.L, al revés: historial
# vivo en torno a 7.800 y `currentPrice` clavado en 8.848. Las dos salieron 14
# días cada una como VALUE con un precio que no existía, y el tracker les
# apuntó stops «saltados» al séptimo día que eran el error del precio.
# Medido el 29-oct-2026: ninguna del universo pasa de un 3% ni de un día.
MAX_DIAS_SIN_COTIZAR = 10
MAX_DESVIO_PRECIO_CIERRE_PCT = 10.0


def cotizacion_muerta(precio, hist: pd.DataFrame, hoy: pd.Timestamp | None = None) -> str | None:
    """Motivo si el precio no es el de un valor que se negocia hoy; None si vale.

    Sin historial no se juzga: un rate-limit no es una cotización muerta.
    """
    if hist is None or hist.empty or 'Close' not in hist:
        return None
    ultima = hist.index[-1]
    hoy = hoy if hoy is not None else pd.Timestamp.now(tz=ultima.tz)
    if (hoy - ultima).days > MAX_DIAS_SIN_COTIZAR:
        return f'sin cotizar desde el {ultima:%d-%m-%Y}'
    cierre = float(hist['Close'].iloc[-1])
    if precio and cierre > 0 and abs(float(precio) / cierre - 1) * 100 > MAX_DESVIO_PRECIO_CIERRE_PCT:
        return f'precio {float(precio):.2f} contra un último cierre de {cierre:.2f}'
    return None

# Negocios donde el «flujo de caja operativo» NO es flujo libre para el
# accionista: en un banco incluye el movimiento de depósitos y préstamos, y en
# una aseguradora las primas cobradas y las reservas. Descontar eso como si
# fuera caja disponible da resultados sin sentido — el 18-sep-2026 había 22
# financieras con DCF publicado y once con más del 40% de desviación:
#
#     COF +411%   ·   PGR +176%   ·   FHN +83%   ·   BLK -68%   ·   BAC -51%
#
# No se descarta el sector entero: las bolsas y los proveedores de datos
# (CBOE, ICE, SPGI, MSCI, MCO, NDAQ, FDS) son negocios normales que cobran por
# un servicio, y ahí el DCF sí dice algo.
INDUSTRIAS_SIN_DCF = (
    'bank', 'insurance', 'asset management',
    'capital markets', 'mortgage', 'financial conglomerates',
)

# «Credit Services» mete en la misma etiqueta dos negocios que no se parecen:
#
#     V, MA        cobran una comisión por transacción, no prestan
#     COF, ALLY    prestan y viven del diferencial de tipos
#     AXP          presta y además tiene banco
#
# Excluir a Visa y Mastercard del DCF porque comparten etiqueta con Capital
# One es un error de clasificación: su flujo operativo SÍ es caja libre para
# el accionista. Son dos de las mejores del universo por margen y se quedaban
# sin uno de los tres modelos de valoración.
#
# La industria no los separa, pero el dato sí: ingreso neto por intereses
# sobre ingresos totales, medido el 19-sep-2026.
#
#     V   -1%    MA   -2%          |   AXP  35%   COF 110%   ALLY 154%
#
# Quien presta lo tiene positivo y grande; una red de pagos lo tiene
# NEGATIVO, porque paga intereses por su deuda y no cobra por prestar. El
# corte en 25% deja a AXP fuera del DCF, que es lo correcto.
INDUSTRIAS_AMBIGUAS = ('credit services',)
PESO_INTERESES_PRESTAMISTA = 0.25


def dcf_aplicable(info: Dict) -> tuple[bool, Optional[str]]:
    """¿Tiene sentido descontar flujos en este negocio?"""
    ocf, capex = flujo_y_capex_de(info)
    try:
        if ocf and capex and float(ocf) > 0:
            peso = abs(float(capex)) / float(ocf)
            if peso >= CAPEX_SOBRE_OPERATIVO_MAX:
                return False, (f'el capex se lleva el {peso:.0%} del flujo operativo: '
                               f'lo que queda no es lo que gana el dueño, es lo que '
                               f'sobra tras decidir invertir')
    except (TypeError, ValueError, ZeroDivisionError):
        pass

    industria = str(info.get('industry') or '').lower()
    for clave in INDUSTRIAS_SIN_DCF:
        if clave in industria:
            return False, (f'{info.get("industry")}: el flujo operativo son depósitos, '
                           f'préstamos o primas, no caja libre para el accionista')

    for clave in INDUSTRIAS_AMBIGUAS:
        if clave not in industria:
            continue
        peso = info.get('netInterestIncomeShare')
        if peso is None:
            # Sin el dato no se puede distinguir una red de pagos de un
            # prestamista, y equivocarse hacia el DCF publica una valoración
            # inventada. Se mantiene la exclusión, diciendo por qué.
            return False, (f'{info.get("industry")}: no se ha podido comprobar si '
                           f'vive del diferencial de tipos; sin ese dato no se '
                           f'descuentan flujos')
        try:
            peso = float(peso)
        except (TypeError, ValueError):
            return False, f'{info.get("industry")}: peso de intereses ilegible'
        if peso >= PESO_INTERESES_PRESTAMISTA:
            return False, (f'{info.get("industry")}: el {peso:.0%} de sus ingresos es '
                           f'margen de intereses — presta, no cobra comisiones')
        # Red de pagos: el flujo operativo sí es caja libre.
        return True, None

    return True, None


def margen_operativo_12m(stock) -> Optional[float]:
    """Resultado operativo sobre ventas de los últimos cuatro trimestres, o None."""
    try:
        q = con_ventas(stock.quarterly_income_stmt)
        if not isinstance(q, pd.DataFrame) or 'Operating Income' not in q.index or 'Total Revenue' not in q.index:
            return None
        op = ultimos_seguidos(q.loc['Operating Income'], 4)
        ventas = ultimos_seguidos(q.loc['Total Revenue'], 4)
        if op is None or ventas is None or list(op.index) != list(ventas.index) or ventas.sum() <= 0:
            return None
        return float(op.sum() / ventas.sum())
    except Exception:
        return None


class FundamentalScorer:
    """Sistema de scoring fundamental completo"""

    def __init__(self, as_of_date: Optional[str] = None):
        """Initialize Fundamental Scorer

        Args:
            as_of_date: Historical date (YYYY-MM-DD) for scoring. Prevents look-ahead bias.
        """
        self.cache_dir = Path('cache/fundamentals')
        self.cache_dir.mkdir(parents=True, exist_ok=True)

        # 🔴 FIX LOOK-AHEAD BIAS: Store as_of_date
        self.as_of_date = as_of_date
        if as_of_date:
            self.as_of_date_dt = datetime.strptime(as_of_date, '%Y-%m-%d')
            print(f"📅 Fundamental Scorer: Historical mode (as_of_date={as_of_date})")
        else:
            self.as_of_date_dt = datetime.now()

        # Weights para el fundamental score
        self.weights = {
            'earnings_quality': 0.30,    # 30% - Calidad de ganancias
            'growth_acceleration': 0.25, # 25% - Aceleración de crecimiento
            'relative_strength': 0.20,   # 20% - Fuerza relativa
            'financial_health': 0.15,    # 15% - Salud financiera
            'catalyst_timing': 0.10      # 10% - Timing de catalizadores
        }

    def _beta_anterior(self, ticker: str) -> Optional[tuple]:
        """(beta, fecha) de la última ficha publicada; en modo histórico, nada."""
        if self.as_of_date:
            return None
        if getattr(self, '_betas', None) is None:
            self._betas = {}
            try:
                prev = pd.read_csv('docs/fundamental_scores.csv', usecols=['ticker', 'beta', 'beta_fecha'])
            except (FileNotFoundError, ValueError):
                prev = pd.DataFrame()
            for t, b, f in prev.dropna().itertuples(index=False):
                try:
                    self._betas[t] = (float(b), datetime.strptime(str(f)[:10], '%Y-%m-%d').date())
                except ValueError:
                    pass
        return self._betas.get(ticker)

    def _ventas_anterior(self, ticker: str) -> Optional[tuple]:
        """(crecimiento, fuente, trimestre, fecha) de la última ficha; en modo histórico, nada."""
        if self.as_of_date:
            return None
        if getattr(self, '_ventas', None) is None:
            self._ventas = {}
            try:
                prev = pd.read_csv('docs/fundamental_scores.csv', usecols=[
                    'ticker', 'rev_growth_yoy', 'ventas_fuente', 'ventas_trimestre', 'ventas_fecha'])
            except (FileNotFoundError, ValueError):
                prev = pd.DataFrame()
            for t, c, f, tr, fe in prev.dropna().itertuples(index=False):
                try:
                    self._ventas[t] = (float(c), str(f), datetime.strptime(str(tr)[:10], '%Y-%m-%d').date(),
                                       datetime.strptime(str(fe)[:10], '%Y-%m-%d').date())
                except ValueError:
                    pass
        return self._ventas.get(ticker)

    def score_ticker(self, ticker: str) -> Dict:
        """
        Análisis fundamental completo con scoring

        Returns:
            Dict con scores y detalles fundamentales
        """
        print(f"📊 Scoring fundamentales: {ticker}")

        try:
            stock = _yf_ticker_with_retry(ticker)
            info = _yf_info_with_retry(stock)
            if not info:
                print(f"   ❌ Error: sin datos de yfinance (rate limit persistente)")
                return self._get_empty_result(ticker)

            # Los estados financieros pueden venir en otra divisa que la
            # cotización (ADR y bolsas europeas). Se normaliza ANTES de calcular
            # nada: si no, los ratios mezclan divisas — ATLKY daba 25% de FCF
            # yield contra un 2.6% real. Ver currency_normalizer.
            info, fx_meta = normalize_info(info, ticker)

            # Huecos de `info` que sí están en los estados financieros: fuente
            # primaria, misma divisa, sin preguntarle a nadie. Y cuadre contable
            # — si acciones × precio no da la capitalización, los ratios por
            # acción no sirven aunque la divisa esté bien (ADR).
            info, _derived = derive_from_statements(
                stock, info,
                fx_to_major=fx_meta['fx_to_major'] if fx_meta.get('fx_reliable', True) else None,
                fx_to_price=fx_meta.get('fx_to_price', 1.0))
            coherence = check_coherence(info, ticker)
            info, beta_meta = beta_con_memoria(info, self._beta_anterior(ticker),
                                               self.as_of_date_dt.date())

            # Obtener datos necesarios
            quarterly_earnings = self._get_quarterly_earnings(stock)
            financials = self._get_financials(stock)
            price_history = self._get_price_history(stock)
            muerta = None if self.as_of_date else cotizacion_muerta(
                info.get('currentPrice') or info.get('regularMarketPrice'), price_history)
            if muerta:
                print(f"   ❌ {ticker}: cotización muerta ({muerta}) — sin score")
                vacio = self._get_empty_result(ticker)
                vacio['sin_score_motivo'] = f'cotización muerta: {muerta}'
                return vacio

            # Calcular cada componente del score
            earnings_score = self._calculate_earnings_quality_score(
                quarterly_earnings, info
            )

            growth_score = self._calculate_growth_acceleration_score(
                quarterly_earnings, financials
            )
            ventas_meta = ventas_con_memoria(
                growth_score.get('rev_growth_yoy'), financials.get('ventas_de', 'Total Revenue'),
                _ultimo_periodo_con_ventas(financials.get('quarterly_financials')),
                self._ventas_anterior(ticker), self.as_of_date_dt.date())
            # Yahoo se deja a veces el último trimestre: STZ seguía en mayo (-3,3 %) en diciembre.
            nuevas = None if self.as_of_date else ventas_al_dia(
                ticker, ventas_meta['rev_growth_yoy'], ventas_meta['ventas_trimestre'], self.as_of_date_dt.date())
            if nuevas:
                ventas_meta.update(rev_growth_yoy=nuevas[0], ventas_fuente='SEC',
                                   ventas_trimestre=nuevas[1].isoformat())
            if ventas_meta['rev_growth_yoy'] != growth_score.get('rev_growth_yoy'):
                print(f"   ↩️  ventas: {growth_score.get('rev_growth_yoy')} en Yahoo hoy; se publica "
                      f"{ventas_meta['rev_growth_yoy']} ({ventas_meta['ventas_fuente']}, "
                      f"trimestre {ventas_meta['ventas_trimestre']})")
                growth_score['rev_growth_yoy'] = ventas_meta['rev_growth_yoy']
                growth_score.setdefault('details', {})['revenue_growth_yoy'] = ventas_meta['rev_growth_yoy']

            rs_score = self._calculate_relative_strength_score(
                price_history, ticker
            )

            health_score = self._calculate_financial_health_score(
                financials, info, margen_operativo_12m(stock)
            )

            catalyst_score = self._calculate_catalyst_timing_score(
                stock, info
            )

            # Calcular fundamental score total
            fundamental_score = (
                earnings_score['score'] * self.weights['earnings_quality'] +
                growth_score['score'] * self.weights['growth_acceleration'] +
                rs_score['score'] * self.weights['relative_strength'] +
                health_score['score'] * self.weights['financial_health'] +
                catalyst_score['score'] * self.weights['catalyst_timing']
            )

            # Sin cotización no hay dato, y sin dato no hay número. yfinance
            # puede responder con un objeto vacío en vez de fallar: entonces los
            # cinco componentes caen a su neutro (50) y la suma da exactamente
            # 50.0 sobre una fila con precio 0, market cap 0 y todo en NaN. Ese
            # 50.0 no significa "empresa del montón", significa "no lo sabemos",
            # y _get_tier() lo convertía en un '⭐ AVERAGE' — un veredicto de
            # calidad inventado. Caso real: MMC, 15 corridas seguidas (resultó
            # ser un cambio de ticker a MRSH que nadie detectó, justamente
            # porque la fila parecía normal).
            #
            # Se emite vacío (None → celda vacía en el CSV, NaN al leerlo), NO
            # un 50 centinela: un número que hay que saber interpretar es un
            # número que alguien interpretará mal. Los sub-scores van vacíos por
            # lo mismo — eran cinco 50 igual de inventados.
            # El mismo razonamiento, un paso más allá: no hace falta que
            # falle TODO. Sin trimestres se van a su neutro la calidad de
            # beneficios (30%) y la aceleración del crecimiento (25%), o sea
            # el 55% del peso, y el 53 que sale de ahí se publica como una
            # empresa mediocre. El 18-sep-2026 le pasaba a 16 de 164, todos
            # ADR y valores no estadounidenses.
            #
            # El corte es la mitad del peso: por debajo de eso el número lo
            # decide lo que SÍ se midió; por encima, lo decide el relleno.
            _peso_sin_respaldo = sum(
                self.weights[clave]
                for clave, comp in (('earnings_quality', earnings_score),
                                    ('growth_acceleration', growth_score))
                if not comp.get('con_datos', True)
            )
            _price = info.get('currentPrice') or info.get('regularMarketPrice') or 0
            _sin_datos = not _price or float(_price) <= 0
            _sin_respaldo = _peso_sin_respaldo > 0.5
            if _sin_respaldo and not _sin_datos:
                result_motivo = (
                    f'el {_peso_sin_respaldo * 100:.0f}% del score se apoyaría en '
                    f'valores por defecto: no hay estados trimestrales para este valor')
            else:
                result_motivo = None
            if _sin_datos or _sin_respaldo:
                fundamental_score = None
                tier = '❓ SIN DATOS'
                quality = '⚪ Sin datos'
                for _s in (earnings_score, growth_score, rs_score, health_score, catalyst_score):
                    _s['score'] = None
            else:
                tier = self._get_tier(fundamental_score)
                quality = self._get_quality(fundamental_score)

            result = {
                'ticker': ticker,
                'company_name': _company_name(info, ticker),
                'fundamental_score': None if fundamental_score is None else round(fundamental_score, 1),
                'sin_score_motivo': result_motivo,
                # Sobre qué estados se ha medido el crecimiento. En Europa se
                # reporta semestral y para 36 de las 58 del universo curado
                # solo hay anuales: el interanual sale igual de bien, pero
                # quien lea «eps_growth_yoy» tiene derecho a saber si compara
                # trimestre contra trimestre o año contra año.
                'base_periodos': quarterly_earnings.attrs.get('periodo', 'trimestral')
                                 if hasattr(quarterly_earnings, 'attrs') else 'trimestral',
                'tier': tier,
                'quality': quality,

                # Trazabilidad de divisa — quien consuma los ratios sabe si
                # hubo conversión y si es de fiar (ver currency_normalizer)
                'price_currency':     fx_meta.get('price_currency'),
                'financial_currency': fx_meta.get('financial_currency'),
                'fx_applied':         fx_meta.get('fx_applied'),
                'fx_reliable':        fx_meta.get('fx_reliable'),

                # Cuadre contable (financial_cross_check): con per_share_reliable
                # en False los ratios por acción y el DCF no son utilizables
                'per_share_reliable': coherence.get('per_share_reliable'),
                'shares_price_ratio': coherence.get('shares_price_ratio'),
                'coherence_issues':   ' | '.join(coherence.get('issues', []))[:300],

                # Componentes individuales
                'earnings_quality_score': earnings_score['score'],
                'growth_acceleration_score': growth_score['score'],
                'relative_strength_score': rs_score['score'],
                'financial_health_score': health_score['score'],
                'catalyst_timing_score': catalyst_score['score'],

                # RS Line flat columns (Minervini)
                'rs_line_score':       rs_score.get('rs_line_score'),
                'rs_line_percentile':  rs_score.get('rs_line_percentile'),
                'rs_line_at_new_high': rs_score.get('rs_line_at_new_high'),
                'rs_line_trend':       rs_score.get('rs_line_trend'),

                # CANSLIM "A" flat columns — EPS/Revenue Acceleration
                'eps_growth_yoy':    earnings_score.get('eps_growth_yoy'),
                'eps_accelerating':  earnings_score.get('eps_accelerating'),
                'eps_accel_quarters': earnings_score.get('eps_accel_quarters', 0),
                'rev_growth_yoy':    growth_score.get('rev_growth_yoy'),
                'rev_accelerating':  growth_score.get('rev_accelerating'),
                'rev_accel_quarters': growth_score.get('rev_accel_quarters', 0),

                # Detalles de cada componente
                'earnings_details': earnings_score['details'],
                'growth_details': growth_score['details'],
                'rs_details': rs_score['details'],
                'health_details': health_score['details'],
                'catalyst_details': catalyst_score['details'],

                # Datos básicos
                'current_price': info.get('currentPrice', info.get('regularMarketPrice', 0)),
                'market_cap': info.get('marketCap', 0),
                'sector': info.get('sector', 'N/A'),
                'industry': info.get('industry', 'N/A'),

                # Short Interest (combustible para short squeeze)
                **self._extract_short_interest(info),

                # 52-Week High Proximity (Minervini: comprar cerca de máximos)
                **self._extract_52w_proximity(info),

                # Minervini Trend Template (8-criteria Stage 2 checklist)
                **self._calculate_trend_template(
                    price_history, info, rs_score.get('rs_line_percentile')
                ),

                # Target Prices (analyst consensus + fundamental-based)
                **beta_meta,
                **{k: v for k, v in ventas_meta.items() if k != 'rev_growth_yoy'},
                **self._calculate_target_prices(info, ticker, stock),

                # Value Quality Metrics (FCF, dividends, buybacks, revisions, earnings cal)
                **self._calculate_value_quality_metrics(stock, info, fx_meta),

                # Piotroski F-Score (Proven: +13.4% annual alpha)
                **self._calculate_piotroski_fscore(stock, info),

                # Magic Formula (Greenblatt) + PEG (Lynch)
                **self._calculate_magic_formula_metrics(stock, info),

                # IV vs Realized Volatility (options pricing signal)
                **self._calculate_iv_metrics(stock, price_history),

                # Timestamp
                'analyzed_at': datetime.now().isoformat()
            }

            # `fundamental_score` es None a propósito cuando no hay datos
            # con los que puntuar, y este print lo formateaba con `:.1f`. Eso
            # lanzaba un TypeError que caía al `except` de abajo, así que el
            # ticker acababa en `_get_empty_result` —score 0.0, tier ❌ ERROR—
            # en vez del ❓ SIN DATOS que el bloque de arriba había decidido.
            # La protección estaba escrita y documentada (el caso MMC) y no
            # llegaba a publicarse nunca por una línea de log.
            if fundamental_score is None:
                print(f"   ⚪ Sin score: {result_motivo or 'sin datos de cotización'}")
            else:
                print(f"   ✅ Score: {fundamental_score:.1f}/100 - {quality}")
            return result

        except Exception as e:
            print(f"   ❌ Error: {e}")
            return self._get_empty_result(ticker)

    def _get_quarterly_earnings(self, stock) -> pd.DataFrame:
        """Beneficio por periodo. Trimestral si lo hay; si no, anual.

        Usa quarterly_income_stmt (API actual) para construir un DataFrame
        con columna 'Earnings' compatible con el resto del código.
        quarterly_earnings está deprecated en yfinance reciente y devuelve None.

        EN EUROPA SE REPORTA SEMESTRAL, no trimestral, así que yfinance no
        tiene `quarterly_income_stmt` para la mayoría. Medido el 23-sep-2026:
        36 de las 58 del universo curado europeo —L'Oréal, Air Liquide,
        Hermès, Nestlé, Unilever, Diageo, ASML…— no lo tienen.

        Sin este respaldo, el guardia de «más de la mitad del score sería
        relleno» (19-sep-2026) las dejaba a TODAS sin score. No se notó
        porque el scanner europeo reutilizaba el CSV del 18 mirando el mtime,
        que en CI siempre parece de hoy: un bug tapaba al otro.

        El periodo viaja en `.attrs['periodo']` para que quien mida un
        interanual sepa cuántas filas tiene que retroceder — 4 con trimestres,
        1 con años.
        """
        try:
            qi = stock.quarterly_income_stmt
            periodo = 'trimestral'
            # Cinco columnas, no una: para un interanual hace falta el mismo
            # trimestre del año pasado, que está cuatro atrás. Air Liquide
            # devuelve UN trimestre suelto —ni vacío ni utilizable—, y con
            # `.empty` como única comprobación se quedaba en el camino
            # trimestral y salía sin score igual que si no hubiera nada.
            if qi is None or qi.empty or getattr(qi, 'shape', (0, 0))[1] < 5:
                anual = stock.income_stmt
                if anual is not None and not anual.empty:
                    qi, periodo = anual, 'anual'
            if qi is None or qi.empty:
                return pd.DataFrame()

            # Buscar fila de Net Income
            ni_row = None
            for candidate in ['Net Income From Continuing Operation Net Minority Interest',
                               'Net Income Common Stockholders',
                               'Net Income From Continuing And Discontinued Operation',
                               'Net Income']:
                if candidate in qi.index:
                    ni_row = candidate
                    break

            if ni_row is None:
                return pd.DataFrame()

            series = qi.loc[ni_row].sort_index(ascending=False)
            earnings = pd.DataFrame({'Earnings': series.values}, index=series.index)

            # El resultado OPERATIVO, para poder saber si el beneficio viene
            # del negocio o de debajo de esa línea. Sin esto, un beneficio neto
            # MAYOR que el operativo —venta de activos, ajuste fiscal,
            # refranquiciamiento— puntuaba como calidad de beneficios.
            for cand in ('Operating Income', 'EBIT', 'Total Operating Income As Reported'):
                if cand in qi.index:
                    op = qi.loc[cand].sort_index(ascending=False)
                    earnings['Operating'] = pd.Series(op.values, index=op.index).reindex(earnings.index)
                    break

            # FIX LOOK-AHEAD BIAS: solo datos hasta as_of_date
            if self.as_of_date and isinstance(earnings.index, pd.DatetimeIndex):
                earnings = earnings[earnings.index <= self.as_of_date_dt]

            earnings.attrs['periodo'] = periodo
            return earnings
        except:
            pass
        return pd.DataFrame()

    def _get_financials(self, stock) -> Dict:
        """Obtiene datos financieros

        Returns:
            Dict with quarterly financials reported before as_of_date (if specified)
        """
        try:
            crudo = stock.quarterly_financials
            quarterly_financials = con_ventas(crudo)
            quarterly_balance_sheet = stock.quarterly_balance_sheet
            # Ver la nota de `_get_quarterly_earnings`: en Europa se reporta
            # semestral y yfinance no trae trimestrales para 36 de las 58 del
            # universo curado. Con los anuales el interanual se mide igual de
            # bien —mejor, de hecho: no hay estacionalidad que corregir—, solo
            # hay que retroceder 1 fila en vez de 4.
            periodo = 'trimestral'
            if (quarterly_financials is None
                    or getattr(quarterly_financials, 'empty', True)
                    or getattr(quarterly_financials, 'shape', (0, 0))[1] < 5):
                crudo_anual = stock.financials
                anual = con_ventas(crudo_anual)
                if anual is not None and not getattr(anual, 'empty', True):
                    quarterly_financials, periodo, crudo = anual, 'anual', crudo_anual
            if quarterly_balance_sheet is None or getattr(quarterly_balance_sheet, 'empty', True):
                quarterly_balance_sheet = stock.balance_sheet

            # 🔴 FIX LOOK-AHEAD BIAS: Filter financials by date
            if self.as_of_date:
                # Filter quarterly financials
                if quarterly_financials is not None and not quarterly_financials.empty:
                    if isinstance(quarterly_financials.columns, pd.DatetimeIndex):
                        quarterly_financials = quarterly_financials.loc[:, quarterly_financials.columns <= self.as_of_date_dt]

                # Filter balance sheet
                if quarterly_balance_sheet is not None and not quarterly_balance_sheet.empty:
                    if isinstance(quarterly_balance_sheet.columns, pd.DatetimeIndex):
                        quarterly_balance_sheet = quarterly_balance_sheet.loc[:, quarterly_balance_sheet.columns <= self.as_of_date_dt]

            return {
                'quarterly_financials': quarterly_financials,
                'quarterly_balance_sheet': quarterly_balance_sheet,
                'periodo': periodo,
                'ventas_de': ('Operating Revenue' if isinstance(crudo, pd.DataFrame)
                              and 'Total Revenue' not in crudo.index
                              and 'Operating Revenue' in crudo.index else 'Total Revenue'),
            }
        except:
            return {
                'quarterly_financials': pd.DataFrame(),
                'quarterly_balance_sheet': pd.DataFrame(),
                'periodo': 'trimestral',
            }

    def _get_price_history(self, stock) -> pd.DataFrame:
        """Obtiene histórico de precios (1 año)

        Returns:
            DataFrame with price history up to as_of_date (if specified)
        """
        try:
            # 🔴 FIX LOOK-AHEAD BIAS: Use date range instead of period
            if self.as_of_date:
                # Historical mode: fetch data up to as_of_date
                end_date = self.as_of_date_dt
                start_date = end_date - timedelta(days=365)

                hist = stock.history(
                    start=start_date.strftime('%Y-%m-%d'),
                    end=end_date.strftime('%Y-%m-%d')
                )
            else:
                # Current mode: use standard period
                hist = stock.history(period='1y')

            if hist is not None and not hist.empty:
                return hist
        except:
            pass
        return pd.DataFrame()

    def _calculate_earnings_quality_score(
        self,
        quarterly_earnings: pd.DataFrame,
        info: Dict
    ) -> Dict:
        """
        Score de calidad de earnings (0-100)

        Factores:
        - EPS growth YoY
        - Consecutive positive quarters
        - Earnings acceleration
        - Profit margins
        """
        score = 50.0
        details = {}
        eps_growth_yoy = None
        eps_accelerating = None
        eps_accel_quarters = 0
        tope_sin_respaldo = None

        try:
            if not quarterly_earnings.empty and 'Earnings' in quarterly_earnings.columns:
                # sort_index descendente: el codigo indexa por POSICION dando
                # por hecho que yfinance devuelve de mas nuevo a mas viejo. Lo
                # hace hoy, pero si algun dia cambia el orden el calculo sale
                # invertido sin avisar. Ordenar aqui lo hace independiente.
                earnings = quarterly_earnings['Earnings'].dropna().sort_index(ascending=False)

                # El mismo periodo del año anterior, emparejado por FECHA: vale
                # igual con trimestres que con años (Europa reporta semestral y
                # yfinance solo da anuales para 36 de las 58 del universo
                # curado europeo). Por posición, un trimestre vacío en medio
                # desplazaba la comparación (ver mismo_periodo_hace).
                periodo = quarterly_earnings.attrs.get('periodo', 'trimestral')
                par = mismo_periodo_hace(earnings)
                if par is not None:
                    # 1. EPS Growth YoY
                    latest_eps, prev_eps = par

                    if prev_eps > 0:
                        eps_growth = ((latest_eps - prev_eps) / prev_eps) * 100
                        eps_growth_yoy = round(eps_growth, 1)
                        details['eps_growth_yoy'] = eps_growth_yoy

                        # El beneficio no puede crecer sosteniblemente más
                        # rápido que el negocio que lo produce. YUM, 17-sep-2026:
                        # ingresos +12,3%, resultado operativo +9,6%, beneficio
                        # neto +128% — y el neto por ENCIMA del operativo, que
                        # solo pasa con algo de fuera del negocio. Ese +128%
                        # le daba 100/100 en calidad de beneficios, un PEG de
                        # 0,15 y un PER que la hacía parecer más barata que
                        # McDonald's cuando por EV/EBITDA está más cara.
                        #
                        # Le pasaba a 15 del universo: OXY +808%, BRK-B +457%
                        # (revalorización de su cartera, no el negocio), CVX
                        # +384%, TECK +314%... todos con 95-100 de calidad.
                        #
                        # Se puntúa el crecimiento que el operativo respalda.
                        # El resto no se resta ni se castiga: simplemente no
                        # cuenta como calidad.
                        crecimiento_puntuable = eps_growth
                        if 'Operating' in quarterly_earnings.columns:
                            par_op = mismo_periodo_hace(quarterly_earnings['Operating'])
                            if par_op is not None and par_op[1] > 0:
                                op_growth = (par_op[0] - par_op[1]) / par_op[1] * 100
                                details['op_growth_yoy'] = round(op_growth, 1)
                                # Holgura de 25 puntos: el BPA puede crecer algo
                                # más que el operativo sin que sea contable —las
                                # recompras bajan el denominador, y hay
                                # apalancamiento operativo e impuestos. Lo que se
                                # corta es la brecha ENORME (YUM: 118 puntos),
                                # no la diferencia normal.
                                techo = max(op_growth, 0.0) + HOLGURA_BPA_SOBRE_OPERATIVO
                                if eps_growth > techo:
                                    crecimiento_puntuable = techo
                                    details['crecimiento_respaldado'] = False
                                    details['crecimiento_puntuado'] = round(techo, 1)
                                    # Restar puntos no basta: este score satura.
                                    # 22 de 130 tickers marcaban 100 EXACTO
                                    # (contra 1 y 0 en los demás componentes),
                                    # así que quitar diez del bonus no bajaba
                                    # del tope y el recorte no cambiaba nada —
                                    # medido, cero efecto en los doce casos.
                                    #
                                    # Así que es un TECHO, no una resta: unos
                                    # beneficios que no vienen del negocio no
                                    # pueden puntuar el máximo en «calidad de
                                    # beneficios», por bien que estén el resto
                                    # de componentes. Solo cuando el operativo
                                    # no justifica ya por sí solo el bonus
                                    # máximo: OXY y CVX crecen +359% y +252% de
                                    # operativo, ahí el negocio SÍ acompaña.
                                    if op_growth < 50:
                                        tope_sin_respaldo = CALIDAD_MAX_SIN_RESPALDO
                                else:
                                    details['crecimiento_respaldado'] = True

                        # IBD-style: buscar growth >25%
                        if crecimiento_puntuable >= 50:
                            score += 30
                        elif crecimiento_puntuable >= 25:
                            score += 20
                        elif crecimiento_puntuable >= 10:
                            score += 10
                        elif eps_growth < 0:
                            score -= 20

                    # 2. Consecutive positive earnings. Solo trimestres seguidos:
                    # con uno vacío en medio, «los cuatro últimos» eran cinco.
                    seguidos = tramo_seguido(earnings, periodo)
                    positive_quarters = sum(1 for e in seguidos.iloc[:4] if e > 0)
                    details['positive_quarters'] = positive_quarters

                    if positive_quarters == 4:
                        score += 15
                    elif positive_quarters >= 3:
                        score += 8

                    # 3. Multi-quarter EPS acceleration (CANSLIM "A")
                    # Calculate QoQ growth rates for last 3 pairs (need ≥4 quarters)
                    qoq_rates = []
                    for i in range(min(3, len(seguidos) - 1)):
                        curr = seguidos.iloc[i]
                        prev = seguidos.iloc[i + 1]
                        if prev != 0:
                            qoq_rates.append((curr - prev) / abs(prev) * 100)
                        else:
                            qoq_rates.append(None)

                    # Count consecutive accelerating pairs (most recent first)
                    accel_count = 0
                    for i in range(len(qoq_rates) - 1):
                        r0, r1 = qoq_rates[i], qoq_rates[i + 1]
                        if r0 is not None and r1 is not None and r0 > r1:
                            accel_count += 1
                        else:
                            break  # stop at first non-acceleration

                    eps_accel_quarters = accel_count
                    eps_accelerating = accel_count >= 1
                    details['earnings_accelerating'] = eps_accelerating
                    details['eps_accel_quarters'] = eps_accel_quarters

                    if accel_count >= 2:
                        score += 20    # 3 consecutive quarters
                    elif accel_count >= 1:
                        score += 10   # 2 consecutive quarters

            # 4. Profit margin
            profit_margin = info.get('profitMargins')
            if profit_margin:
                details['profit_margin_pct'] = round(profit_margin * 100, 1)
                if profit_margin >= 0.20:
                    score += 10
                elif profit_margin >= 0.10:
                    score += 5

            # El score sale de 50 + bonus que suman hasta +75, así que el
            # máximo teórico son 125 y el tope de 100 aplasta todo lo que pase
            # de ahí: el 18-sep-2026, 25 de 164 empataban en 100 EXACTO y
            # dejaban de distinguirse entre sí. Este componente pesa el 30% del
            # fundamental score, o sea que ese empate se propaga.
            #
            # NO se recalibran los pesos. Medido contra el retorno real con lo
            # que hay de histórico (33 días, 170 tickers), la correlación de
            # rangos es +0,019 a 10 sesiones y +0,031 a 21, y los cuartiles ni
            # se ordenan. Pero ese plazo no dice nada: el horizonte del sistema
            # es 90 días y a corto ya está medido que el edge no existe.
            # Cambiar un 30% del score con una medición al plazo equivocado es
            # cambiar por cambiar.
            #
            # Lo que sí se puede hacer ya es guardar el bruto SIN capar, que no
            # entra en ninguna decisión y permite responder la pregunta cuando
            # haya 90 días de historia: ¿discrimina mejor el que no satura?
            bruto = max(0.0, score)
            score = max(0, min(100, score))
            if tope_sin_respaldo is not None:
                score = min(score, tope_sin_respaldo)
            details['score_bruto_sin_capar'] = round(bruto, 1)
            details['satura'] = bruto > 100

        except Exception as e:
            print(f"      ⚠️ Earnings quality error: {e}")

        return {
            'score': round(score, 1),
            # Sin trimestres el score se queda en su neutro (50) más el bonus
            # del margen, y ese 50-60 se lee como «empresa del montón». El
            # propio código ya razonaba así para el caso sin precio: «un
            # número que hay que saber interpretar es un número que alguien
            # interpretará mal».
            'con_datos': eps_growth_yoy is not None or 'positive_quarters' in details,
            'details': details,
            'eps_growth_yoy':    eps_growth_yoy,
            'eps_accelerating':  eps_accelerating,
            'eps_accel_quarters': eps_accel_quarters,
        }

    def _calculate_growth_acceleration_score(
        self,
        quarterly_earnings: pd.DataFrame,
        financials: Dict
    ) -> Dict:
        """
        Score de aceleración de crecimiento (0-100)

        Factores:
        - Revenue growth YoY
        - Revenue acceleration
        - Quarter-over-quarter improvement
        """
        score = 50.0
        details = {}
        rev_growth_yoy = None
        rev_accelerating = None
        rev_accel_quarters = 0

        try:
            qf = financials.get('quarterly_financials')

            if qf is not None and not qf.empty:
                # Revenue growth
                if 'Total Revenue' in qf.index:
                    revenue = qf.loc['Total Revenue'].dropna().sort_index(ascending=False)

                    # 10-sep-2026, off-by-one que llevaba corrompiendo el
                    # crecimiento de TODO el universo: era iloc[3], que con
                    # los trimestres de nuevo a viejo compara contra hace TRES
                    # trimestres, no contra el mismo trimestre del ano
                    # anterior (4 posiciones atras).
                    #
                    # UBER: iloc[3] daba +5,4% (contra 2025-09) cuando el YoY
                    # real es +12,2% (contra 2025-06). BR: +39,7% en vez de
                    # +7,5% -- y ese 39,7% es justo lo que el gate de Claude
                    # rechazaba por "implausible para Broadridge". El gate
                    # tenia razon: el dato estaba mal, no la empresa.
                    #
                    # No es cosmetico: alimenta growth_acceleration_score (que
                    # suma +30 si el crecimiento pasa de 30%), y de ahi al
                    # fundamental_score y al value_score.
                    # 11-nov-2026: ni 4 ni `paso` posiciones, sino la FECHA de
                    # hace un año. yfinance deja a veces vacío un trimestre
                    # intermedio y la cuarta posición pasaba a ser la de hace
                    # cinco: Gartner a -10,8 % un día y a -1,3 % al siguiente.
                    # Sirve igual con estados anuales (Europa).
                    periodo = financials.get('periodo', 'trimestral')
                    par = mismo_periodo_hace(revenue)
                    if par is not None:
                        latest_rev, prev_rev = par

                        if prev_rev > 0:
                            rev_growth = ((latest_rev - prev_rev) / prev_rev) * 100
                            rev_growth_yoy = round(rev_growth, 1)
                            details['revenue_growth_yoy'] = rev_growth_yoy

                            # IBD-style: buscar growth >25%
                            if rev_growth >= 30:
                                score += 30
                            elif rev_growth >= 20:
                                score += 20
                            elif rev_growth >= 10:
                                score += 10
                            elif rev_growth < 0:
                                score -= 20

                        # Multi-quarter revenue acceleration (CANSLIM "A"),
                        # solo con trimestres seguidos.
                        seguidos = tramo_seguido(revenue, periodo)
                        qoq_rates = []
                        for i in range(min(3, len(seguidos) - 1)):
                            curr = seguidos.iloc[i]
                            prev = seguidos.iloc[i + 1]
                            if prev != 0:
                                qoq_rates.append((curr - prev) / abs(prev) * 100)
                            else:
                                qoq_rates.append(None)

                        accel_count = 0
                        for i in range(len(qoq_rates) - 1):
                            r0, r1 = qoq_rates[i], qoq_rates[i + 1]
                            if r0 is not None and r1 is not None and r0 > r1:
                                accel_count += 1
                            else:
                                break

                        rev_accel_quarters = accel_count
                        rev_accelerating = accel_count >= 1
                        details['revenue_accelerating'] = rev_accelerating
                        details['rev_accel_quarters'] = rev_accel_quarters

                        if accel_count >= 2:
                            score += 20
                        elif accel_count >= 1:
                            score += 10

            score = max(0, min(100, score))

        except Exception as e:
            print(f"      ⚠️ Growth acceleration error: {e}")

        return {
            'score': round(score, 1),
            'con_datos': rev_growth_yoy is not None or bool(details),
            'details': details,
            'rev_growth_yoy':    rev_growth_yoy,
            'rev_accelerating':  rev_accelerating,
            'rev_accel_quarters': rev_accel_quarters,
        }

    def _calculate_relative_strength_score(
        self,
        price_history: pd.DataFrame,
        ticker: str
    ) -> Dict:
        """
        Relative Strength vs SPY (0-100)
        Similar a IBD RS Rating + RS Line (Minervini)
        """
        score = 50.0
        details = {}
        rs_line_score = None
        rs_line_percentile = None
        rs_line_at_new_high = None
        rs_line_trend = None

        try:
            if price_history.empty:
                return {
                    'score': 50.0, 'details': {},
                    'rs_line_score': None, 'rs_line_percentile': None,
                    'rs_line_at_new_high': None, 'rs_line_trend': None,
                }

            # Obtener SPY para comparación
            spy = yf.Ticker('SPY')
            spy_history = spy.history(period='1y')

            if not spy_history.empty:
                # Performance en diferentes periodos
                periods = {
                    '3m': 63,   # ~3 meses
                    '6m': 126,  # ~6 meses
                    '1y': 252   # ~1 año
                }

                for period_name, days in periods.items():
                    if len(price_history) > days and len(spy_history) > days:
                        # Stock performance
                        stock_return = (
                            (price_history['Close'].iloc[-1] - price_history['Close'].iloc[-days]) /
                            price_history['Close'].iloc[-days] * 100
                        )

                        # SPY performance
                        spy_return = (
                            (spy_history['Close'].iloc[-1] - spy_history['Close'].iloc[-days]) /
                            spy_history['Close'].iloc[-days] * 100
                        )

                        # Relative strength
                        rs = stock_return - spy_return
                        details[f'rs_{period_name}'] = round(rs, 1)

                        # Scoring
                        if period_name == '3m':
                            weight = 15
                        elif period_name == '6m':
                            weight = 20
                        else:  # 1y
                            weight = 15

                        if rs > 20:
                            score += weight
                        elif rs > 10:
                            score += weight * 0.7
                        elif rs > 0:
                            score += weight * 0.3
                        elif rs < -20:
                            score -= weight

                score = max(0, min(100, score))

                # ── RS Line (Minervini): stock_price / SPY_price ratio ────────
                try:
                    # Align on common dates
                    stock_close = price_history['Close'].rename('stock')
                    spy_close   = spy_history['Close'].rename('spy')
                    aligned     = pd.concat([stock_close, spy_close], axis=1).dropna()

                    if len(aligned) >= 10:
                        rs_line = aligned['stock'] / aligned['spy']

                        rs_current    = float(rs_line.iloc[-1])
                        rs_52w_high   = float(rs_line.max())
                        rs_52w_low    = float(rs_line.min())
                        rs_range      = rs_52w_high - rs_52w_low

                        rs_line_percentile = round(
                            (rs_current - rs_52w_low) / rs_range * 100
                            if rs_range > 0 else 50.0, 1
                        )
                        rs_line_at_new_high = bool(rs_current >= rs_52w_high * 0.98)

                        # 50-day slope (use fewer days if series is short)
                        lookback = min(50, len(rs_line) - 1)
                        if lookback >= 5:
                            base = abs(rs_line.iloc[-lookback])
                            slope_pct = (rs_line.iloc[-1] - rs_line.iloc[-lookback]) / base * 100 if base > 0 else 0.0
                            rs_line_trend = "up" if slope_pct > 2 else ("down" if slope_pct < -2 else "flat")
                        else:
                            rs_line_trend = "flat"

                        # RS Line score 0-100 based on percentile
                        if   rs_line_percentile >= 90: rs_line_score = 95
                        elif rs_line_percentile >= 75: rs_line_score = 80
                        elif rs_line_percentile >= 50: rs_line_score = 60
                        elif rs_line_percentile >= 25: rs_line_score = 35
                        else:                           rs_line_score = 15
                        if rs_line_at_new_high:
                            rs_line_score = min(100, rs_line_score + 10)

                        # Blend 60% existing RS + 40% RS Line score
                        score = round(score * 0.60 + rs_line_score * 0.40, 1)
                        score = max(0, min(100, score))

                        details['rs_line_percentile'] = rs_line_percentile
                        details['rs_line_at_new_high'] = rs_line_at_new_high
                        details['rs_line_trend']       = rs_line_trend
                        details['rs_line_score']       = rs_line_score

                except Exception as e_rs:
                    print(f"      ⚠️ RS Line calculation error: {e_rs}")

        except Exception as e:
            print(f"      ⚠️ Relative strength error: {e}")

        return {
            'score': round(score, 1),
            'details': details,
            'rs_line_score':       rs_line_score,
            'rs_line_percentile':  rs_line_percentile,
            'rs_line_at_new_high': rs_line_at_new_high,
            'rs_line_trend':       rs_line_trend,
        }

    def _calculate_financial_health_score(
        self,
        financials: Dict,
        info: Dict,
        margen_12m: Optional[float] = None,
    ) -> Dict:
        """
        Score de salud financiera (0-100)

        Factores:
        - ROE (Return on Equity)
        - Debt-to-Equity
        - Current Ratio
        - Operating Margins
        """
        score = 50.0
        details = {}

        try:
            # 1. ROE
            roe = info.get('returnOnEquity')
            if roe:
                details['roe_pct'] = round(roe * 100, 1)
                # IBD busca ROE >17%
                if roe >= 0.25:
                    score += 15
                elif roe >= 0.17:
                    score += 10
                elif roe >= 0.10:
                    score += 5
                elif roe < 0:
                    score -= 10

            # 2. Debt-to-Equity
            debt_to_equity = info.get('debtToEquity')
            if debt_to_equity is not None:
                details['debt_to_equity'] = round(debt_to_equity / 100, 2)
                # Menor deuda es mejor
                if debt_to_equity < 30:
                    score += 15
                elif debt_to_equity < 50:
                    score += 10
                elif debt_to_equity < 100:
                    score += 5
                elif debt_to_equity > 200:
                    score -= 15

            # 3. Current Ratio
            current_ratio = info.get('currentRatio')
            if current_ratio:
                details['current_ratio'] = round(current_ratio, 2)
                if 1.5 <= current_ratio <= 3.0:
                    score += 10
                elif current_ratio >= 1.0:
                    score += 5
                elif current_ratio < 1.0:
                    score -= 10

            # 4. Operating Margins
            # De 12 meses. El `operatingMargins` de Yahoo es el del último trimestre
            # y en una empresa estacional engaña: BR salía
            # con el margen «hundido» de 24,6 % a 10,4 % y Cerebro la vetaba, solo por
            # ser su primer trimestre fiscal; INTU daba 17,6 % con un año por encima
            # del 25 %, y eso decidía si es excepcional a la hora de vender.
            operating_margins = margen_12m if margen_12m is not None else info.get('operatingMargins')
            if operating_margins:
                details['operating_margin_pct'] = round(operating_margins * 100, 1)
                details['operating_margin_base'] = '12m' if margen_12m is not None else 'yahoo'
                if operating_margins >= 0.20:
                    score += 10
                elif operating_margins >= 0.10:
                    score += 5

            score = max(0, min(100, score))

        except Exception as e:
            print(f"      ⚠️ Financial health error: {e}")

        return {'score': round(score, 1), 'details': details}

    def _calculate_catalyst_timing_score(
        self,
        stock,
        info: Dict
    ) -> Dict:
        """
        Score de timing de catalizadores (0-100)

        Factores:
        - Días hasta earnings (sweet spot: 30-60 días)
        - Analyst recommendations
        - Target price upside
        """
        score = 50.0
        details = {}

        try:
            # 1. Earnings date
            try:
                calendar = stock.calendar
                if calendar is not None and not calendar.empty:
                    # calendar puede ser Series o DataFrame
                    if isinstance(calendar, pd.Series):
                        earnings_date = calendar.get('Earnings Date')
                    else:
                        earnings_date = calendar.get('Earnings Date', [None])[0] if 'Earnings Date' in calendar else None

                    if earnings_date is not None and pd.notna(earnings_date):
                        days_to_earnings = (pd.Timestamp(earnings_date) - pd.Timestamp.now()).days
                        details['days_to_earnings'] = days_to_earnings

                        # Sweet spot: 30-60 días antes
                        if 30 <= days_to_earnings <= 60:
                            score += 30
                        elif 15 <= days_to_earnings <= 90:
                            score += 15
            except:
                details['days_to_earnings'] = 'N/A'

            # 2. Recommendation
            recommendation = info.get('recommendationKey')
            if recommendation:
                details['recommendation'] = recommendation
                if recommendation in ['strong_buy', 'buy']:
                    score += 10
                elif recommendation == 'hold':
                    score += 0
                elif recommendation in ['sell', 'strong_sell']:
                    score -= 10

            # 3. Target price upside
            target_price = info.get('targetMeanPrice')
            current_price = info.get('currentPrice', info.get('regularMarketPrice'))
            if target_price and current_price and current_price > 0:
                upside = ((target_price - current_price) / current_price) * 100
                details['analyst_upside_pct'] = round(upside, 1)

                if upside >= UPSIDE_ALTO:
                    score += 10
                elif upside >= 15:
                    score += 5
                elif upside < -10:
                    score -= 10

            score = max(0, min(100, score))

        except Exception as e:
            print(f"      ⚠️ Catalyst timing error: {e}")

        return {'score': round(score, 1), 'details': details}

    def _get_tier(self, score: float) -> str:
        """Tier basado en score"""
        if score >= 80:
            return "🏆 ELITE"
        elif score >= 70:
            return "⭐⭐⭐ EXCELLENT"
        elif score >= 60:
            return "⭐⭐ GOOD"
        elif score >= 50:
            return "⭐ AVERAGE"
        else:
            return "⚠️ WEAK"

    def _get_quality(self, score: float) -> str:
        """Quality label para dashboards"""
        if score >= 80:
            return "🟢 Elite"
        elif score >= 70:
            return "🟢 Excellent"
        elif score >= 60:
            return "🟡 Good"
        elif score >= 50:
            return "🟡 Average"
        else:
            return "🔴 Weak"

    def _get_empty_result(self, ticker: str) -> Dict:
        """Resultado vacío en caso de error"""
        return {
            'ticker': ticker,
            'company_name': ticker,
            'fundamental_score': 0.0,
            'sin_score_motivo': 'error al puntuar el valor',
            'tier': '❌ ERROR',
            'quality': '🔴 Error',
            'earnings_quality_score': 0.0,
            'growth_acceleration_score': 0.0,
            'relative_strength_score': 0.0,
            'financial_health_score': 0.0,
            'catalyst_timing_score': 0.0,
            'rs_line_score': None,
            'rs_line_percentile': None,
            'rs_line_at_new_high': None,
            'rs_line_trend': None,
            'eps_growth_yoy': None,
            'eps_accelerating': None,
            'eps_accel_quarters': 0,
            'rev_growth_yoy': None,
            'rev_accelerating': None,
            'rev_accel_quarters': 0,
            'earnings_details': {},
            'growth_details': {},
            'rs_details': {},
            'health_details': {},
            'catalyst_details': {},
            'current_price': 0,
            'market_cap': 0,
            'sector': 'N/A',
            'industry': 'N/A',
            'short_percent_float': None,
            'short_ratio': None,
            'short_squeeze_potential': None,
            'fifty_two_week_high': None,
            'proximity_to_52w_high': None,
            'trend_template_score': None,
            'trend_template_pass': None,
            'dist_ma50_pct': None,
            'target_price_analyst':        None,
            'target_price_analyst_high':   None,
            'target_price_analyst_low':    None,
            'analyst_count':               None,
            'analyst_recommendation':      None,
            'analyst_upside_pct':          None,
            'target_price_dcf':            None,
            'target_price_dcf_upside_pct': None,
            'target_price_pe':             None,
            'target_price_pe_upside_pct':  None,
            # Declarados aquí a propósito: si solo se asignan dentro del try,
            # la columna existe o no según qué tickers hayan pasado por esa
            # rama, y una columna que a veces está es peor que una vacía.
            'pe_ancla':                    None,
            'pe_ancla_n':                  None,
            'pe_ancla_dispersion':         None,
            'pe_ancla_fragil':             None,
            'pe_ancla_excluidos':          None,
            'pe_sin_ancla_motivo':         None,
            'dcf_no_aplicable':            None,
            # Value Quality Metrics
            'fcf_yield_pct': None,
            'fcf_per_share': None,
            'fcf_hasta': None,
            'fcf_minoritarios_pct': None,
            'dividend_yield_pct': None,
            'payout_ratio_pct': None,
            'dividend_rate': None,
            'five_yr_avg_dividend_yield_pct': None,
            'buyback_active': None,
            'shares_change_pct': None,
            'ai_descartados': None,
            'per_share_no_fiable': None,
            'acciones_efectivas': None,
            'piotroski_evaluables': None,
            'piotroski_motivo': None,
            'interest_coverage': None,
            'interest_coverage_base': None,
            'interest_coverage_ebit': None,
            'analyst_revision_momentum': None,
            'days_to_earnings': None,
            'earnings_date': None,
            'earnings_warning': False,
            # False significa «comprobado y no hay resultados cerca». Cuando
            # la consulta falla —7 de 164 el 18-sep-2026, todos ADR y no
            # estadounidenses— queda también en False y se publica como si se
            # hubiera comprobado. El estado real va aquí, en un campo aparte:
            # poner None en `earnings_warning` no valdría, porque en pandas un
            # NaN es truthy y `if row['earnings_warning']` avisaría en todos.
            'earnings_fecha_conocida': False,
            'earnings_catalyst': False,
            # Piotroski F-Score
            'piotroski_score': None,
            'piotroski_label': None,
            # Magic Formula (Greenblatt) + PEG (Lynch)
            'ebit_ev_yield': None,
            'roic_greenblatt': None,
            'peg_ratio': None,
            'analyzed_at': datetime.now().isoformat()
        }

    def _calculate_trend_template(
        self,
        price_history: pd.DataFrame,
        info: Dict,
        rs_percentile: Optional[float]
    ) -> Dict:
        """
        Minervini Trend Template — 8 criterios Stage 2 uptrend.

        1. Price > 150MA and 200MA
        2. 150MA > 200MA
        3. 200MA trending up ≥ 1 month (20 bars)
        4. 50MA > 150MA and 200MA
        5. Price > 50MA
        6. Price ≥ 30% above 52-week low
        7. Price within 25% of 52-week high (proximity >= -25%)
        8. RS Rating ≥ 70

        Returns flat keys: trend_template_score (0-8), trend_template_pass (bool).
        """
        empty = {'trend_template_score': None, 'trend_template_pass': None,
                 'dist_ma50_pct': None}

        if price_history.empty or len(price_history) < 200:
            return empty

        try:
            close = price_history['Close']

            ma50  = float(close.rolling(50).mean().iloc[-1])
            ma150 = float(close.rolling(150).mean().iloc[-1])
            ma200 = float(close.rolling(200).mean().iloc[-1])

            # 200MA slope: current vs 20 bars ago
            if len(close) >= 221:
                ma200_20d = float(close.rolling(200).mean().iloc[-21])
                ma200_trending_up = ma200 > ma200_20d
            else:
                ma200_trending_up = False

            price = float(close.iloc[-1])

            low52  = info.get('fiftyTwoWeekLow')
            high52 = info.get('fiftyTwoWeekHigh')

            criteria = [
                price > ma150 and price > ma200,               # 1
                ma150 > ma200,                                  # 2
                ma200_trending_up,                              # 3
                ma50 > ma150 and ma50 > ma200,                 # 4
                price > ma50,                                   # 5
                (low52  is not None and float(low52)  > 0      # 6
                 and price >= float(low52) * 1.30),
                (high52 is not None and float(high52) > 0      # 7
                 and price >= float(high52) * 0.75),
                rs_percentile is not None and rs_percentile >= 70,  # 8
            ]

            score = int(sum(criteria))
            return {
                'trend_template_score': score,
                'trend_template_pass':  score >= 7,
                # Cuánto se ha separado el precio de su media de 50 sesiones.
                # ESTO es la sobreextensión, y no existía: el control de
                # «climax top» de ai_quality_filter la buscaba en
                # `proximity_to_52w_high`, comparándolo contra 1,25 como si
                # fuera un múltiplo. Ese campo es `precio/máximo52s - 1` en
                # porcentaje, o sea que va de -59,6 a -0,8 y NUNCA puede pasar
                # de 0 —el máximo de 52 semanas incluye el día de hoy—, así
                # que ninguna de sus tres ramas se disparó jamás.
                'dist_ma50_pct': round((price / ma50 - 1) * 100, 1) if ma50 else None,
            }
        except Exception:
            return empty

    def _extract_short_interest(self, info: Dict) -> Dict:
        """Extrae datos de short interest de yfinance info."""
        try:
            raw = info.get('shortPercentOfFloat')
            short_pct = round(float(raw) * 100, 1) if raw is not None else None
            raw_ratio = info.get('shortRatio')
            short_ratio = round(float(raw_ratio), 1) if raw_ratio is not None else None
            short_squeeze = short_pct is not None and short_pct >= 8.0
        except (TypeError, ValueError):
            short_pct = short_ratio = None
            short_squeeze = None
        return {
            'short_percent_float':     short_pct,
            'short_ratio':             short_ratio,
            'short_squeeze_potential': short_squeeze,
        }

    def _extract_52w_proximity(self, info: Dict) -> Dict:
        """Calcula proximidad al máximo de 52 semanas (Minervini: comprar cerca de máximos)."""
        try:
            high52 = info.get('fiftyTwoWeekHigh')
            price  = info.get('currentPrice') or info.get('regularMarketPrice')
            proximity = None
            if high52 and price and float(high52) > 0:
                proximity = round((float(price) / float(high52) - 1) * 100, 1)
                # e.g. -5.0 = 5% below 52w high; -40.0 = 40% below
        except (TypeError, ValueError):
            high52 = proximity = None
        return {
            'fifty_two_week_high':  float(high52) if high52 else None,
            'proximity_to_52w_high': proximity,
        }

    def _calculate_piotroski_fscore(self, stock, info: Dict) -> Dict:
        """
        Piotroski F-Score (0-9): Proven academic quality filter.
        Backtested outperformance: +13.4% annually vs market (20-year study).

        9 binary criteria across 3 groups:
          Profitability  (4 pts): ROA>0, CFO>0, ΔROA+, Accruals OK
          Leverage       (3 pts): ΔDebt↓, ΔLiquidity↑, No dilution
          Efficiency     (2 pts): ΔGross Margin+, ΔAsset Turnover+

        Score 8-9 = STRONG (buy signal for value stocks)
        Score 0-2 = WEAK   (value trap — avoid)
        """
        result = {
            'piotroski_score': None,
            'piotroski_label': None,
        }
        try:
            fin = stock.financials        # Annual: rows=metrics, cols=years desc
            bs  = stock.balance_sheet
            cf  = stock.cashflow

            if fin is None or fin.empty or bs is None or bs.empty or cf is None or cf.empty:
                return result
            if fin.shape[1] < 2 or bs.shape[1] < 2:
                return result

            def _val(df, keys, col=0):
                for k in keys:
                    if k in df.index:
                        v = df.loc[k].iloc[col]
                        return float(v) if v is not None and not pd.isna(v) else None
                return None

            # ── Raw values (Y1=current, Y2=prior) ─────────────────────
            ni_y1  = _val(fin, ['Net Income', 'NetIncome'])
            ni_y2  = _val(fin, ['Net Income', 'NetIncome'], 1)
            ta_y1  = _val(bs,  ['Total Assets', 'TotalAssets'])
            ta_y2  = _val(bs,  ['Total Assets', 'TotalAssets'], 1)
            cfo_y1 = _val(cf,  ['Operating Cash Flow', 'Total Cash From Operating Activities',
                                 'Cash From Operations', 'Net Cash Provided By Operating Activities'])
            lt_y1  = _val(bs,  ['Long Term Debt', 'LongTermDebt', 'Long-Term Debt'], 0) or 0.0
            lt_y2  = _val(bs,  ['Long Term Debt', 'LongTermDebt', 'Long-Term Debt'], 1) or 0.0
            ca_y1  = _val(bs,  ['Current Assets', 'Total Current Assets'])
            ca_y2  = _val(bs,  ['Current Assets', 'Total Current Assets'], 1)
            cl_y1  = _val(bs,  ['Current Liabilities', 'Total Current Liabilities'])
            cl_y2  = _val(bs,  ['Current Liabilities', 'Total Current Liabilities'], 1)
            sh_y1  = _val(bs,  ['Ordinary Shares Number', 'Common Stock', 'Share Issued'])
            sh_y2  = _val(bs,  ['Ordinary Shares Number', 'Common Stock', 'Share Issued'], 1)
            rev_y1 = _val(fin, ['Total Revenue', 'Operating Revenue', 'Revenue', 'TotalRevenue'])
            rev_y2 = _val(fin, ['Total Revenue', 'Operating Revenue', 'Revenue', 'TotalRevenue'], 1)
            gp_y1  = _val(fin, ['Gross Profit', 'GrossProfit'])
            gp_y2  = _val(fin, ['Gross Profit', 'GrossProfit'], 1)

            if not ta_y1 or not ta_y2:
                return result

            roa_y1 = ni_y1 / ta_y1 if ni_y1 is not None else None
            roa_y2 = ni_y2 / ta_y2 if ni_y2 is not None else None

            # Cada criterio suma solo `if dato is not None`, así que un dato
            # que falta RESTA: un 5/9 por falta de datos se lee igual que un
            # 5/9 real. Y el 5/9 va al prompt del gate de Claude con la
            # coletilla «low = weak fundamentals», o sea que decide.
            #
            # A un banco, F6 (ratio corriente) y F8 (margen bruto) no se le
            # pueden calcular nunca: no reporta activo corriente ni margen
            # bruto. Su techo real es 7, no 9, y nadie lo decía.
            #
            # Así que se cuenta también cuántos criterios eran EVALUABLES. El
            # score se deja tal cual para no romper la calibración; lo que se
            # añade es el denominador de verdad.
            score = 0
            evaluables = 0

            def _criterio(se_puede: bool, se_cumple: bool) -> None:
                nonlocal score, evaluables
                if not se_puede:
                    return
                evaluables += 1
                if se_cumple:
                    score += 1

            # ── GROUP 1: Profitability ──────────────────────────────────
            _criterio(roa_y1 is not None, bool(roa_y1 is not None and roa_y1 > 0))
            _criterio(cfo_y1 is not None, bool(cfo_y1 is not None and cfo_y1 > 0))
            _criterio(roa_y1 is not None and roa_y2 is not None,
                      bool(roa_y1 is not None and roa_y2 is not None and roa_y1 > roa_y2))
            # F4: Accruals — cash earnings > accounting earnings
            _criterio(cfo_y1 is not None and roa_y1 is not None,
                      bool(cfo_y1 is not None and roa_y1 is not None
                           and (cfo_y1 / ta_y1) > roa_y1))

            # ── GROUP 2: Leverage / Liquidity ──────────────────────────
            # F5: Long-term debt ratio decreasing
            lr_y1 = lt_y1 / ta_y1
            lr_y2 = lt_y2 / ta_y2
            _criterio(True, lr_y1 < lr_y2)
            # F6: Current ratio improving — un banco no tiene activo corriente
            cr_y1 = (ca_y1 / cl_y1) if ca_y1 and cl_y1 and cl_y1 > 0 else None
            cr_y2 = (ca_y2 / cl_y2) if ca_y2 and cl_y2 and cl_y2 > 0 else None
            _criterio(cr_y1 is not None and cr_y2 is not None,
                      bool(cr_y1 is not None and cr_y2 is not None and cr_y1 > cr_y2))
            # F7: No new share issuance (tolerance 1%). Era el ÚNICO que daba
            # el beneficio de la duda cuando faltaba el dato; ahora, como los
            # demás, si no se sabe no cuenta ni a favor ni en contra.
            _criterio(sh_y1 is not None and sh_y2 is not None,
                      bool(sh_y1 is not None and sh_y2 is not None
                           and sh_y1 <= sh_y2 * 1.01))

            # ── GROUP 3: Operating Efficiency ──────────────────────────
            # F8: Gross margin improving — tampoco lo reporta un banco
            gm_y1 = gp_y1 / rev_y1 if gp_y1 and rev_y1 and rev_y1 > 0 else None
            gm_y2 = gp_y2 / rev_y2 if gp_y2 and rev_y2 and rev_y2 > 0 else None
            _criterio(gm_y1 is not None and gm_y2 is not None,
                      bool(gm_y1 is not None and gm_y2 is not None and gm_y1 > gm_y2))
            # F9: Asset turnover improving
            at_y1 = rev_y1 / ta_y1 if rev_y1 else None
            at_y2 = rev_y2 / ta_y2 if rev_y2 else None
            _criterio(at_y1 is not None and at_y2 is not None,
                      bool(at_y1 is not None and at_y2 is not None and at_y1 > at_y2))

            result['piotroski_score'] = score
            result['piotroski_evaluables'] = evaluables
            # Sin al menos siete criterios el score no se puede etiquetar: un
            # 5 sobre 6 evaluables no es lo mismo que un 5 sobre 9, y poner
            # «NEUTRAL» a los dos es afirmar algo que no se sabe.
            if evaluables >= 7:
                result['piotroski_label'] = (
                    'STRONG' if score >= 8 else ('WEAK' if score <= 2 else 'NEUTRAL'))
            else:
                result['piotroski_label'] = None
                result['piotroski_motivo'] = (
                    f'solo {evaluables} de los 9 criterios son calculables con '
                    f'los estados de esta empresa')

        except Exception:
            pass
        return result

    def _calculate_magic_formula_metrics(self, stock, info: Dict) -> Dict:
        """
        Greenblatt Magic Formula raw metrics + PEG ratio (Lynch):
          - ebit_ev_yield   = EBIT / Enterprise Value × 100 (earnings yield %)
          - roic_greenblatt = EBIT / (Net PP&E + Working Capital) × 100
          - peg_ratio       = Forward P/E / EPS Growth %

        Universe ranking into magic_formula_rank is done in super_score_integrator.py.
        """
        result = {
            'ebit_ev_yield':   None,
            'roic_greenblatt': None,
            'peg_ratio':       None,
        }
        try:
            fin = stock.financials
            bs  = stock.balance_sheet

            def _val(df, keys, col=0):
                for k in keys:
                    if k in df.index:
                        v = df.loc[k].iloc[col]
                        return float(v) if v is not None and not pd.isna(v) else None
                return None

            # ── Resultado operativo anual (numerador de Greenblatt) ────
            # El operativo antes que el «EBIT», por lo mismo que en la
            # cobertura de intereses: el EBIT de yfinance arrastra las
            # partidas extraordinarias. Kraft Heinz salía con un rendimiento
            # de -9,83% —el ÚLTIMO de 149— por un deterioro de marcas de
            # 9,31 B que no es caja; con el operativo da +10,13%, el sexto
            # mejor del universo.
            #
            # Y hay una razón que va más allá del caso raro: el valor de
            # empresa ya resta la caja, así que el numerador tiene que ser lo
            # que produce el NEGOCIO, no los intereses que cobra esa caja. Por
            # eso los que bajan al cambiar (JNJ 4,94→3,77, CVX 4,67→3,71,
            # CME 5,55→4,27, TW 5,79→4,16) también quedan mejor medidos.
            #
            # Efecto en el conjunto: 32 de 149 difieren más de un 10%, el
            # salto mediano en el ranking son 4 puestos y solo dos tickers
            # entran o salen del top-20. Mueve los casos rotos y poco más.
            ebit = None
            if fin is not None and not fin.empty:
                ebit = _val(fin, ['Operating Income', 'Total Operating Income As Reported'])
                if ebit is None:
                    ebit = _val(fin, ['EBIT', 'Normalized EBITDA'])  # last resort

            ev = info.get('enterpriseValue')

            # ── Earnings Yield (EBIT / EV) ─────────────────────────────
            if ebit and ev and float(ev) > 0:
                result['ebit_ev_yield'] = round((ebit / float(ev)) * 100, 2)

            # ── ROIC = EBIT / (Net PP&E + max(Working Capital, 0)) ─────
            if ebit and bs is not None and not bs.empty:
                net_ppe = _val(bs, ['Net PPE', 'Net Plant Property Equipment And Equipment',
                                    'Property Plant Equipment Net', 'Net Property Plant And Equipment'])
                ca = _val(bs, ['Current Assets', 'Total Current Assets'])
                cl = _val(bs, ['Current Liabilities', 'Total Current Liabilities'])
                if net_ppe is not None and ca is not None and cl is not None:
                    wc = ca - cl
                    invested_capital = (net_ppe or 0) + max(wc, 0)
                    if invested_capital > 0:
                        result['roic_greenblatt'] = round((ebit / invested_capital) * 100, 1)

            # ── PEG Ratio (Lynch: P/E ÷ Growth %) ─────────────────────
            pe = info.get('forwardPE') or info.get('trailingPE')
            growth_pct = None
            # Tres años manda sobre el trimestre, igual que en el DCF.
            eg = info.get('earningsGrowth3y')
            if eg is None or pd.isna(eg):
                eg = info.get('earningsGrowth')
            if eg and not pd.isna(eg):
                growth_pct = min(float(eg), TECHO_CRECIMIENTO_PEG) * 100
            else:
                eps_c = info.get('epsCurrentYear')
                eps_f = info.get('forwardEps')
                if eps_c and eps_f and abs(float(eps_c)) > 0:
                    growth_pct = min(((float(eps_f) - float(eps_c)) / abs(float(eps_c))),
                                     TECHO_CRECIMIENTO_PEG) * 100

            if pe and growth_pct and float(growth_pct) > 0 and float(pe) > 0:
                result['peg_ratio'] = round(float(pe) / float(growth_pct), 2)

        except Exception:
            pass
        return result

    def _calculate_value_quality_metrics(self, stock, info: Dict, fx_meta: Dict | None = None) -> Dict:
        """
        Métricas de calidad VALUE (Lynch/Buffett style):
        - FCF Yield (Free Cash Flow / Market Cap)
        - Dividend Quality (yield, payout ratio, growth)
        - Buyback Detection (shares outstanding change)
        - Interest Coverage (can the company pay its debt?)
        - Analyst Revision Momentum (are estimates rising?)
        - Earnings Calendar (days to next earnings)
        """
        # Mes de cierre fiscal: bandas_per lo necesita para saber desde cuándo se
        # conocía el BPA de cada año. Con una semana de holgura porque hay años de 52
        # semanas: HD cierra el 1 de febrero y TIKR lo etiqueta como un cierre de enero.
        _cierre_fiscal = info.get('lastFiscalYearEnd')
        result = {
            'mes_cierre_fiscal': ((datetime.fromtimestamp(_cierre_fiscal, tz=timezone.utc) - timedelta(days=7)).month
                                  if isinstance(_cierre_fiscal, (int, float)) and _cierre_fiscal > 0 else None),
            # El último desdoblamiento: TIKR se carga los domingos y, si la acción se
            # desdobla entre medias, sus datos por acción van con la base de antes
            # (KYCCF 5:1 el 19-nov-2026: TIKR a 466 y Yahoo a 105).
            **ultimo_split(info),
            # FCF
            'fcf_yield_pct': None,
            'fcf_per_share': None,
            'fcf_hasta': None,
            'fcf_minoritarios_pct': None,
            # Dividends
            'dividend_yield_pct': None,
            'payout_ratio_pct': None,
            'dividend_rate': None,
            'five_yr_avg_dividend_yield_pct': None,
            # Buybacks
            'buyback_active': None,
            'shares_change_pct': None,
            # Debt quality
            'ai_descartados': None,
            'piotroski_evaluables': None,
            'piotroski_motivo': None,
            'interest_coverage': None,
            'interest_coverage_base': None,
            'interest_coverage_ebit': None,
            # Analyst revisions
            'analyst_revision_momentum': None,  # positive = upgrades
            # Earnings calendar
            'days_to_earnings': None,
            'earnings_date': None,
            'earnings_warning': False,    # <7 days = danger
            'earnings_fecha_conocida': False,
            'earnings_catalyst': False,   # 7-21 days = catalyst
        }

        try:
            current_price = info.get('currentPrice') or info.get('regularMarketPrice')
            if not current_price or float(current_price) <= 0:
                return result
            current_price = float(current_price)
            market_cap = info.get('marketCap')

            # ── FCF YIELD ──────────────────────────────────────────────
            fcf = fcf_fiable(info)
            shares = info.get('sharesOutstanding')
            result['fcf_hasta'] = info.get('fcfHasta')
            if fcf and market_cap and market_cap > 0:
                result['fcf_yield_pct'] = round((float(fcf) / float(market_cap)) * 100, 2)
            # `fcf_per_share` sale del YIELD y del PRECIO, no de dividir el FCF
            # entre las acciones. Así la identidad «yield = FCF por acción /
            # precio» es cierta POR CONSTRUCCIÓN, y de paso se esquivan los dos
            # fallos que tenía la división directa:
            #
            #  1) Clases de acción. `sharesOutstanding` es UNA clase y
            #     `marketCap` son todas. Medido el 16-sep-2026:
            #         BRK-B  acciones/implícitas = 0,658  → FCF por acción +52%
            #         V                            0,913
            #         FCNCA                        0,911
            #         MCO                          1,000  (una sola clase)
            #     Berkshire salía con 51,12 de FCF por acción cuando son 33,62.
            #
            #  2) Unidad. `fcf` viene en la divisa MAYOR del precio y Londres
            #     cotiza en PENIQUES, así que el par mezclaba unidades: SGE.L,
            #     AUTO.L, RMV.L y DPLM.L daban un factor de 100 clavado entre el
            #     yield publicado y el que salía de dividir.
            #
            # El yield divide dos agregados de la misma divisa (FCF y
            # capitalización), así que es unit-safe; multiplicarlo por el precio
            # devuelve el valor por acción en la unidad del precio, sea cual sea.
            if result['fcf_yield_pct'] is not None:
                result['fcf_per_share'] = round(
                    result['fcf_yield_pct'] * current_price / 100.0, 2)
            peso_minoritarios = float(info.get('minoritariosSobreFcf') or 0)
            if peso_minoritarios > 0:
                result['fcf_minoritarios_pct'] = round(peso_minoritarios * 100, 1)

            # ── DIVIDEND QUALITY ───────────────────────────────────────
            # El yield va contra el precio de AHORA. El dividendYield de Yahoo
            # se queda días atrás tras un movimiento fuerte: HRI subió un 30%
            # con resultados el 27-oct-2026 y seguía en 2,20% cuando era 1,69%.
            # Si los dos difieren más del doble ya no es retraso sino unidades
            # (peniques contra libras), y se publica el de Yahoo para que la
            # identidad de coherence_check salte en vez de quedar tapada.
            div_yield = info.get('dividendYield')
            div_rate = info.get('dividendRate')
            if div_rate:
                result['dividend_rate'] = round(float(div_rate), 2)
            al_precio = float(div_rate) / current_price * 100 if div_rate and div_rate > 0 else None
            if al_precio and not (div_yield and div_yield > 0 and not 0.5 <= al_precio / div_yield <= 2):
                result['dividend_yield_pct'] = round(al_precio, 2)
            elif div_yield and div_yield > 0:
                # yfinance dividendYield is already % (0.38 = 0.38%), not decimal
                result['dividend_yield_pct'] = round(float(div_yield), 2)
            payout = info.get('payoutRatio')
            if payout and payout > 0:
                result['payout_ratio_pct'] = round(float(payout) * 100, 1)
            five_yr = info.get('fiveYearAvgDividendYield')
            if five_yr and five_yr > 0:
                result['five_yr_avg_dividend_yield_pct'] = round(float(five_yr), 2)

            # ── BUYBACK DETECTION ──────────────────────────────────────
            # Compare current shares vs implied from historical market cap
            try:
                cashflow = stock.quarterly_cashflow
                if cashflow is not None and not cashflow.empty:
                    # Look for "Repurchase Of Capital Stock" in cashflow
                    buyback_row = None
                    for label in ['Repurchase Of Capital Stock', 'RepurchaseOfCapitalStock',
                                  'Common Stock Repurchased']:
                        if label in cashflow.index:
                            buyback_row = cashflow.loc[label]
                            break
                    if buyback_row is not None:
                        # Los cuatro últimos trimestres SEGUIDOS (negativo =
                        # recompra). Con uno vacío en medio, `head(4)` sumaba
                        # tres y pico, o cinco.
                        ultimos = ultimos_seguidos(buyback_row, 4)
                        recent_buybacks = float(ultimos.sum()) if ultimos is not None else None
                        # El cambio REAL del número de acciones manda sobre el
                        # gasto en recompras. Lo que importa al accionista es
                        # si su trozo crece, no cuánto dinero se gastó: parte
                        # de lo recomprado solo tapa la emisión a empleados, y
                        # la diferencia es sistemática y siempre a favor (BAC
                        # publicaba -6,18% con las acciones cayendo -4,67%).
                        cambio_real = info.get('cambioAccionesPct')
                        if cambio_real is not None:
                            result['shares_change_pct'] = round(float(cambio_real), 2)
                            # «Activa» exige que sea MATERIAL. Con cualquier
                            # recompra valía, y salía True en 41 de 42 picks:
                            # una etiqueta que se cumple en el 98% no informa
                            # de nada y regalaba 3 puntos de score a todos.
                            result['buyback_active'] = bool(cambio_real <= -RECOMPRA_MATERIAL_PCT)
                        elif recent_buybacks is None:
                            pass   # sin cuatro trimestres seguidos no se sabe: ni sí ni no
                        elif recent_buybacks < 0 and market_cap and market_cap > 0:
                            buyback_pct = abs(float(recent_buybacks)) / float(market_cap) * 100
                            result['buyback_active'] = buyback_pct >= RECOMPRA_MATERIAL_PCT
                            result['shares_change_pct'] = round(-buyback_pct, 2)
                            result['shares_change_es_gasto'] = True
                        else:
                            result['buyback_active'] = False
                            if recent_buybacks > 0 and market_cap and market_cap > 0:
                                result['shares_change_pct'] = round(float(recent_buybacks) / float(market_cap) * 100, 2)
                    else:
                        result['buyback_active'] = False
            except Exception:
                pass

            # ── INTEREST COVERAGE ──────────────────────────────────────
            try:
                financials = stock.quarterly_financials
                if financials is not None and not financials.empty:
                    # El resultado OPERATIVO va primero, no el EBIT. La
                    # definición de libro del ratio usa EBIT, pero el «EBIT»
                    # que publica yfinance arrastra las partidas
                    # extraordinarias, y la pregunta que contesta este número
                    # es si el NEGOCIO da para pagar la deuda.
                    #
                    # Kraft Heinz, ejercicio 2025: operativo +4,64 B, EBIT
                    # -4,50 B, y la diferencia es un deterioro de 9,31 B de
                    # marcas que no sale de la caja. Con EBIT la cobertura es
                    # -4,7x, como si no pudiera pagar; con el operativo es
                    # 4,9x, que es lo que de verdad pasa.
                    #
                    # Medido sobre 126 del universo: 27 difieren más de un 10%
                    # y solo uno cambia una decisión — TEVA, 1,79x con EBIT
                    # (dispara los +20 puntos de trampa de dividendo) contra
                    # 3,63x con el operativo. Los demás casos grandes (GOOG
                    # 134 vs 66, TW 634 vs 474) están tan por encima de
                    # cualquier umbral que da igual cuál se use.
                    def _ttm(*etiquetas):
                        for label in etiquetas:
                            if label in financials.index:
                                # Hacen falta los cuatro trimestres, y SEGUIDOS:
                                # sumar dos y compararlos con intereses de dos
                                # sale parecido por casualidad, y con tres no.
                                serie = ultimos_seguidos(financials.loc[label], 4)
                                if serie is not None:
                                    return float(serie.sum()), label
                        return None, None

                    operativo, base = _ttm('Operating Income',
                                           'Total Operating Income As Reported')
                    if operativo is None:
                        operativo, base = _ttm('EBIT')
                    ebit, _ = _ttm('EBIT')
                    interest_val, _ = _ttm('Interest Expense', 'InterestExpense')
                    interest_val = abs(interest_val) if interest_val else None

                    if operativo is not None and interest_val and interest_val > 0:
                        result['interest_coverage'] = round(operativo / interest_val, 1)
                        result['interest_coverage_base'] = base
                        # El del EBIT se publica al lado: cuando los dos se
                        # separan mucho, esa distancia ES la información (hay
                        # extraordinarios de por medio).
                        if ebit is not None:
                            result['interest_coverage_ebit'] = round(ebit / interest_val, 1)
            except Exception:
                pass

            # ── ANALYST REVISION MOMENTUM ──────────────────────────────
            try:
                rec_mean = info.get('recommendationMean')  # 1=Strong Buy, 5=Sell
                num_analysts = info.get('numberOfAnalystOpinions', 0)
                earnings_growth = info.get('earningsGrowth')  # YoY earnings growth estimate
                eps_current = info.get('epsCurrentYear')
                eps_next = info.get('epsNextYear')

                # Method 1: next year vs current year EPS estimates
                if eps_current and eps_next and abs(eps_current) > 0:
                    implied_growth = ((eps_next - eps_current) / abs(eps_current)) * 100
                # Method 2: use earningsGrowth from yfinance
                elif earnings_growth:
                    implied_growth = float(earnings_growth) * 100
                else:
                    implied_growth = None

                if implied_growth is not None:
                    # Weight by analyst conviction: strong buy = full weight
                    if rec_mean is not None and num_analysts is not None and num_analysts >= 3:
                        if rec_mean < 2.0:      # Strong Buy consensus
                            weight = 1.0
                        elif rec_mean < 2.5:    # Buy consensus
                            weight = 0.7
                        elif rec_mean < 3.5:    # Hold
                            weight = 0.4
                        else:                   # Sell
                            weight = 0.2
                        result['analyst_revision_momentum'] = round(implied_growth * weight, 1)
                    else:
                        result['analyst_revision_momentum'] = round(implied_growth * 0.5, 1)
            except Exception:
                pass

            # ── EARNINGS CALENDAR ──────────────────────────────────────
            try:
                earnings_dates = stock.earnings_dates
                if earnings_dates is not None and not earnings_dates.empty:
                    today = pd.Timestamp.now(tz=earnings_dates.index.tz) if earnings_dates.index.tz else pd.Timestamp.now()
                    future = earnings_dates[earnings_dates.index > today]
                    if not future.empty:
                        next_date = future.index[0]
                        days_until = (next_date - today).days
                        result['days_to_earnings'] = int(days_until)
                        result['earnings_date'] = next_date.strftime('%Y-%m-%d')
                        result['earnings_warning'] = days_until <= 7
                        result['earnings_catalyst'] = 7 < days_until <= 21
                        result['earnings_fecha_conocida'] = True
            except Exception:
                pass

        except Exception as e:
            print(f"      ⚠️ Value quality metrics error: {e}")

        return result

    def _calculate_iv_metrics(self, stock, price_history: pd.DataFrame) -> Dict:
        """
        IV vs Realized Volatility metrics:
        - hv_30d: 30-day historical (realized) volatility annualized
        - atm_iv: ATM implied volatility from nearest liquid options expiry
        - iv_ratio: atm_iv / hv_30d  (>1.3 = expensive, <0.8 = cheap)
        - iv_premium_pts: (atm_iv - hv_30d) * 100 in percentage points

        Uses price_history already fetched — no extra yfinance call.
        ATM IV may be None if market is closed or no liquid options.
        """
        result = {
            'hv_30d': None,
            'atm_iv': None,
            'iv_ratio': None,
            'iv_premium_pts': None,
        }
        try:
            if price_history is None or price_history.empty or len(price_history) < 22:
                return result
            rets = price_history['Close'].pct_change().dropna()
            hv30 = float(rets.tail(21).std() * np.sqrt(252) * 100)
            result['hv_30d'] = round(hv30, 1)
        except Exception:
            return result

        try:
            exps = stock.options
            if not exps:
                return result

            # Pick expiry 20-50 days out for a stable IV read
            from datetime import date as _date
            today = _date.today()
            target_exp = None
            for e in exps:
                try:
                    dte = (_date.fromisoformat(e) - today).days
                    if 15 <= dte <= 60:
                        target_exp = e
                        break
                except Exception:
                    continue
            if target_exp is None:
                target_exp = exps[0]

            chain = stock.option_chain(target_exp)
            calls = chain.calls
            if calls.empty:
                return result

            # Get current price from history (last close)
            spot = float(price_history['Close'].iloc[-1])
            atm_idx = (calls['strike'] - spot).abs().idxmin()
            atm_row = calls.loc[atm_idx]
            raw_iv = float(atm_row.get('impliedVolatility') or 0)

            # Reject yfinance placeholder IVs (0, near-zero, or power-of-2/16 values)
            if raw_iv <= 0.001:
                return result
            rounded = round(raw_iv * 16) / 16
            if abs(raw_iv - rounded) < 1e-6:
                return result  # placeholder

            atm_iv_pct = raw_iv * 100
            result['atm_iv'] = round(atm_iv_pct, 1)

            if result['hv_30d'] and result['hv_30d'] > 0:
                result['iv_ratio'] = round(atm_iv_pct / result['hv_30d'], 2)
                result['iv_premium_pts'] = round(atm_iv_pct - result['hv_30d'], 1)
        except Exception:
            pass

        return result

    def _calculate_target_prices(self, info: Dict, ticker: str = '', stock=None) -> Dict:
        """
        Calcula precios objetivo usando 3 métodos:
        1. Analyst consensus (targetMeanPrice de yfinance)
        2. DCF simplificado (FCF per share + growth + discount 10%)
        3. P/E justo (EPS forward × fair P/E basado en crecimiento)

        Returns flat dict con todos los campos de target price.
        """
        result = {
            'target_price_analyst':        None,
            'target_price_analyst_high':   None,
            'target_price_analyst_low':    None,
            'analyst_count':               None,
            'analyst_recommendation':      None,
            'analyst_upside_pct':          None,
            'target_price_dcf':            None,
            'target_price_dcf_upside_pct': None,
            'target_price_pe':             None,
            'target_price_pe_upside_pct':  None,
        }

        try:
            current_price = info.get('currentPrice') or info.get('regularMarketPrice')
            if not current_price or float(current_price) <= 0:
                return result
            current_price = float(current_price)

            # yfinance returns currentPrice in GBp (pence) for UK stocks but
            # FCF/EPS fields are in GBP (pounds) — off by 100x. Multiply by 100.
            currency = str(info.get('currency', '') or '').strip()
            gbp_pence = currency in ('GBp', 'GBX')

            def _upside(target):
                if target and target > 0:
                    return round((target - current_price) / current_price * 100, 1)
                return None

            # ── 1. Analyst consensus ──────────────────────────────────────────
            t_mean = info.get('targetMeanPrice')
            t_high = info.get('targetHighPrice')
            t_low  = info.get('targetLowPrice')
            # Solo en dólares: en Londres (peniques) los objetivos por casa
            # vienen en otra unidad y mezclarlos daría un mínimo absurdo.
            if stock is not None and currency == 'USD':
                try:
                    t_low = objetivo_minimo_vigente(t_low, stock.upgrades_downgrades)
                except Exception:
                    pass   # sin la tabla vale el de Yahoo, tal cual
            n_analysts = info.get('numberOfAnalystOpinions')
            rec = info.get('recommendationKey')

            if t_mean:
                result['target_price_analyst']      = round(float(t_mean), 2)
                result['analyst_upside_pct']        = _upside(float(t_mean))
            if t_high:
                result['target_price_analyst_high'] = round(float(t_high), 2)
            if t_low:
                result['target_price_analyst_low']  = round(float(t_low),  2)
            if n_analysts:
                result['analyst_count']             = int(n_analysts)
            if rec:
                result['analyst_recommendation']    = str(rec)

            # ── 2. DCF simplificado ───────────────────────────────────────────
            fcf         = fcf_fiable(info)
            shares      = info.get('sharesOutstanding')
            growth_rate = crecimiento_sostenible(info)

            # ── AI fallback for missing DCF/P/E inputs ────────────────────────
            _ai_missing = []
            if not fcf:
                _ai_missing.append('freeCashflow')
            if not shares:
                _ai_missing.append('sharesOutstanding')
            if not growth_rate:
                _ai_missing.append('earningsGrowth')
                _ai_missing.append('revenueGrowth')
            if not info.get('epsForwardTwelveMonths'):
                _ai_missing.append('epsForwardTwelveMonths')
            if not info.get('epsTrailingTwelveMonths'):
                _ai_missing.append('epsTrailingTwelveMonths')

            if _ai_missing and _ai_fetch:
                company = _company_name(info, '')
                # `info` ya viene normalizado a la divisa de cotización, pero lo
                # que recupera la IA no pasa por ahí: cada campo declara SU
                # divisa de origen y se convierte con ella. Lo que venga sin
                # procedencia comprobable ya lo descarta ai_data_fetcher.
                _fin_ccy = (info.get('financialCurrency') or currency or '').strip()
                _ai_raw = _ai_fetch(ticker or info.get('symbol', ''), _ai_missing, _fin_ccy, company)
                from ai_data_fetcher import contrastar, to_scalar
                _ai_data = to_scalar(_ai_raw, str(currency or _fin_ccy))
                # Contra lo que ya se sabe de la empresa. `_validated_entry`
                # comprueba la procedencia; esto comprueba la magnitud, que es
                # lo que nadie miraba: un FCF con la coma tres sitios a la
                # derecha llega con su URL impecable y entra en el DCF.
                # check_coherence hace estas mismas cuentas pero corre sobre
                # `info` ANTES de este relleno, así que no los veía.
                _ai_data, _ai_fuera = contrastar(_ai_data, info)
                if _ai_fuera:
                    result['ai_descartados'] = '; '.join(
                        f'{k}: {v}' for k, v in _ai_fuera.items())[:500]
                _ai_used = sorted(k for k, v in _ai_data.items() if v is not None)
                if _ai_used:
                    result['ai_filled_fields'] = ','.join(_ai_used)
                    result['ai_sources'] = '; '.join(
                        f"{k}={_ai_raw[k]['source_url']}" for k in _ai_used if _ai_raw.get(k)
                    )[:500]
                if not fcf and _ai_data.get('freeCashflow'):
                    fcf = _ai_data['freeCashflow']
                if not shares and _ai_data.get('sharesOutstanding'):
                    shares = _ai_data['sharesOutstanding']
                if growth_rate is None:
                    # `is None`, no `not`: un crecimiento de 0 es plano, que es
                    # un dato, y con `not` se sobrescribía con el de la IA.
                    # Y dentro, tampoco `or`: si la IA devuelve un crecimiento
                    # de beneficios de 0 —plano— caía al de INGRESOS, que es
                    # otra magnitud, y el DCF proyectaba cinco años con ella.
                    _g = _ai_data.get('earningsGrowth')
                    growth_rate = _g if _g is not None else _ai_data.get('revenueGrowth')
                if (not info.get('epsForwardTwelveMonths') and _ai_data.get('epsForwardTwelveMonths')) or \
                   (not info.get('epsTrailingTwelveMonths') and _ai_data.get('epsTrailingTwelveMonths')):
                    info = dict(info)
                    if _ai_data.get('epsForwardTwelveMonths'):
                        info['epsForwardTwelveMonths'] = _ai_data['epsForwardTwelveMonths']
                    if _ai_data.get('epsTrailingTwelveMonths'):
                        info['epsTrailingTwelveMonths'] = _ai_data['epsTrailingTwelveMonths']

            # El DCF divide el FCF entre las acciones y compara con el precio:
            # si acciones × precio no cuadra con la capitalización, esos tres
            # números no están en la misma unidad y el resultado es basura
            # (ATLKY 3-ago-2026: +568.9% de upside). Mejor sin DCF que con uno
            # falso — ver financial_cross_check.
            _coh = check_coherence(info)
            _per_share_ok = _coh.get('per_share_reliable', True)
            if not _per_share_ok:
                # El motivo se imprimía y no se publicaba: GOOG, META y MKC
                # salían sin DCF ni P/E y con los dos campos de motivo
                # vacíos, así que el hueco no se distinguía de un fallo.
                print("   ⏭️  DCF/P·E omitidos: datos por acción incoherentes "
                      "con la capitalización")
                result['per_share_no_fiable'] = '; '.join(_coh.get('issues') or [])[:300]

            # Clases múltiples: las declaradas son de UNA clase y el flujo es
            # de la empresa entera, así que dividir por ellas infla el dato
            # por acción. GOOG: 5.527 M declaradas contra 12.230 M reales.
            _efectivas = _coh.get('shares_efectivas')
            if _efectivas:
                shares = _efectivas
                result['acciones_efectivas'] = round(float(_efectivas))

            _dcf_ok, _dcf_motivo = dcf_aplicable(info)
            if not _dcf_ok:
                result['dcf_no_aplicable'] = _dcf_motivo
            # El mismo descuento sirve al DCF inverso de bandas_per, que corre después.
            result['coste_capital_pct'] = round(coste_del_capital(info) * 100, 2)
            if _dcf_ok and _per_share_ok and fcf and shares and float(shares) > 0 and growth_rate:
                fcf_ps = float(fcf) / float(shares)  # FCF per share
                g = float(growth_rate)   # ya viene acotado y sin contaminar
                discount = coste_del_capital(info)
                terminal_g = min(CRECIMIENTO_TERMINAL, discount - MARGEN_SOBRE_TERMINAL)

                # El crecimiento decae linealmente hacia el terminal en vez de
                # mantenerse cinco años y cortarse de golpe.
                pv_fcf, f = 0.0, fcf_ps
                for t in range(1, 6):
                    g_t = g + (terminal_g - g) * (t - 1) / 4
                    f *= (1 + g_t)
                    pv_fcf += f / (1 + discount) ** t
                fcf_y5 = f
                terminal_value = fcf_y5 * (1 + terminal_g) / (discount - terminal_g)
                pv_terminal = terminal_value / (1 + discount) ** 5

                dcf_price = round(pv_fcf + pv_terminal, 2)
                if gbp_pence:
                    dcf_price = round(dcf_price * 100, 2)
                if dcf_price > 0:
                    result['target_price_dcf']            = dcf_price
                    result['target_price_dcf_upside_pct'] = _upside(dcf_price)

            # ── 3. P/E justo ─────────────────────────────────────────────────
            eps_fwd = info.get('epsForwardTwelveMonths')
            eps_ttm = info.get('epsTrailingTwelveMonths')
            g_eps   = growth_rate   # la misma tasa que el DCF, y por lo mismo

            # El BPA normalizado manda: un crédito fiscal de un trimestre
            # infla el reportado y el objetivo sale disparado. YUM, 18-sep-2026:
            # BPA reportado 7,82 (tasa efectiva -0,9% por un crédito de 320 M$)
            # contra 5,99 normalizado — el objetivo por P/E pasaba de 152 $ a
            # 199 $, de +12,4% a +46,8%, sin que la empresa hubiera cambiado.
            eps_norm = info.get('epsNormalizado')
            if eps_norm and float(eps_norm) > 0:
                eps = float(eps_norm)
                result['pe_eps_usado'] = 'normalizado'
                result['pe_eps_motivo'] = info.get('epsNormalizadoMotivo')
            else:
                eps = float(eps_fwd) if eps_fwd and float(eps_fwd) > 0 else (
                      float(eps_ttm) if eps_ttm and float(eps_ttm) > 0 else None)
                result['pe_eps_usado'] = 'reportado'

            if _per_share_ok and eps and eps > 0 and g_eps:
                g_annual = float(g_eps)
                # El PER justo sale del MÚLTIPLO PROPIO de la empresa, no de un
                # PEG = 1. Con PEG = 1, a McDonald's —que lleva años cotizando
                # a 24,7 de mediana— se le asignaba un PER justo de 10 por
                # crecer poco, y el modelo la declaraba «un 50% cara». Le
                # pasaba a 77 de 148 tickers el 18-sep-2026.
                #
                # La mediana del múltiplo propio es el ancla estándar: la
                # empresa vuelve a lo que el mercado le ha pagado. Se acota
                # arriba porque un múltiplo de burbuja tampoco es un ancla
                # (NOW tiene 123 de mediana), y abajo por lo mismo.
                # Sin múltiplo propio utilizable NO se publica objetivo por
                # P/E. El PEG = 1 de antes daba un número para todos y ese era
                # el problema: ADSK salía «un 55% cara» porque su crecimiento
                # de ingresos implica un PER justo de 16 cuando el mercado le
                # ha pagado 58 de mediana. Un número malo es peor que ninguno,
                # porque el que lo lee no sabe que es malo.
                per_propio = info.get('perMedianoHistorico')
                _disp = info.get('perAnclaDispersion')
                _disp = float(_disp) if _disp is not None else None
                fair_pe = None
                if _disp is not None and _disp > PER_ANCLA_DISPERSION_MAX:
                    # Serie demasiado abierta para que la mediana signifique algo.
                    result['pe_ancla'] = None
                    result['pe_sin_ancla_motivo'] = (
                        f'los P/E históricos se separan {_disp:.1f}x la mediana: '
                        f'el ancla la decidiría un año suelto')
                elif per_propio and PER_ANCLA_MIN <= float(per_propio) <= PER_ANCLA_MAX:
                    fair_pe = float(per_propio)
                    result['pe_ancla'] = 'múltiplo propio'
                    # Con cuántos años y cuánto se separan entre sí. Un ancla
                    # de tres puntos la decide un año suelto, y el objetivo
                    # hereda esa fragilidad sin que se note en el número.
                    result['pe_ancla_n'] = info.get('perAnclaN')
                    result['pe_ancla_dispersion'] = info.get('perAnclaDispersion')
                    result['pe_ancla_fragil'] = info.get('perAnclaFragil')
                    if info.get('perAnclaExcluidos'):
                        result['pe_ancla_excluidos'] = info['perAnclaExcluidos']
                else:
                    result['pe_ancla'] = None
                    result['pe_sin_ancla_motivo'] = (
                        f'múltiplo propio {float(per_propio):.0f}x fuera del rango '
                        f'{PER_ANCLA_MIN:.0f}-{PER_ANCLA_MAX:.0f}' if per_propio
                        else 'sin histórico de múltiplo (beneficio negativo o pocos años)')
                pe_target = round(eps * fair_pe, 2) if fair_pe else None
                if pe_target and gbp_pence:
                    pe_target = round(pe_target * 100, 2)
                # Guardia de sensatez. El objetivo es ancla × BPA, y si el
                # BPA viene inflado el objetivo sale disparado sin que nada
                # lo note: MKC el 19-sep-2026 daba 145,54 sobre un precio de
                # 48,72 —un +199%— porque su `trailingEps` (5,89) es el doble
                # del que se deduce de su beneficio anual (2,93 × 269 M de
                # acciones ≈ los 790 M que reportó).
                #
                # No se puede decidir cuál de los dos es el bueno desde aquí
                # —los estados trimestrales de yfinance mezclan trimestres
                # sueltos con acumulados, así que tampoco sirven de árbitro—,
                # pero sí se puede no publicar un número que ningún múltiplo
                # razonable justifica. Un valor que cotiza a menos de la
                # mitad o a más del doble de lo que su propio historial dice
                # no es una oportunidad detectada: es un dato que no cuadra.
                if pe_target and pe_target > 0:
                    _up_pe = _upside(pe_target)
                    if _up_pe is not None and abs(float(_up_pe)) > UPSIDE_PE_ABSURDO:
                        result['pe_sin_ancla_motivo'] = (
                            f'objetivo {pe_target:.0f} sobre un precio de '
                            f'{current_price:.0f} ({float(_up_pe):+.0f}%): el BPA '
                            f'no cuadra con el múltiplo histórico, no se publica')
                    else:
                        result['target_price_pe']            = pe_target
                        result['target_price_pe_upside_pct'] = _up_pe

        except Exception:
            pass  # Return partial results on error

        return result

    def score_batch(
        self,
        tickers: List[str],
        delay: float = 1.5
    ) -> pd.DataFrame:
        """
        Score múltiples tickers en batch

        Args:
            tickers: Lista de tickers
            delay: Delay entre requests

        Returns:
            DataFrame con resultados
        """
        print(f"\n📊 FUNDAMENTAL SCORER - Batch Analysis")
        print(f"Scoring {len(tickers)} tickers...")
        print("=" * 80)

        # Initial pause so GitHub Actions runner IP isn't immediately blocked
        print("⏳ Pausa inicial de 10s para evitar rate limit en batch...")
        time.sleep(10)

        results = []
        consecutive_failures = 0

        for i, ticker in enumerate(tickers, 1):
            print(f"[{i}/{len(tickers)}] {ticker}")

            result = self.score_ticker(ticker)
            results.append(result)

            # Track consecutive failures — if all data is missing, back off harder.
            # El marcador de "sin datos" es ahora fundamental_score vacío (antes
            # era un 50.0 centinela); sin este cambio el backoff dejaría de
            # dispararse en la racha de fallos que precisamente debe detectar.
            is_empty = result.get('fundamental_score') is None
            if is_empty:
                consecutive_failures += 1
            else:
                consecutive_failures = 0

            if consecutive_failures >= 5:
                print(f"   ⏳ 5 fallos consecutivos — pausa larga de 30s para recuperar rate limit")
                time.sleep(30)
                consecutive_failures = 0
            elif i < len(tickers):
                jitter = random.uniform(0, 0.5)
                time.sleep(delay + jitter)

        # Convertir a DataFrame
        df = pd.DataFrame(results)

        # Ordenar por fundamental_score
        df = df.sort_values('fundamental_score', ascending=False)

        print(f"\n✅ Scoring completado: {len(df)} tickers")
        print(f"   Promedio: {df['fundamental_score'].mean():.1f}/100")
        print(f"   Elite (≥80): {len(df[df['fundamental_score'] >= 80])}")
        print(f"   Excellent (≥70): {len(df[df['fundamental_score'] >= 70])}")

        return df

    def save_results(self, df: pd.DataFrame, filename: str = 'fundamental_scores'):
        """Guarda resultados en CSV y JSON"""
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')

        # CSV para fácil lectura
        csv_path = Path(f'docs/{filename}.csv')
        df.to_csv(csv_path, index=False)
        print(f"\n💾 CSV guardado: {csv_path}")

        # JSON con detalles completos
        json_path = Path(f'docs/{filename}_{timestamp}.json')

        # Convertir a dict y manejar numpy types
        results_dict = df.to_dict('records')
        results_dict = self._convert_to_native(results_dict)

        with open(json_path, 'w') as f:
            json.dump(results_dict, f, indent=2)

        print(f"💾 JSON guardado: {json_path}")

        return csv_path, json_path

    def _convert_to_native(self, obj):
        """Convierte numpy types a Python natives para JSON"""
        if isinstance(obj, dict):
            return {k: self._convert_to_native(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [self._convert_to_native(item) for item in obj]
        elif isinstance(obj, (np.integer, np.floating)):
            return float(obj)
        elif isinstance(obj, np.bool_):
            return bool(obj)
        elif isinstance(obj, np.ndarray):
            return obj.tolist()
        elif pd.isna(obj):
            return None
        else:
            return obj


def main():
    """Main execution"""
    import argparse

    parser = argparse.ArgumentParser(description='📊 Fundamental Scorer')
    parser.add_argument('--ticker', type=str, help='Score un ticker específico')
    parser.add_argument('--vcp', action='store_true', help='Score VCP stocks')
    parser.add_argument('--ml', action='store_true', help='Score ML top stocks')
    parser.add_argument('--5d', dest='five_d', action='store_true',
                       help='Include top-insider tickers from 5D scanner (insiders_score >= 60)')
    parser.add_argument('--top', type=int, default=50, help='Top N tickers (default: 50)')
    parser.add_argument('--value', action='store_true',
                       help='Score VALUE tickers from value_opportunities.csv (target prices, ROE)')
    parser.add_argument('--all', action='store_true', help='Score todas las fuentes (VCP + ML + VALUE)')
    parser.add_argument('--curated', action='store_true',
                       help='Score curated universe from curated_tickers.py (Tier 1+2+3+4 + HF watch)')
    parser.add_argument('--curated-all', action='store_true',
                       help='Alias de --curated (desde el 17-sep-2026 el curado se puntúa entero)')
    parser.add_argument('--as-of-date', type=str, default=None,
                       help='Historical date for scoring (YYYY-MM-DD). Only use earnings/financials reported before this date. '
                            'Prevents look-ahead bias in backtesting.')

    args = parser.parse_args()

    # 🔴 FIX LOOK-AHEAD BIAS: Pass as_of_date to scorer
    scorer = FundamentalScorer(as_of_date=args.as_of_date)

    if args.as_of_date:
        print(f"📅 Historical mode: Scoring as of {args.as_of_date}")
        print(f"🔴 Only using earnings/financials reported before this date\n")

    if args.ticker:
        # Score un ticker
        result = scorer.score_ticker(args.ticker)

        print(f"\n{'='*80}")
        print(f"📊 FUNDAMENTAL SCORE: {result['ticker']}")
        print(f"{'='*80}")
        print(f"Company: {result['company_name']}")
        print(f"Sector: {result['sector']} | Industry: {result['industry']}")
        print(f"Price: ${result['current_price']:.2f}")
        print(f"\n🎯 FUNDAMENTAL SCORE: {result['fundamental_score']}/100 - {result['tier']}")
        print(f"\n📊 COMPONENTES:")
        print(f"  📈 Earnings Quality: {result['earnings_quality_score']:.1f}/100")
        for key, value in result['earnings_details'].items():
            print(f"      • {key}: {value}")
        print(f"  🚀 Growth Acceleration: {result['growth_acceleration_score']:.1f}/100")
        for key, value in result['growth_details'].items():
            print(f"      • {key}: {value}")
        print(f"  💪 Relative Strength: {result['relative_strength_score']:.1f}/100")
        for key, value in result['rs_details'].items():
            print(f"      • {key}: {value}")
        print(f"  💰 Financial Health: {result['financial_health_score']:.1f}/100")
        for key, value in result['health_details'].items():
            print(f"      • {key}: {value}")
        print(f"  🎯 Catalyst Timing: {result['catalyst_timing_score']:.1f}/100")
        for key, value in result['catalyst_details'].items():
            print(f"      • {key}: {value}")

    elif args.curated or args.curated_all:
        from curated_tickers import get_universe
        # El curado se puntúa ENTERO. El tier es una etiqueta de calidad, no un
        # filtro de entrada: hasta el 17-sep-2026 `--curated` excluía el TIER_4
        # y dejaba sin medir a 32 empresas de la propia lista curada (YUM, AAPL,
        # AMZN, GOOG, META, ORCL, AVGO, HD, UNP, BLK, ASML...). No es que no
        # pasaran el filtro: no se medían, y por eso la app no sabía decir por
        # qué faltaban. Lo que decide si algo se recomienda es el score y los
        # guards. `--curated-all` se queda como alias, ya no distingue.
        tickers = get_universe(include_hf_watch=True)
        tier_label = 'T1+T2+T3+T4+HF'
        print(f"🎯 Universo curado ({tier_label}): {len(tickers)} tickers")
        print(f"📊 Scoring {len(tickers)} tickers únicos...")
        results_df = scorer.score_batch(tickers)
        scorer.save_results(results_df)
        print(f"\n{'='*80}")
        print(f"🏆 TOP 10 FUNDAMENTAL SCORES")
        if not results_df.empty and 'fundamental_score' in results_df.columns:
            top10 = results_df.nlargest(10, 'fundamental_score')
            for _, row in top10.iterrows():
                print(f"  {row['ticker']:8s} {row['fundamental_score']:.1f}")

    elif args.vcp or args.ml or args.all or args.five_d or args.value:
        tickers = []

        # Cargar tickers según fuente
        if args.vcp or args.all:
            vcp_path = Path('docs/reports/vcp/latest.csv')
            if vcp_path.exists():
                vcp_df = pd.read_csv(vcp_path)
                vcp_tickers = vcp_df['ticker'].head(args.top).tolist()
                tickers.extend(vcp_tickers)
                print(f"📊 Cargados {len(vcp_tickers)} tickers de VCP scan")

        if args.ml or args.all:
            ml_path = Path('docs/ml_scores.csv')
            if ml_path.exists():
                ml_df = pd.read_csv(ml_path)
                ml_tickers = ml_df['ticker'].head(args.top).tolist()
                tickers.extend(ml_tickers)
                print(f"🤖 Cargados {len(ml_tickers)} tickers de ML scores")

        if args.five_d or args.all:
            # Include tickers with significant insider activity (not in VCP universe)
            d5_path = Path('docs/super_opportunities_5d_complete_with_earnings.csv')
            if d5_path.exists():
                d5_df = pd.read_csv(d5_path)
                if 'insiders_score' in d5_df.columns and 'ticker' in d5_df.columns:
                    # Only high-insider tickers (recurring/strong insider conviction)
                    high_insider = d5_df[d5_df['insiders_score'] >= 60]['ticker'].tolist()
                    before = len(tickers)
                    tickers.extend(high_insider)
                    added = len(set(high_insider) - set(tickers[:before]))
                    print(f"👔 Cargados {len(high_insider)} tickers 5D (insiders≥60), {added} nuevos")
                else:
                    print("⚠️  5D data no tiene insiders_score — saltando")
            else:
                print("⚠️  No se encontró 5D data — saltando")

        if args.value or args.all:
            # Include VALUE tickers to get target prices, ROE, margins
            val_path = Path('docs/value_opportunities.csv')
            if val_path.exists():
                val_df = pd.read_csv(val_path)
                val_tickers = val_df['ticker'].tolist()
                before = len(set(tickers))
                tickers.extend(val_tickers)
                added = len(set(tickers)) - before
                print(f"💎 Cargados {len(val_tickers)} tickers VALUE, {added} nuevos")

        # Eliminar duplicados
        tickers = list(dict.fromkeys(tickers))

        if not tickers:
            print("❌ No se encontraron tickers. Ejecuta primero VCP scan o ML scoring")
            return

        print(f"\n📊 Scoring {len(tickers)} tickers únicos...")

        # Score batch
        results_df = scorer.score_batch(tickers)

        # Guardar
        scorer.save_results(results_df)

        # Mostrar top 10
        print(f"\n{'='*80}")
        print(f"🏆 TOP 10 FUNDAMENTAL SCORES")
        print(f"{'='*80}")
        print(f"{'Ticker':<8} {'Company':<30} {'F-Score':<8} {'Quality':<15}")
        print(f"{'-'*80}")

        for _, row in results_df.head(10).iterrows():
            ticker = row['ticker']
            company = str(row['company_name'])[:28]
            score = row['fundamental_score']
            quality = row['quality']

            print(f"{ticker:<8} {company:<30} {score:<8.1f} {quality:<15}")

    else:
        print("❌ Especifica --ticker, --vcp, --ml, o --all")
        print("\nEjemplos:")
        print("  python3 fundamental_scorer.py --ticker AAPL")
        print("  python3 fundamental_scorer.py --vcp --top 50")
        print("  python3 fundamental_scorer.py --ml --top 30")
        print("  python3 fundamental_scorer.py --all --top 100")


if __name__ == "__main__":
    main()
