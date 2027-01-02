import axios from 'axios'
import { supabase } from '@/lib/supabase'

const API_BASE = import.meta.env.VITE_API_URL || ''

// Cache session token — onAuthStateChange fires INITIAL_SESSION immediately
// on setup, so no separate getSession() call needed. Interceptor stays sync.
let _cachedToken: string | null = null
let _tokenExpiresAt: number | null = null
supabase.auth.onAuthStateChange((_event, session) => {
  _cachedToken = session?.access_token ?? null
  if (session?.access_token) {
    try {
      const payload = JSON.parse(atob(session.access_token.split('.')[1]))
      _tokenExpiresAt = payload.exp ? payload.exp * 1000 : null
    } catch { _tokenExpiresAt = null }
  } else {
    _tokenExpiresAt = null
  }
})

export const apiClient = axios.create({
  baseURL: API_BASE,
  timeout: 60000,
})

// Attach Supabase JWT to every request; refresh proactively if expiring soon
apiClient.interceptors.request.use(async (config) => {
  // Fallback: if onAuthStateChange hasn't fired yet, fetch session directly
  if (!_cachedToken) {
    try {
      const { data: { session } } = await supabase.auth.getSession()
      _cachedToken = session?.access_token ?? null
      if (session?.access_token) {
        const payload = JSON.parse(atob(session.access_token.split('.')[1]))
        _tokenExpiresAt = payload.exp ? payload.exp * 1000 : null
      }
    } catch { /* ignore */ }
  }
  // Proactive refresh if token expires in less than 2 minutes
  if (_cachedToken && _tokenExpiresAt && Date.now() > _tokenExpiresAt - 120_000) {
    try {
      const { data: { session } } = await supabase.auth.refreshSession()
      _cachedToken = session?.access_token ?? null
      if (session?.access_token) {
        const payload = JSON.parse(atob(session.access_token.split('.')[1]))
        _tokenExpiresAt = payload.exp ? payload.exp * 1000 : null
      }
    } catch { /* keep old token */ }
  }
  if (_cachedToken) {
    config.headers.Authorization = `Bearer ${_cachedToken}`
  }
  return config
})

// Un JWT de Supabase válido no significa "tiene acceso" — el backend lo
// rechaza con 403 not_authorized si el email no está en ALLOWED_EMAILS (p.ej.
// alguien que se registró con el self-signup pero no está en la lista). Sin
// esto, ese caso se veía como "Request failed with status code 403" en cada
// pantalla — el mensaje del backend explica lo que pasa de verdad, y cerrar
// sesión evita que se quede reintentando con un JWT que nunca va a pasar.
apiClient.interceptors.response.use(
  (response) => response,
  async (error) => {
    if (error?.response?.status === 403 && error.response.data?.error === 'not_authorized') {
      await supabase.auth.signOut()
      return Promise.reject(new Error(error.response.data?.message
        ?? 'Tu cuenta no tiene acceso a esta app.'))
    }
    return Promise.reject(error)
  }
)

export interface ValueOpportunity {
  ticker: string
  company_name: string
  current_price: number
  value_score: number
  conviction_grade?: string
  conviction_score?: number
  conviction_reasons?: string
  conviction_positives?: number
  conviction_red_flags?: number
  sector?: string
  target_price_analyst?: number
  analyst_upside_pct?: number
  analyst_count?: number
  fcf_yield_pct?: number
  /** false en bancos, aseguradoras, REIT y negocios cuyo capex se come el flujo: ahí el FCF no es caja libre. */
  fcf_es_caja_libre?: boolean
  /** `analyst_upside_pct / 8`. NO es el R:R de la ficha — ver `rr_operativo`. */
  risk_reward_ratio?: number
  /** R:R de ESTA ficha: (salida − entrada) / (entrada − stop). */
  rr_operativo?: number | null
  dividend_yield_pct?: number
  buyback_active?: boolean
  days_to_earnings?: number
  earnings_warning?: boolean
  market?: string
  entry_price?: number
  stop_loss?: number
  target_price?: number
  thesis?: string
  proximity_to_52w_high?: number
  // Rango de 52 semanas y los tres precios objetivo — los pinta ValuationBar.
  // Estaban en el CSV desde siempre; sin tipar aquí llegaban como string y el
  // gráfico los descartaba en silencio.
  pct_from_52w_high?: number | null
  pct_from_52w_low?: number | null
  target_price_dcf?: number | null
  target_price_pe?: number | null
  // Fundamental growth signals
  eps_accelerating?: boolean | null
  eps_accel_quarters?: number | null
  rev_accelerating?: boolean | null
  short_squeeze_potential?: boolean | null
  earnings_catalyst?: boolean | null
  // Piotroski F-Score (Proven: +13.4% annual alpha)
  piotroski_score?: number
  piotroski_label?: string
  // Magic Formula (Greenblatt) + PEG (Lynch)
  ebit_ev_yield?: number
  roic_greenblatt?: number
  magic_formula_rank?: number
  peg_ratio?: number
  rev_growth_yoy?: number | null
  // Nota de Value US (value_bands.nota_value) e historia del PER (bandas_per)
  value_grupo?: 'PRIORIDAD' | 'OBSERVAR' | '' | null
  value_barata?: number | null
  value_falta?: string | null
  per_norm?: number | null
  per_mediana_10a?: number | null
  /** Meses de historia de PER con que se compara: 120, o menos desde 24 (bandas_per). */
  per_meses?: number | null
  per_z?: number | null
  precio_per_menos_1s?: number | null
  precio_per_media?: number | null
  bpa_sobre_tendencia_pct?: number | null
  per_sin_dato_motivo?: string | null
  ventas_anual_pct?: number | null
  ventas_anual_anio?: number | null
  revision_4s_pct?: number | null
  revision_13s_pct?: number | null
  // DCF inverso (bandas_per): el crecimiento que supone el precio. Dato, no puntúa
  crecimiento_descontado_pct?: number | null
  crecimiento_descontado_motivo?: string | null
  crecimiento_analistas_pct?: number | null
  crecimiento_analistas_hasta?: number | null
  value_avisos?: string | null
  // PRIORIDAD por recorrido: DCF y P/E propios le ven +100 % con el beneficio en su tendencia
  value_dobla?: boolean | null
  /** Ya era Prioridad y no tiene motivo de venta: se mantiene sin cumplir hoy la entrada (value_bands). */
  value_mantiene?: boolean | null
  /** Pegas del verificador de fichas a una Prioridad: se publica marcada, no se oculta (1-dic-2026). */
  en_revision?: string | null
  recorrido_propio_pct?: number | null
  // Peso en cartera (position_sizing.csv), pegado al cargar la lista
  peso_objetivo_pct?: number | null
  peso_motivo?: string | null
  // Inversores 13F (los de Dataroma, hedge_fund_tracker.py): cuántos la tienen
  // y, en frase ya hecha, quién compra y quién vende en su último trimestre
  hedge_fund_count?: number
  hedge_fund_names?: string
  inversores_compran?: string
  inversores_venden?: string
  inversores_n_compran?: number
  inversores_n_venden?: number
  // Health/earnings metrics (from global CSV)
  roe_pct?: number
  profit_margin_pct?: number
  revenue_growth_pct?: number
  pe_forward?: number
  pe_trailing?: number
  // Cerebro IA synthesized signal (written by cerebro.py → read by super_score_integrator)
  cerebro_signal?: string
  cerebro_score_adj?: number
  // AI quality filter reasoning (ai_quality_filter.py via Groq)
  ai_reasoning?: string | null
  ai_verdict?: string | null
  ai_confidence?: number | null
  // Claude data-check (ai_quality_filter.py — plausibilidad de los datos, no veredicto)
  data_warning?: string | null
  // Owner Earnings AI validator (owner_earnings_validator.py)
  oe_ai_adjustment?: number | null
  oe_ai_verdict?: string | null
  // Analyst revisions (analyst_revisions_tracker.py)
  target_change_7d_pct?: number | null
  target_change_30d_pct?: number | null
  upgrade_days_14d?: number | null
  downgrade_days_14d?: number | null
  target_revision_bonus?: number | null
  // ML Scorer (ml_scorer.py → docs/ml_scores.csv)
  ml_score?: number | null
  ml_win_prob?: number | null
  ml_confidence?: number | null
  // ML Win Predictor (ml_win_predictor.py → docs/ml_win_probability.json)
  ml_win_probability?: number | null
  ml_win_label?: string | null
  // Triangulación de upside (super_score_integrator.add_upside_triangulation)
  upside_triangulated_pct?: number | null
  upside_divergence_pts?: number | null
  upside_divergence?: 'ALTA' | 'MEDIA' | ''
  target_price_dcf_upside_pct?: number | null
  target_price_pe_upside_pct?: number | null
  /** |DCF − P/E|: cuánto se separan los modelos propios ENTRE ELLOS. */
  modelos_dispersion_pts?: number | null
  /** CONTRADICEN = uno la ve barata y el otro cara: no hay valoración propia. */
  modelos_acuerdo?: 'CONTRADICEN' | 'DISPERSOS' | 'COHERENTES' | ''
  // Timing de entrada (technical_filter._entry_readiness)
  entry_readiness?: 'ESPERAR' | 'VIGILAR' | 'ENTRADA'
  entry_readiness_reason?: string
  // Tasa base: qué hizo este valor las otras veces que estuvo así (tasa_base.py)
  tasa_base_frase?: string | null
  tasa_base_n?: number | null
  tasa_base_caida_mediana_pct?: number | null
  tasa_base_caida_peor_pct?: number | null
  tasa_base_arriba_pct?: number | null
  tasa_base_bimodal?: boolean | null
  // Soporte con FECHA e historial de si aguantó (soportes.py). Un nodo de
  // volumen no dice cuándo se formó ni si defendió el nivel al ponerse a prueba.
  soporte_frase?: string | null
  soporte_nivel?: number | null
  soporte_distancia_pct?: number | null
  soporte_dias?: number | null
  soporte_aguanto?: number | null
  soporte_roto?: number | null
  soporte_antiguo?: boolean | null
  tech_stage?: string
  relative_strength_6m?: number | null
  // Por qué está barata (why_cheap_analyzer): lo genera Claude con búsqueda web
  // y las fuentes salen de los bloques de resultado de la herramienta, no de lo
  // que el modelo escriba. Es la pregunta que decide una compra value —
  // castigo circunstancial vs deterioro real — y hasta el 9-ago-2026 el
  // backend la calculaba y la app no la mostraba en ninguna parte.
  why_cheap?: 'DETERIORO' | 'CICLICO' | 'EVENTO' | 'SENTIMIENTO' | 'SIN_DATOS'
  why_cheap_resumen?: string
  why_cheap_fuentes?: string
  // % del float en corto. Se MUESTRA, no se puntúa: medido sobre 6265
  // observaciones del propio universo no predice el retorno (spearman +0,06 a
  // 21d). Va como contexto para el criterio del usuario, no como veredicto.
  short_percent_float?: number | null
  // IV vs Realized Volatility (options pricing signal)
  hv_30d?: number | null
  atm_iv?: number | null
  iv_ratio?: number | null
  iv_premium_pts?: number | null
  // Score breakdown bonuses (from super_score_integrator.py)
  piotroski_bonus?: number | null
  fcf_bonus?: number | null
  dividend_bonus?: number | null
  buyback_bonus?: number | null
  revision_bonus?: number | null
  rr_bonus?: number | null
  sector_bonus?: number | null
  insider_bonus?: number | null
  institutional_bonus?: number | null
  options_bonus?: number | null
  mr_bonus?: number | null
  hf_bonus?: number | null
  days_in_list?: number | null
  profitability_penalty?: number | null
}

export interface MomentumOpportunity {
  ticker: string
  company_name: string
  current_price: number
  momentum_score: number
  vcp_score?: number
  proximity_to_52w_high?: number
  trend_template_score?: number
  target_price_analyst?: number
  analyst_upside_pct?: number
}

export interface InsiderData {
  ticker: string
  company_name?: string
  company?: string          // US CSV field name
  purchase_count: number
  unique_insiders: number
  days_span: number
  first_purchase?: string
  last_purchase: string
  total_qty?: number        // US field
  total_shares?: number     // EU field
  confidence_score: number
  confidence_label?: string // EU field
  market?: string
}

export interface OptionsFlowItem {
  ticker: string
  company_name?: string
  sentiment: string
  flow_score: number
  quality: string
  current_price?: number
  total_premium?: number
  put_call_ratio?: number
  unusual_calls?: number
  unusual_puts?: number
  sentiment_emoji?: string
}

export interface MeanReversionItem {
  ticker: string
  company_name?: string
  strategy: string
  quality: string
  reversion_score: number
  current_price?: number
  entry_zone?: string
  target?: number
  stop_loss?: number
  rsi?: number
  drawdown_pct?: number
  risk_reward?: number
  support_level?: number
  resistance_level?: number
  distance_to_support_pct?: number
  volume_ratio?: number
  detected_date?: string
  ai_confirmation?: 'YES' | 'CAUTION' | 'NO' | null
  ai_confidence?: number | null
  ai_reason?: string | null
  historical_win_rate?: number | null
}

export interface SectorRotationData {
  results: Array<{
    sector: string
    status: string
    velocity: number
    relative_strength: number
  }>
  alerts: Array<{
    type: string
    sector: string
    message: string
  }>
  opportunities: Array<Record<string, unknown>>
  timestamp?: string
}

export interface PortfolioSummary {
  total_signals?: number
  unique_tickers?: number
  date_range?: string
  active_signals?: number
  completed_signals?: number
  overall?: Partial<Record<'90d' | '180d' | '365d',
    { count: number; win_rate: number | null; avg_return: number | null }>>
  value_strategy?: StrategyStats
  eu_value_strategy?: StrategyStats
  top_performers?: Array<Record<string, unknown>>
  /** Horizonte al que están ordenados top/worst performers ('90d', '180d'…). */
  performers_horizon?: string | null
  worst_performers?: Array<Record<string, unknown>>
  recent_signals?: Array<Record<string, unknown>>
  avg_max_drawdown?: number
  score_correlation?: number
  alpha?: Partial<Record<'90d' | '180d' | '365d', AlphaStat>>
  alpha_us?: Partial<Record<'14d' | '30d' | '90d' | '180d' | '365d', AlphaStat>>
  alpha_eu?: Partial<Record<'14d' | '30d' | '90d' | '180d' | '365d', AlphaStat>>
}

export interface StrategyPeriodStats {
  count?: number
  win_rate?: number | null
  /** Intervalo de Wilson al 95% sobre el win rate, en %. Un 100% con n=8
   *  abarca [67,6 · 100]: sin esto se lee igual que un 66,7% con n=27. */
  ci_low?: number | null
  ci_high?: number | null
  avg_return?: number | null
  median_return?: number | null
  best?: number | null
  worst?: number | null
  basis?: string
}

export interface StrategyStats {
  count?: number
  '90d'?: StrategyPeriodStats
  '180d'?: StrategyPeriodStats
  '365d'?: StrategyPeriodStats
}

export interface AlphaStat {
  count: number
  avg_alpha: number | null
  avg_signal_return: number | null
  avg_benchmark_return: number | null
  positive_alpha_rate: number | null
  best_alpha: number | null
  worst_alpha: number | null
}

export interface MarketRegime {
  us: Record<string, unknown>
  eu: Record<string, unknown>
}

export const fetchValueOpportunities = async (): Promise<{
  data: { data: ValueOpportunity[]; count: number; source: string }
}> => {
  // SOLO el fichero filtrado. Sin caer al sin-filtrar.
  //
  // Había un fallback a value_opportunities.csv cuando el filtrado venía
  // vacío, y se anulaba con el propio gate: el gate es fail-CLOSED (si Claude
  // no verifica un pick, no se publica) y esto era fail-OPEN (si no se publicó
  // ninguno, se enseña el universo entero). El 11-sep el presupuesto de Claude
  // se agotó, el filtrado quedó en 0 filas, y la app estuvo tres días
  // enseñando 54 ideas SIN verificar con el mismo aspecto que las buenas, sin
  // avisar. El aviso de Telegram decía "0 filas" mientras la pantalla decía
  // otra cosa.
  //
  // Cero picks verificados es una RESPUESTA, no un fallo: se devuelve vacío y
  // la página lo explica. Criterio del usuario: 0 señales antes que señales
  // falsas. Solo si el fichero no se puede leer (404, red) se prueba la API.
  //
  // Se enriquece con los grados de conviction.csv, que puede mezclar ADR de
  // US/EU y filtra a grado≥B, así que le faltan tickers nuevos: el filtrado
  // manda y conviction solo aporta el grado donde lo tiene.
  {
    try {
      const base = await fetchValueCsv('value_opportunities_filtered.csv')
      // Try to enrich with conviction grades (best-effort)
      try {
        const conv = await fetchValueCsv('value_conviction.csv')
        const gradeMap = new Map(conv.data.map(r => [r.ticker, r]))
        base.data = base.data.map(r => {
          const c = gradeMap.get(r.ticker)
          if (!c) return r
          return {
            ...r,
            conviction_grade: c.conviction_grade ?? r.conviction_grade,
            conviction_score: c.conviction_score ?? r.conviction_score,
            conviction_reasons: c.conviction_reasons ?? r.conviction_reasons,
            conviction_positives: c.conviction_positives ?? r.conviction_positives,
            conviction_red_flags: c.conviction_red_flags ?? r.conviction_red_flags,
          }
        })
      } catch { /* conviction enrichment failed — show tickers without grades */ }
      // El peso en cartera lo calcula position_sizer después del filtro: si no está,
      // la lista sale igual y la ficha no enseña peso.
      try {
        const pesos = new Map((await fetchPesosValue()).map(p => [p.ticker, p]))
        base.data = base.data.map(r => {
          const p = pesos.get(r.ticker)
          return p ? { ...r, peso_objetivo_pct: p.peso_objetivo_pct, peso_motivo: p.peso_motivo } : r
        })
      } catch { /* sin pesos: la lista no depende de ellos */ }
      return { data: base }
    } catch { /* el CSV no se pudo leer: se prueba la API */ }
  }
  const res = await apiClient.get<{ data: ValueOpportunity[]; count: number; source: string }>('/api/value-opportunities')
  return { data: res.data }
}

const STATIC_DATA_BASE = (import.meta.env.VITE_CSV_BASE as string | undefined) || 'https://tantancansado.github.io/stock_analyzer_a'

/** Peso en cartera de cada idea de Value US (position_sizer.py). */
export interface PesoIdea {
  ticker: string
  value_grupo: string
  volatilidad_pct: number | null
  peso_completo_pct: number | null
  peso_objetivo_pct: number | null
  ciclo: string
  peso_motivo: string
}

/** El estado de cada empresa del universo frente a la regla (value_estado.csv, lo publicado). */
export interface EstadoValue { ticker: string; value_grupo: string; motivo_fuera: string }
export async function fetchEstadoValue(): Promise<EstadoValue[]> {
  const res = await fetch(`${STATIC_DATA_BASE}/value_estado.csv`, { cache: 'no-store' })
  if (!res.ok) throw new Error(`CSV fetch failed: ${res.status}`)
  return parseCsvRows(await res.text()).map(r => ({ ticker: r.ticker, value_grupo: r.value_grupo ?? '', motivo_fuera: r.motivo_fuera ?? '' }))
}

/** Lo que dijeron las noticias de por qué ha caído (why_cheap_analyzer): DETERIORO veta. Sin estudio, null. */
export interface EstudioNoticias { veredicto?: string; resumen?: string }
export async function fetchEstudioNoticias(ticker: string): Promise<EstudioNoticias | null> {
  const res = await fetch(`${STATIC_DATA_BASE}/why_cheap_cache.json`, { cache: 'no-store' })
  if (!res.ok) throw new Error(`JSON fetch failed: ${res.status}`)
  return ((await res.json()) as Record<string, EstudioNoticias>)[ticker] ?? null
}

/** «¿Y esta?»: la regla aplicada hoy a una empresa de fuera del universo (Railway, regla_cualquiera.py). */
export interface VeredictoRegla {
  ticker: string
  nombre?: string
  precio?: number
  divisa?: string
  grupo: 'PRIORIDAD' | 'OBSERVAR' | 'FUERA' | null
  porque: string
  falta?: string[]
  recorrido_pct?: number | null
  a_falta_del_estudio?: boolean
  datos?: {
    ventas_anual_pct: number | null; ventas_trimestre_pct: number | null; per_hoy: number | null
    per_media: number | null; per_entrada: number | null; analistas_pct: number | null
    beneficio_sobre_tendencia_pct: number | null
  }
  fuente?: string
}
export async function fetchReglaParaCualquiera(ticker: string): Promise<VeredictoRegla> {
  const res = await apiClient.get<VeredictoRegla>(`/api/regla/${encodeURIComponent(ticker)}`, { timeout: 60_000 })
  return res.data
}

export async function fetchPesosValue(): Promise<PesoIdea[]> {
  const res = await fetch(`${STATIC_DATA_BASE}/position_sizing.csv`, { cache: 'no-store' })
  if (!res.ok) throw new Error(`CSV fetch failed: ${res.status}`)
  const num = (v: string) => (v === '' || Number.isNaN(Number(v)) ? null : Number(v))
  const filas = parseCsvRows(await res.text())
  // El CSV del dimensionador viejo (Kelly) no trae el motivo: no es «cero ideas».
  if (filas.length > 0 && !('peso_motivo' in filas[0])) throw new Error('El cálculo del peso aún no se ha publicado: sale con el próximo pipeline')
  return filas
    .map(r => ({
      ticker: r.ticker, value_grupo: r.value_grupo ?? '', volatilidad_pct: num(r.volatilidad_pct),
      peso_completo_pct: num(r.peso_completo_pct), peso_objetivo_pct: num(r.peso_objetivo_pct),
      ciclo: r.ciclo ?? '', peso_motivo: r.peso_motivo ?? '',
    }))
}

/** Una idea de Prioridad del registro (portfolio_tracker.historial_ideas): entra al
 *  publicarse en Prioridad y se cierra cuando la regla dice vender. */
export interface IdeaReal {
  ticker: string
  empresa: string
  entrada: string
  precio_entrada: number | null
  salida: string | null
  precio_salida: number | null
  motivo_salida: string | null
  abierta: boolean
  dias: number
  resultado_pct: number | null
  sp500_pct: number | null
  puede_doblar: boolean
}

export interface HistorialIdeas {
  generado: string
  ideas: IdeaReal[]
  resumen: {
    ideas: number; cerradas: number; abiertas: number; ganadoras: number; le_ganan_al_sp500: number
    resultado_medio_pct: number | null; sp500_medio_pct: number | null
  }
}

/** Un paso por Prioridad de la regla de hoy aplicada hacia atrás (simulacion_value.py). */
export interface OperacionSimulada {
  ticker: string
  entra: string
  sale: string | null
  meses: number
  resultado_pct: number
  sp500_pct: number
  motivo: string | null
  abierta: boolean
}

export interface TramoSimulacion {
  operaciones: number; le_ganan_al_sp500: number; ganadoras: number
  frente_al_sp500_mediana: number; frente_al_sp500_media: number
  resultado_mediana: number; meses_mediana: number
}

export interface PuntoCartera { mes: string; app: number; sp500: number; universo?: number; app_neto?: number; invertido: number; ideas: number }

export interface TramoCartera {
  app: { total_pct: number; anual_pct: number; peor_caida_pct: number }
  sp500: { total_pct: number; anual_pct: number; peor_caida_pct: number }
  /** Todas las empresas del universo por igual: el mismo sesgo de supervivencia que la app. */
  universo?: { total_pct: number; anual_pct: number; peor_caida_pct: number }
  /** La app tras el impuesto aproximado sobre lo ganado al vender cada idea. */
  app_neto?: { total_pct: number; anual_pct: number; peor_caida_pct: number }
  meses: number
}

export interface ResumenCartera {
  todo: TramoCartera | null; '2021-23': TramoCartera | null; '2024-26': TramoCartera | null
  ultimos_12_meses: TramoCartera | null; invertido_medio_pct: number; meses_sin_ideas: number
}

/** Una regla candidata que compite en vivo con la de hoy; no cambia nada hasta cumplir su meta. */
export interface CandidataEnPrueba { clave: string; texto: string; desde: string; meses: number; ventaja_pts: number | null; compras_distintas: number; gana: boolean }

export interface SimulacionValue {
  generado: string
  desde: string
  empresas: number
  /** La cartera entera siguiendo la app (pesos de la app, el resto en el S&P), desde 100. */
  cartera?: PuntoCartera[]
  resumen_cartera?: ResumenCartera | null
  laboratorio?: CandidataEnPrueba[]
  operaciones: OperacionSimulada[]
  resumen: { todas: TramoSimulacion | null; '2021-23': TramoSimulacion | null; '2024-26': TramoSimulacion | null; abiertas: TramoSimulacion | null }
}

/** La cartera modelo en vivo (cartera_modelo.py): la app seguida al pie de la letra desde el 9-nov-2026. */
export interface CarteraModelo {
  generado: string
  inicio: string
  base_oro_pct: number
  operaciones: { ticker: string; entrada: string; precio_entrada: number; peso_pct: number | null; salida: string | null; precio_salida: number | null; motivo: string | null }[]
  serie: { fecha: string; valor: number; sp500: number; en_ideas_pct: number }[]
  posiciones: { ticker: string; entrada: string; peso_hoy_pct: number; resultado_pct: number }[]
  realizado: Record<string, number>
  criterio: {
    texto: string; fijado_el: string; juzgar_el: string; dias_en_vivo: number; dias_que_faltan: number
    valor_tras_impuestos: number; ventaja_tras_impuestos_pts: number; rango_simulacion_12m_pts: [number, number] | null; cumple_hoy: boolean
  }
}

/** Los ficheros de la página de Resultados. El que aún no existe llega como null:
 *  la página dice qué falta en vez de fallar entera. */
export async function fetchResultados(): Promise<{ reales: HistorialIdeas | null; simulacion: SimulacionValue | null; modelo: CarteraModelo | null }> {
  const leer = async <T,>(fichero: string): Promise<T | null> => {
    const res = await fetch(`${STATIC_DATA_BASE}/${fichero}`, { cache: 'no-store' })
    if (res.status === 404) return null
    if (!res.ok) throw new Error(`No se pudo leer ${fichero}: ${res.status}`)
    return res.json() as Promise<T>
  }
  const [reales, simulacion, modelo] = await Promise.all([
    leer<HistorialIdeas>('historial_ideas.json'), leer<SimulacionValue>('simulacion_value.json'),
    leer<CarteraModelo>('cartera_modelo.json'),
  ])
  return { reales, simulacion, modelo }
}

/**
 * Fetcher unificado para endpoints con dualidad estático/API.
 *
 * En producción (VITE_CSV_BASE definido) lee el JSON directamente de
 * GitHub Pages — siempre fresco, no depende del deploy de Railway.
 * En dev (sin VITE_CSV_BASE) cae al API Flask local.
 *
 * Reemplaza el patrón repetido 14 veces:
 *   const csvBase = import.meta.env.VITE_CSV_BASE as string | undefined
 *   if (csvBase) {
 *     const url = `${csvBase}/foo.json`
 *     const res = await apiClient.get(url, { transformResponse: [...] })
 *     return { data: res.data }
 *   }
 *   return apiClient.get('/api/foo')
 *
 * @param staticFile  nombre del archivo en docs/ (p.ej. "unusual_flow.json")
 * @param apiPath     path del endpoint Flask (p.ej. "/api/unusual-flow")
 */
export async function fetchStaticOrApi<T>(staticFile: string, apiPath: string): Promise<{ data: T }> {
  const csvBase = import.meta.env.VITE_CSV_BASE as string | undefined
  if (csvBase) {
    const url = `${csvBase}/${staticFile}`
    const res = await apiClient.get<T>(url, {
      transformResponse: [(d) => typeof d === 'string' ? JSON.parse(d) : d],
    })
    return { data: res.data }
  }
  const res = await apiClient.get<T>(apiPath)
  return { data: res.data }
}

// Simple quoted-CSV parser (handles commas inside "..." fields)
export function parseCsvRows(text: string): Record<string, string>[] {
  const lines = text.trim().split('\n')
  if (lines.length < 2) return []
  const splitRow = (line: string): string[] => {
    const out: string[] = []
    let cur = '', inQ = false
    for (let i = 0; i < line.length; i++) {
      const ch = line[i]
      if (ch === '"') { if (inQ && line[i + 1] === '"') { cur += '"'; i++ } else inQ = !inQ }
      else if (ch === ',' && !inQ) { out.push(cur); cur = '' }
      else cur += ch
    }
    out.push(cur)
    return out
  }
  const headers = splitRow(lines[0])
  return lines.slice(1).filter(l => l.trim()).map(line => {
    const vals = splitRow(line)
    const obj: Record<string, string> = {}
    headers.forEach((h, i) => { obj[h.trim()] = vals[i] ?? '' })
    return obj
  })
}

export const VALUE_NUMERIC = new Set([
  'current_price','value_score','conviction_score','conviction_positives','conviction_red_flags',
  'target_price_analyst','target_price_analyst_high','target_price_analyst_low','analyst_upside_pct',
  'analyst_count','fcf_yield_pct','risk_reward_ratio','dividend_yield_pct','days_to_earnings',
  'entry_price','stop_loss','target_price','proximity_to_52w_high','piotroski_score',
  'ebit_ev_yield','roic_greenblatt','peg_ratio','roe_pct','profit_margin_pct',
  'revenue_growth_pct','pe_forward','pe_trailing','market_cap','payout_ratio_pct',
  'dividend_rate','five_yr_avg_dividend_yield_pct','shares_change_pct','interest_coverage',
  'value_barata','per_norm','per_mediana_10a','per_meses','per_z','precio_per_menos_1s','precio_per_media',
  'bpa_sobre_tendencia_pct','ventas_anual_pct','ventas_anual_anio','revision_4s_pct','revision_13s_pct','recorrido_propio_pct','peso_objetivo_pct',
  'crecimiento_descontado_pct','crecimiento_analistas_pct','crecimiento_analistas_hasta',
  'analyst_revision_momentum','fundamental_score','earnings_quality_score','growth_acceleration_score',
  'relative_strength_score','financial_health_score','catalyst_timing_score','rs_line_score',
  'rs_line_percentile','eps_growth_yoy','eps_accel_quarters','rev_growth_yoy','rev_accel_quarters',
  'fifty_two_week_high','trend_template_score','target_price_dcf','target_price_dcf_upside_pct',
  'target_price_pe','target_price_pe_upside_pct','fcf_per_share','short_percent_float',
  'short_ratio','market_cape','pct_from_52w_high','pct_from_52w_low','oe_ai_adjustment',
  'target_change_7d_pct','target_change_30d_pct','upgrade_days_14d','downgrade_days_14d','target_revision_bonus',
  'piotroski_bonus','fcf_bonus','dividend_bonus','buyback_bonus','revision_bonus',
  'rr_bonus','sector_bonus','insider_bonus','institutional_bonus','options_bonus',
  'mr_bonus','hf_bonus','days_in_list','profitability_penalty',
  'cerebro_score_adj','hedge_fund_count','inversores_n_compran','inversores_n_venden',
  'hv_30d','atm_iv','iv_ratio','iv_premium_pts',
  'ml_win_probability','ml_score',
  'upside_triangulated_pct','upside_divergence_pts','relative_strength_6m',
  // Tasa base (tasa_base.py). Sin esto llegarían como cadena y `n < 5` compararía texto.
  'tasa_base_n','tasa_base_caida_mediana_pct','tasa_base_caida_peor_pct','tasa_base_arriba_pct',
  'modelos_dispersion_pts',
  // Soportes con fechas (soportes.py) y R:R de la ficha (entry_exit).
  // `rr_operativo` faltaba aquí y tumbaba la página entera en el móvil:
  // llegaba como cadena, `!= null` daba true y `.toFixed` no existe en un
  // string. El tipo decía `number`, el dato era texto.
  'rr_operativo',
  'soporte_nivel','soporte_distancia_pct','soporte_aguanto','soporte_roto','soporte_dias',
  'ai_confidence','ml_confidence','ml_win_prob','magic_formula_rank',
])

const VALUE_BOOLEAN = new Set([
  'buyback_active','earnings_warning','earnings_catalyst','trend_template_pass',
  'eps_accelerating','rev_accelerating','rs_line_at_new_high','short_squeeze_potential',
  'tasa_base_bimodal','fcf_es_caja_libre','value_dobla','value_mantiene',
])

export function parseValueRows(text: string): ValueOpportunity[] {
  return parseCsvRows(text).map(row => {
    const obj: Record<string, unknown> = {}
    for (const [k, v] of Object.entries(row)) {
      if (VALUE_NUMERIC.has(k)) {
        const n = v === '' ? null : Number(v)
        obj[k] = (n !== null && Number.isNaN(n)) ? null : n
      } else if (VALUE_BOOLEAN.has(k)) {
        obj[k] = v.toLowerCase() === 'true'
      } else {
        obj[k] = v === '' ? undefined : v
      }
    }
    return obj as unknown as ValueOpportunity
  })
}

async function fetchValueCsv(filename: string): Promise<{ data: ValueOpportunity[]; count: number; source: string }> {
  const res = await fetch(`${STATIC_DATA_BASE}/${filename}`, { cache: 'no-store' })
  if (!res.ok) throw new Error(`CSV fetch failed: ${res.status}`)
  const data = parseValueRows(await res.text())
  return { data, count: data.length, source: 'github-pages' }
}

export const fetchEUValueOpportunities = async (): Promise<{
  data: { data: ValueOpportunity[]; count: number; source: string }
}> => {
  // Igual que Value US: SOLO la lista que el gate de calidad dio por buena, y
  // cero verificados es una respuesta, no un motivo para buscar en otro sitio.
  //
  // Antes se leía european_value_conviction.csv y, si venía vacío, el escáner
  // sin filtrar. El grado se calcula desde el escáner, no desde lo verificado,
  // así que la pantalla enseñaba 11 empresas que el gate había descartado
  // (NESN, SIKA, SGE...) y escondía 11 que sí había dado por buenas (ASML, AZN,
  // Inditex...). El grado se pega después, donde exista.
  try {
    const base = await fetchValueCsv('european_value_opportunities_filtered.csv')
    try {
      const conv = await fetchValueCsv('european_value_conviction.csv')
      const gradeMap = new Map(conv.data.map(r => [r.ticker, r]))
      base.data = base.data.map(r => {
        const c = gradeMap.get(r.ticker)
        if (!c) return r
        return {
          ...r,
          conviction_grade: c.conviction_grade ?? r.conviction_grade,
          conviction_score: c.conviction_score ?? r.conviction_score,
          conviction_reasons: c.conviction_reasons ?? r.conviction_reasons,
          conviction_positives: c.conviction_positives ?? r.conviction_positives,
          conviction_red_flags: c.conviction_red_flags ?? r.conviction_red_flags,
        }
      })
    } catch { /* sin grados: se enseñan las ideas sin grado */ }
    return { data: base }
  } catch { /* el CSV no se pudo leer: se prueba la API */ }
  const res = await apiClient.get<{ data: ValueOpportunity[]; count: number; source: string }>('/api/eu-value-opportunities')
  return { data: res.data }
}

export const fetchGlobalValueOpportunities = async (): Promise<{
  data: { data: ValueOpportunity[]; count: number; source: string }
}> => {
  try {
    const data = await fetchValueCsv('global_value_opportunities.csv')
    return { data }
  } catch {
    const res = await apiClient.get<{ data: ValueOpportunity[]; count: number; source: string }>('/api/global-value')
    return { data: res.data }
  }
}

const MOMENTUM_NUMERIC = new Set([
  'current_price','momentum_score','vcp_score','proximity_to_52w_high',
  'trend_template_score','target_price_analyst','analyst_upside_pct',
])

export const fetchMomentumOpportunities = async (): Promise<{
  data: { data: MomentumOpportunity[]; count: number; source: string }
}> => {
  // Solo el filtrado, igual que en Value US: el fallback al sin-filtrar
  // convertía un gate fail-closed en una pantalla fail-open. Ver
  // fetchValueOpportunities.
  {
    try {
      const res = await fetch(`${STATIC_DATA_BASE}/momentum_opportunities_filtered.csv`, { cache: 'no-store' })
      if (res.ok) {
        const text = await res.text()
        const rows = parseCsvRows(text)
        {
          const data = rows.map(r => {
            const obj: Record<string, unknown> = {}
            for (const [k, v] of Object.entries(r)) {
              if (MOMENTUM_NUMERIC.has(k)) {
                const n = v === '' ? null : Number(v)
                obj[k] = (n !== null && Number.isNaN(n)) ? null : n
              } else {
                obj[k] = v === '' ? undefined : v
              }
            }
            return obj as unknown as MomentumOpportunity
          })
          return { data: { data, count: data.length, source: 'github-pages' } }
        }
      }
    } catch { /* el CSV no se pudo leer: se prueba la API */ }
  }
  const res = await apiClient.get<{ data: MomentumOpportunity[]; count: number; source: string }>('/api/momentum-opportunities')
  return { data: res.data }
}

export interface PortfolioNewsItem {
  id: string
  ticker: string
  title: string
  source: string
  pub_date: string
  time_ago: string
  url: string
  importance: 'ALTA' | 'MEDIA' | 'BAJA'
}

export interface PortfolioNewsData {
  scan_date: string | null
  scan_time: string | null
  tickers: string[]
  count: number
  alta_count: number
  media_count: number
  new_alerts: number
  items: PortfolioNewsItem[]
}

// Por usuario y con JWT: el estático de GitHub Pages publicaba los tickers de
// la cartera real (hasta el 29-oct-2026)
export const fetchPortfolioNews = () =>
  apiClient.get<PortfolioNewsData>('/api/portfolio-news')

export const fetchSectorRotation = () =>
  apiClient.get<SectorRotationData>('/api/sector-rotation')

export const fetchOptionsFlow = () =>
  apiClient.get('/api/options-flow')

export const fetchUnusualFlow = () =>
  fetchStaticOrApi<unknown>('unusual_flow.json', '/api/unusual-flow')

export const fetchMeanReversion = () =>
  fetchStaticOrApi<{ opportunities?: unknown[]; scan_date?: string }>(
    'mean_reversion_opportunities.json',
    '/api/mean-reversion'
  )

export interface BounceBroadSetup {
  ticker: string
  price: number
  target: number
  stop: number
  target_pct: number
  stop_pct: number
  rr: number
  rsi2: number
  rsi14: number
  atr_pct: number
  vol_ratio: number
  dist_support: number
  drawdown_20d: number
  sma20_distance: number
  above_sma200: boolean
  horizon_days: string
  setup_type: string
}

export interface BounceBroadResponse {
  scan_date: string
  generated_at: string
  universe_size: number
  universe: string
  count: number
  criteria: Record<string, unknown>
  setups: BounceBroadSetup[]
  /** Por qué no hay ninguno, cuando no hay ninguno (bounce_scanner_broad). */
  motivo_vacio?: string
}

export const fetchBounceBroad = () =>
  fetchStaticOrApi<BounceBroadResponse>('bounce_setups_broad.json', '/api/bounce-broad')

// ── Portfolio Strategies (per-position trim/add plan via Groq) ─────────────────

export type StrategyAction = 'HOLD' | 'TRIM' | 'ADD' | 'EXIT' | 'WATCH'

export interface PortfolioStrategy {
  ticker: string
  company?: string
  current_price: number
  avg_price: number
  shares: number
  pl_pct: number | null
  current_action: StrategyAction
  action_reason: string
  trim_at_price: number | null
  trim_pct: number | null
  trim_reason: string | null
  add_at_price: number | null
  add_pct: number | null
  add_reason: string | null
  stop_loss_price: number
  triggers_sell: string[]
  triggers_buy: string[]
  next_check_date: string
  next_check_reason: string
  thesis_short: string
  confidence: number
  signals?: Record<string, unknown>
  _stale_strategy?: boolean
  _stale_reason?: string
}

export interface PortfolioStrategiesResponse {
  generated_at: string
  scan_date: string
  count: number
  strategies: Record<string, PortfolioStrategy>
}

/** SIEMPRE por la API, nunca por el fichero estatico.
 *
 *  `fetchStaticOrApi` prefiere el estatico cuando VITE_CSV_BASE esta definido
 *  — o sea, en produccion — y eso hacia que la app leyera
 *  `tantancansado.github.io/.../portfolio_strategies.json`, que es una URL
 *  ABIERTA. El fichero lleva la cartera real: tickers, numero de acciones,
 *  precio medio y P&L. Comprobado el 11-sep-2026: HTTP 200 para cualquiera,
 *  mas 33 copias historicas en docs/history con seis semanas de posiciones.
 *
 *  `/api/portfolio-strategies` exige JWT y devuelve el artefacto por-usuario
 *  de Supabase (ver _get_user_artifact_for_request en ticker_api.py), que es
 *  donde este dato debe vivir. */
export const fetchPortfolioStrategies = () =>
  apiClient.get<PortfolioStrategiesResponse>('/api/portfolio-strategies')

// ── Refresh on-demand (POST) — recomputa todos los artifacts del user ──────
export interface PortfolioRefreshResponse {
  user_id: string
  count_positions: number
  elapsed_seconds: number
  summary: {
    portfolio_strategies?: { count?: number; generated_at?: string; error?: string }
    earnings_theses?: { status?: string; error?: string }
    earnings_options?: { status?: string; error?: string }
  }
}

/**
 * Recomputa los artifacts del user (strategies, earnings theses, earnings
 * options) en función de las posiciones actuales en Supabase.
 *
 * Tarda 30-90s. Idempotente. Usa Groq (puede caer en rate-limit fuera del
 * pipeline diario; en ese caso preserva la última versión válida).
 *
 * Uso típico: tras editar/añadir/quitar una posición, llamar a esta función
 * para que la pestaña Estrategias refleje la cartera nueva sin esperar al
 * pipeline diario.
 */
export const refreshUserArtifacts = async (): Promise<PortfolioRefreshResponse> => {
  const res = await apiClient.post<PortfolioRefreshResponse>('/api/portfolio/refresh')
  return res.data
}

export const fetchOwnerEarningsBatch = (targetReturn = 15) =>
  fetchStaticOrApi<unknown>(
    'owner_earnings_batch.json',
    `/api/owner-earnings-batch?target_return=${targetReturn / 100}`,
  )

// Validador IA del modelo Owner Earnings (owner_earnings_validator.py):
// dict keyed por ticker con data_quality, thesis_verdict, reasoning, confidence.
export interface OeAiValidation {
  data_quality?: string
  thesis_verdict?: string
  reasoning?: string
  confidence?: number
  score_adjustment?: number
  oe_ai_verdict?: string
}

export const fetchOwnerEarningsAiValidated = () =>
  fetchStaticOrApi<{ results?: Record<string, OeAiValidation> }>(
    'owner_earnings_ai_validated.json',
    '/api/owner-earnings-ai',
  )

// ── Smart Money por ticker (13F fondos famosos + insiders OpenInsider) ────────

export interface HedgeFundHolding {
  fund: string
  filing_date: string
  ticker: string
  name?: string
  value_usd?: number
  shares?: number
  portfolio_pct?: number
}

export const fetchHedgeFundHoldings = async (): Promise<HedgeFundHolding[]> => {
  const csvBase = import.meta.env.VITE_CSV_BASE as string | undefined
  if (csvBase) {
    const res = await apiClient.get<string>(`${csvBase}/hedge_fund_holdings.csv`, {
      transformResponse: [(d) => d],
    })
    return parseCsvRows(res.data).map(r => ({
      fund: r.fund,
      filing_date: r.filing_date,
      ticker: r.ticker,
      name: r.name || undefined,
      value_usd: r.value_usd ? Number(r.value_usd) : undefined,
      shares: r.shares ? Number(r.shares) : undefined,
      portfolio_pct: r.portfolio_pct ? Number(r.portfolio_pct) : undefined,
    }))
  }
  const res = await apiClient.get<{ data: HedgeFundHolding[] }>('/api/hedge-fund-holdings')
  return res.data.data
}

export interface InsiderTxn {
  date: string
  company?: string
  insider?: string
  type: string
  price?: number
  qty?: number
}

export interface InsiderIndexEntry {
  total: number
  purchases: number
  sales: number
  transactions: InsiderTxn[]
}

export const fetchInsiderIndex = () =>
  fetchStaticOrApi<Record<string, InsiderIndexEntry>>('insider_index.json', '/api/insider-index')

// ── Mean Reversion — estado de posiciones recientes fuera del escaneo ────────
// (mean_reversion_recent.py): un "Oversold Bounce" sale del escaneo del día en
// cuanto el RSI deja la sobreventa, pero si ya estabas dentro sigue siendo
// relevante saber si está en ventana (1-3 días), la ventana expiró, o llegó a
// target/stop. Vive en Mean Reversion, no en Thesis Drift (eso es solo VALUE).
export type MeanReversionRecentStatus = 'EN_VENTANA' | 'VENTANA_EXPIRADA' | 'OBJETIVO_ALCANZADO' | 'STOP_ALCANZADO'

export interface MeanReversionRecentEntry {
  ticker: string
  company_name?: string
  strategy: string
  quality?: string
  signal_date: string
  days_since_signal: number
  window_days: number
  entry_zone?: string
  target: number | null
  stop_loss: number | null
  rsi_at_signal: number | null
  current_price: number | null
  status: MeanReversionRecentStatus
  ai_note: string | null
}

export const fetchMeanReversionRecent = () =>
  fetchStaticOrApi<{ generated_at: string; tickers: Record<string, MeanReversionRecentEntry> }>(
    'mean_reversion_recent.json',
    '/api/mean-reversion-recent',
  )

export interface BounceCatalystFlag {
  motivo: string
  fuentes: string[]
  checked_at: string
  /** Se guardan también los LIMPIO, no solo los PELIGRO: sin eso, «sin flag»
      significaba a la vez «comprobado y limpio» y «nunca comprobado». Ausente
      en flags escritos antes del 16-sep-2026, que se tratan como PELIGRO por
      compatibilidad — era lo único que se guardaba entonces. */
  veredicto?: 'PELIGRO' | 'LIMPIO'
}

export const fetchBounceCatalystFlags = () =>
  fetchStaticOrApi<{ generated_at: string | null; flags: Record<string, BounceCatalystFlag> }>(
    'bounce_catalyst_flags.json',
    '/api/bounce-catalyst-flags',
  )

export const fetchRecurringInsiders = () =>
  apiClient.get<{ data: InsiderData[]; count: number; source: string }>('/api/recurring-insiders')

export const fetchPortfolioTracker = () =>
  apiClient.get<PortfolioSummary>('/api/portfolio-tracker')

export const fetchPortfolioSignals = () =>
  apiClient.get<{ data: Record<string, unknown>[] }>('/api/portfolio-tracker/signals')

/** Métricas de un bucket de calibración, al horizonte que indique
 *  `CalibrationData.horizon`. Antes venían con el sufijo `_14d` en el nombre:
 *  el horizonte estaba clavado en la clave, así que la pantalla lo rotulaba a
 *  ciegas y seguía diciendo "14d" aunque el dato cambiara debajo. */
export interface CalibrationStats {
  count: number
  win_rate: number
  ci_low?: number | null
  ci_high?: number | null
  avg_return: number
  median_return: number
}
export interface CalibrationBucket extends CalibrationStats { range: string }
export interface CalibrationRegime extends CalibrationStats { regime: string }
export interface CalibrationSector extends CalibrationStats { sector: string }
export interface CalibrationData {
  score_buckets: CalibrationBucket[]
  regime_analysis: CalibrationRegime[]
  sector_calibration: CalibrationSector[]
  fcf_yield_buckets: CalibrationBucket[]
  total_completed: number
  /** '90d', '180d'… — a qué horizonte está medido todo lo anterior. */
  horizon?: string
  /** Qué población es (solo US, si incluye el periodo contaminado…). */
  poblacion?: string
  /** Fechas de emisión de las señales de la muestra. A 180d solo tienen dato
   *  las más viejas, así que este rango puede ser una ventana de pocos días
   *  aunque n sea grande — y eso invalida leer la curva como una tendencia. */
  muestra_desde?: string | null
  muestra_hasta?: string | null
  generated_at: string
}
export const fetchCalibration = () =>
  apiClient.get<CalibrationData>('/api/portfolio-tracker/calibration')

/**
 * Los horizontes ya no viajan en el nombre del campo.
 *
 * Eran `win_rate_14d` / `win_rate_30d` fijos, y esta app no va del corto
 * plazo: a 14 días una tesis VALUE no ha hecho nada todavía. Ahora el backend
 * manda el plazo en `horizonte` (90d por defecto, 30d para las estrategias que
 * SÍ son de corto plazo por diseño — rebotes técnicos) y la interfaz lo
 * rotula. Ver horizontes.py.
 */
export interface TimeseriesRow {
  label: string
  signals: number
  horizonte: string
  horizonte_2: string
  win_rate: number | null
  win_rate_2: number | null
  avg_return: number | null
  avg_return_2: number | null
  value_us?: number
  value_eu?: number
  momentum?: number
}
export interface StrategyRow {
  strategy: string
  signals: number
  /** Un rebote técnico se mide en semanas; una tesis VALUE, en trimestres. */
  corto_plazo: boolean
  horizonte: string
  horizonte_2: string
  win_rate: number | null
  win_rate_2: number | null
  /** Intervalo de Wilson al 95%. Sin él, un 100% con 18 señales y un 42% con
   *  801 se leen igual de sólidos, y el primero es ruido. */
  ci_low: number | null
  ci_high: number | null
  ci_low_2: number | null
  ci_high_2: number | null
  muestra: number
  muestra_2: number
  avg_return: number | null
  avg_return_2: number | null
  avg_drawdown: number
  /** Qué mide win_rate/avg_return: la EMPRESA ('subyacente') o la posición
   *  real ('contrato'). Solo LEAPS es 'contrato' — con apalancamiento ~2,5x
   *  una call no gana lo mismo que la acción, y menos aún pierde lo mismo. */
  basis?: 'subyacente' | 'contrato'
}
export interface TimeseriesData {
  by_week: TimeseriesRow[]
  by_month: TimeseriesRow[]
  by_quarter: TimeseriesRow[]
  by_weekday: TimeseriesRow[]
  by_strategy: StrategyRow[]
  total_completed: number
  date_range: { from: string; to: string }
}
export const fetchTimeseries = () =>
  apiClient.get<TimeseriesData>('/api/portfolio-tracker/timeseries')

export interface BreadthData {
  total: number
  trend_pass?: number; trend_pass_pct?: number
  rs_at_high?: number; rs_at_high_pct?: number
  positive_upside?: number; positive_upside_pct?: number
  earnings_warnings?: number
}
export const fetchMarketBreadth = () =>
  apiClient.get<{ us: BreadthData; eu: BreadthData }>('/api/market-breadth')

// ── Cerebro AI agent ─────────────────────────────────────────────────────────
export interface CerebroTier {
  label: string
  horizonte?: string
  win_rate: number
  avg_return: number
  n: number
  vs_baseline_wr: number
  vs_baseline_ret: number
}
export interface CerebroInsights {
  generated_at: string
  total_analyzed: number
  /** Población sobre la que se minan los patrones. Mezclar US con EU invertía
   *  la conclusión por composición de muestra — ver cerebro.mine_patterns. */
  poblacion?: string
  baseline_win_rate: number
  baseline_avg_return: number
  score_tiers: CerebroTier[]
  market_regimes: CerebroTier[]
  sectors: CerebroTier[]
  fcf_tiers: CerebroTier[]
  best_combos: CerebroTier[]
  period_stats: Record<string, { win_rate: number | null; avg_return: number; n: number }>
  narrative: string | null
}
export interface CerebroSignal {
  ticker: string
  company_name: string
  sector: string
  strategies: string[]
  strategy_count: number
  convergence_score: number
  value_score: number | null
  conviction_grade: string
  analyst_upside_pct: number | null
  fcf_yield_pct: number | null
  current_price: number | null
  analysis: string | null
}
export interface CerebroAlert {
  ticker: string
  type: string
  severity: 'HIGH' | 'MEDIUM' | 'LOW'
  title: string
  message: string
  date: string
  data?: Record<string, unknown>
}
export interface CerebroCalibration {
  generated_at: string
  recommendations: Array<{ type: string; factor: string; insight: string; n: number }>
  narrative: string | null
  total_recommendations: number
}

export interface EntrySignal {
  ticker: string
  company_name: string
  region: string
  sector: string
  value_score: number
  conviction_grade: string
  current_price: number | null
  analyst_upside_pct: number | null
  fcf_yield_pct: number | null
  risk_reward_ratio: number | null
  days_in_value: number
  streak_days: number
  entry_score: number
  signal: 'STRONG_BUY' | 'BUY' | 'MONITOR' | 'WAIT'
  signals_fired: string[]
  signals_pts: Array<{ name: string; pts: number }>
  signals_missing: string[]
  rsi: number | null
  earnings_warning: boolean
  days_to_earnings: number | null
}

export const fetchCerebroInsights    = () => apiClient.get<CerebroInsights>('/api/cerebro/insights')
export const fetchCerebroConvergence = () => apiClient.get<{ generated_at: string; total_convergences: number; triple_or_more: number; convergences: CerebroSignal[] }>('/api/cerebro/convergence')
export const fetchCerebroAlerts      = () => apiClient.get<{ generated_at: string; total: number; high_count: number; alerts: CerebroAlert[] }>('/api/cerebro/alerts')
export const fetchCerebroCalibration = () => apiClient.get<CerebroCalibration>('/api/cerebro/calibration')
export const fetchCerebroEntrySignals = () => apiClient.get<{ generated_at: string; total: number; strong_buy: number; buy: number; monitor: number; wait: number; narrative: string | null; signals: EntrySignal[] }>('/api/cerebro/entry-signals')

export interface ExitSignal {
  ticker: string
  severity: 'HIGH' | 'MEDIUM' | 'LOW'
  entry_score: number
  current_score: number | null
  signal_date: string | null
  reasons: string[]
}
export const fetchCerebroExitSignals = () => apiClient.get<{ generated_at: string; total: number; high_count: number; narrative: string | null; exits: ExitSignal[] }>('/api/cerebro/exit-signals')

export interface ValueTrap {
  ticker: string
  company_name: string
  severity: 'HIGH' | 'MEDIUM'
  trap_score: number
  value_score: number
  flags: string[]
  piotroski: number | null
  fcf_yield_pct: number | null
  fundamental_score: number | null
}
export const fetchCerebroValueTraps = () => apiClient.get<{ generated_at: string; total: number; high_count: number; narrative: string | null; traps: ValueTrap[] }>('/api/cerebro/value-traps')

export interface SmartMoneySignal {
  ticker: string
  company_name: string
  sector: string
  value_score: number | null
  n_hedge_funds: number
  hedge_funds: string[]
  n_insiders: number
  insider_purchases: number
  convergence_score: number
  in_value: boolean
}
export const fetchCerebroSmartMoney = () => apiClient.get<{ generated_at: string; total: number; narrative: string | null; signals: SmartMoneySignal[] }>('/api/cerebro/smart-money')

export interface InsiderCluster {
  sector: string
  ticker_count: number
  tickers: string[]
  total_purchases: number
  total_insiders: number
  cluster_score: number
  signal: 'STRONG' | 'MODERATE'
}
export const fetchCerebroInsiderClusters = () => apiClient.get<{ generated_at: string; total: number; narrative: string | null; clusters: InsiderCluster[] }>('/api/cerebro/insider-clusters')

export interface DividendSafety {
  ticker: string
  company_name: string
  div_yield: number
  payout_ratio: number | null
  fcf_yield_pct: number | null
  interest_coverage: number | null
  safety_score: number
  rating: 'AT_RISK' | 'WATCH' | 'SAFE'
  risk_flags: string[]
  value_score: number
}
export const fetchCerebroDividendSafety = () => apiClient.get<{ generated_at: string; total: number; at_risk: number; narrative: string | null; dividends: DividendSafety[] }>('/api/cerebro/dividend-safety')

export interface PiotroskiCandidate {
  ticker: string
  company_name: string
  piotroski_current: number
  piotroski_prev: number | null
  delta: number
  trend: 'IMPROVING' | 'SLIGHT_UP' | 'STABLE' | 'SLIGHT_DOWN' | 'DETERIORATING'
  signal: 'STRONG' | 'NEUTRAL' | 'WEAK'
  value_score: number
}
export const fetchCerebroPiotroski = () => apiClient.get<{ generated_at: string; total: number; improving: number; narrative: string | null; candidates: PiotroskiCandidate[] }>('/api/cerebro/piotroski')

export interface StressRisk {
  type: string
  severity: 'HIGH' | 'MEDIUM' | 'LOW'
  message: string
  detail: Record<string, unknown>
}
export const fetchCerebroStressTest = () => apiClient.get<{ generated_at: string; total_positions: number; risks: StressRisk[]; narrative: string | null; sector_breakdown: Array<{ sector: string; count: number; pct: number }>; region_breakdown: Record<string, number> }>('/api/cerebro/stress-test')

export interface CerebroBriefing {
  generated_at: string
  regime: string
  narrative: string
  sections: {
    regime: string
    strong_buy_count: number
    buy_count: number
    top_entries: [string, number][]
    top_convergences: [string, number][]
    high_alerts: [string, string][]
    traps_warning: [string, number][]
    exit_warnings: [string, string][]
    smart_money: [string, number, number?][]  // [ticker, n_hedge_funds, n_insiders?]
    macro_stress: Array<{ market: string; score: number; regime: string; exposed: string[] }>
  }
}
export const fetchCerebroBriefing = () => apiClient.get<CerebroBriefing>('/api/cerebro/briefing')

export interface ShortSqueezeSetup {
  ticker: string
  company_name: string
  sector: string
  severity: 'HIGH' | 'MEDIUM'
  squeeze_score: number
  short_pct_float: number
  piotroski: number | null
  value_score: number
  insider_buying: boolean
  hf_present: boolean
  flags: string[]
}
export const fetchCerebroShortSqueeze = () => apiClient.get<{ generated_at: string; total: number; high_count: number; narrative: string | null; setups: ShortSqueezeSetup[] }>('/api/cerebro/short-squeeze')

export interface QualityDecay {
  ticker: string
  company_name: string
  severity: 'HIGH' | 'MEDIUM'
  decay_score: number
  value_score: number
  snapshot_date: string
  roe_prev: number | null
  roe_curr: number | null
  margin_prev: number | null
  margin_curr: number | null
  fcf_prev: number | null
  fcf_curr: number | null
  flags: string[]
}
export const fetchCerebroQualityDecay = () => apiClient.get<{ generated_at: string; total: number; high_count: number; narrative: string | null; decays: QualityDecay[] }>('/api/cerebro/quality-decay')

export interface SectorStandout {
  ticker: string
  company_name: string
  sector: string
  label: 'BEST_IN_SECTOR' | 'PRICEY_VS_PEERS'
  fcf_yield_pct: number
  fcf_rank: number
  fcf_rank_of: number
  value_score: number
  analyst_upside_pct: number | null
  sector_avg_fcf: number | null
  peers_in_sector: number
}
export interface SectorSummary {
  sector: string
  count: number
  avg_value_score: number
  avg_fcf_yield: number | null
  rerate_potential: boolean
  tickers: string[]
}
export const fetchCerebroSectorRV = () => apiClient.get<{ generated_at: string; total: number; rerate_sectors: number; narrative: string | null; standouts: SectorStandout[]; sector_summary: SectorSummary[] }>('/api/cerebro/sector-rv')

// ── Thesis Drift ──────────────────────────────────────────────────────────────
export interface ThesisDrift {
  ticker: string
  company_name: string
  sector: string
  severity: 'HIGH' | 'MEDIUM' | 'LOW'
  drift_score: number
  days_tracked: number
  baseline_date: string
  value_score_now: number
  value_score_prev: number
  drift_flags: string[]
  improvements: string[]
}
export const fetchCerebroThesisDrift = () =>
  apiClient.get<{ generated_at: string; total: number; high_count: number; drifts: ThesisDrift[] }>('/api/cerebro/thesis-drift')

export interface OptionsQualitySignal {
  ticker: string
  company_name: string
  tier: 'TIER1' | 'TIER2' | 'TIER3'
  quality_score: number
  signal_type: string
  premium_usd: number
  volume: number
  oi: number
  vol_oi_ratio: number
  flags: string[]
}
export const fetchCerebroOptionsQuality = () =>
  apiClient.get<{ generated_at: string; tier1: number; tier2: number; tier3: number; noise_filtered: number; actionable: OptionsQualitySignal[] }>('/api/cerebro/options-quality')

export interface EarningsRevision {
  ticker: string
  company_name: string
  direction: 'STRONG_UP' | 'UP' | 'DOWN' | 'STRONG_DOWN'
  eps_prev: number
  eps_curr: number
  eps_chg_pct: number
  rev_chg_pct: number
  analysts_delta: number
  score_adj: number
  flags: string[]
}
export const fetchCerebroEarningsRevisions = () =>
  apiClient.get<{ generated_at: string; total: number; upgrades: number; downgrades: number; revisions: EarningsRevision[]; note?: string }>('/api/cerebro/earnings-revisions')

// ── Cerebro Daily Action Plan ─────────────────────────────────────────────────
export interface MacroPlay {
  instrument: string
  direction?: string
  thesis: string
  historical: string
  risk: string
  timeframe: string
  score: number
  eu_alternative?: {
    ticker: string | null
    name: string
    exchange: string | null
    available: string
  }
}

export interface DailyPlanAction {
  prioridad: number
  accion: string
  instrumento: string
  razon: string
  catalizador: string
  size_hint: string
  invalidacion: string
}

export interface DailyPlanEvitar {
  ticker: string
  razon: string
}

export interface AgendaEvent {
  fecha: string
  evento: string
  impacto: 'ALTO' | 'MEDIO' | 'BAJO'
  accion_sugerida?: string
}

export interface ValueEnEntorno {
  ticker: string
  score: number
  sector: string
  fcf_yield_pct?: number
  grade?: string
}

export interface DailyPlan {
  generated_at: string
  macro_regime: string
  composite_score: number
  sesgo: string
  confianza: number
  situacion: string
  narrativa: string
  acciones_inmediatas: DailyPlanAction[]
  macro_plays: MacroPlay[]
  macro_plays_commentary?: string
  value_en_entorno: ValueEnEntorno[]
  value_en_entorno_razon?: string
  evitar: DailyPlanEvitar[]
  agenda_semana: AgendaEvent[]
  frase_del_dia?: string
  mensaje_telegram?: string
  ai_powered: boolean
}

export async function fetchCerebroDailyPlan() {
  return apiClient.get<DailyPlan>('/api/cerebro/daily-plan')
}

export interface LivePrice {
  symbol: string
  label: string
  kind: string
  current: number | null
  prev_close: number | null
  change_pct: number | null
}

export interface LivePricesData {
  prices: Record<string, LivePrice>
  market_open: boolean
  fetched_at: string
}

export async function fetchLivePrices() {
  return apiClient.get<LivePricesData>('/api/live-prices')
}

export const fetchMarketRegime = () =>
  apiClient.get<MarketRegime>('/api/market-regime')

export const fetchMacroRadar = () =>
  apiClient.get('/api/macro-radar')

export const fetchMacroCountries = () =>
  apiClient.get('/api/macro-countries')

export const fetchMacroRadarHistory = () =>
  apiClient.get<{ history: Array<{ date: string; composite_score: number; composite_pct: number; regime: string; regime_color: string }> }>('/api/macro-radar/history')

export interface MacroStressSignal {
  label: string
  weight: number
  direction?: string
  value: number | null
  percentile: number | null
  z: number | null
  score: number | null
  contribution: number | null
  history_ready: boolean
  meta?: Record<string, unknown>
}

export interface MacroStressAnalogue {
  date: string
  name: string
  event?: string | null
  score: number
  similarity: number
  shared_signals: string[]
  forward_30d_return: number | null
  forward_60d_return: number | null
  forward_90d_return: number | null
}

export interface MacroStressChartPoint {
  date: string
  price: number
  stress_score: number | null
}

export interface MacroStressMarket {
  market_id: string
  label: string
  category?: string
  primary_ticker?: string
  stress_score: number | null
  band: 'green' | 'amber' | 'red' | 'unknown' | string
  regime: string
  signals_used?: number
  coverage_pct?: number
  narrative?: string
  history_ready?: boolean
  history_note?: string
  top_contributors?: Array<{ key: string; label: string; score: number | null; contribution: number | null }>
  signals: Record<string, MacroStressSignal>
  chart_series?: MacroStressChartPoint[]
  equity_exposure?: { beneficiaries?: string[]; losers?: string[] }
  historical_analogues?: MacroStressAnalogue[]
}

export interface MacroStressResponse {
  generated_at: string
  framework?: string
  summary?: {
    markets_total: number
    markets_red: number
    top_market?: string | null
    top_stress_score?: number | null
  }
  markets: Record<string, MacroStressMarket>
}

export const fetchMacroStress = () =>
  apiClient.get<MacroStressResponse>('/api/macro-stress')

export interface PipelineStatus {
  last_run: string    // ISO UTC e.g. "2026-04-03T07:45:00Z"
  run_date: string    // YYYY-MM-DD
  status: string
  run_id?: string
}

export interface ModuleHealth {
  /** `incompleto` = el fichero está fresco pero un paso de su cadena no llegó
   *  a correr, así que le falta contenido. No es lo mismo que `stale` (el dato
   *  es viejo) ni que `empty` (hay pocas filas): aquí hay filas de hoy con
   *  columnas vacías. El 17-sep-2026 fallaron nueve pasos del pipeline y la app
   *  decía «20/20 módulos OK» porque solo se miraba la fecha del fichero. */
  status: 'ok' | 'stale' | 'missing' | 'empty' | 'incompleto'
  date: string | null
  days_ago?: number
  rows?: number
  /** Columna que tiene que venir poblada para que el módulo cuente como OK. */
  columna_requerida?: string
  columna_poblada?: boolean | null
}

export interface PipelineHealth {
  generated_at: string        // ISO UTC
  pipeline_date: string       // YYYY-MM-DD
  ok_count: number
  total: number
  modules: Record<string, ModuleHealth>
}

const _csvBase = () => (import.meta.env.VITE_CSV_BASE as string | undefined) || ''

export const fetchPipelineStatus = async (): Promise<PipelineStatus | null> => {
  try {
    const res = await fetch(`${_csvBase()}/pipeline_status.json`, { cache: 'no-store' })
    if (!res.ok) return null
    return await res.json() as PipelineStatus
  } catch {
    return null
  }
}

export const fetchPipelineHealth = async (): Promise<PipelineHealth | null> => {
  try {
    const res = await fetch(`${_csvBase()}/pipeline_health.json`, { cache: 'no-store' })
    if (!res.ok) return null
    return await res.json() as PipelineHealth
  } catch {
    return null
  }
}

/** ¿Los datos que ves se generaron con el modelo de ahora?
 *
 * El pipeline corre de madrugada y los arreglos entran durante el día. Entre
 * una cosa y otra la app sirve números calculados con el código de antes, y
 * un número viejo se lee igual que uno nuevo. `frescura_modelos.py` compara
 * la fecha del dato con la del último commit del módulo que lo produce. */
export interface FrescuraModelo {
  etiqueta: string
  fichero: string
  datos_del: string | null
  /** null = no se pudo determinar (≠ está al día) */
  desfasado: boolean | null
  modulos_mas_nuevos: { modulo: string; cambiado_el: string }[]
}

export interface Frescura {
  generated_at: string
  hay_desfase: boolean
  desfasados: string[]
  modelos: Record<string, FrescuraModelo>
}

export const fetchFrescura = async (): Promise<Frescura | null> => {
  try {
    const res = await fetch(`${_csvBase()}/frescura_modelos.json`, { cache: 'no-store' })
    if (!res.ok) return null
    return await res.json() as Frescura
  } catch {
    return null
  }
}

export const fetchDailyBriefing = () =>
  apiClient.get<{ narrative: string | null; date: string | null; macro_regime?: string; picks_count?: number; top_picks?: unknown[] }>('/api/daily-briefing')

export const fetchInsidersInsight = () =>
  apiClient.get<{ narrative: string | null; date: string | null; total_tickers?: number }>('/api/insiders-insight')

export const fetchValueEUInsight = () =>
  apiClient.get<{ narrative: string | null; date: string | null; macro_regime?: string; picks_count?: number }>('/api/value-eu-insight')

export const fetchPortfolioInsight = () =>
  apiClient.get<{ narrative: string | null; date: string | null; total_signals?: number; win_rate_7d?: number }>('/api/portfolio-insight')

/** Cuánto se ha movido la acción tras sus últimos informes (cierre a cierre). */
export interface ReaccionResultados {
  n: number
  subio: number
  mediana_abs_pct: number
  peor_pct: number
  mejor_pct: number
}

export interface EarningsEntry {
  ticker: string
  company: string
  sector: string
  earnings_date: string
  days_to_earnings: number | null
  earnings_warning: boolean
  earnings_catalyst: boolean
  fundamental_score: number | null
  current_price: number | null
  analyst_upside_pct: number | null
  analyst_count?: number | null
  analyst_recommendation?: string | null
  analyst_revision_momentum?: number | null
  earnings_quality_score?: number | null
  eps_growth_yoy?: number | null
  eps_accelerating?: boolean | null
  consensus_eps?: number | null
  consensus_revenue_millions?: number | null
  beat_rate_last_4q?: number | null
  avg_surprise_pct_last_4q?: number | null
  history_quarters?: number | null
  beat_probability?: number | null
  beat_confidence?: number | null
  beat_drivers?: string[]
  implied_move_pct?: number | null
  earnings_reaction?: ReaccionResultados | null
  is_portfolio?: boolean
  portfolio_only_fetch?: boolean
}

export const fetchEarningsCalendar = () =>
  apiClient.get<{ earnings: EarningsEntry[]; total: number; as_of: string }>('/api/earnings-calendar')

export interface AnalystRevision {
  ticker: string
  target_mean: number | null
  reco_mean: number | null
  analyst_count: number | null
  snapshots: number | null
  target_change_1d_pct: number | null
  target_change_7d_pct: number | null
  target_change_30d_pct: number | null
  reco_change_1d: number | null
  reco_change_7d: number | null
  reco_change_30d: number | null
  analyst_count_change_1d: number | null
  analyst_count_change_7d: number | null
  analyst_count_change_30d: number | null
  upgrade_days_14d: number | null
  downgrade_days_14d: number | null
}

export const fetchAnalystRevisions = () =>
  apiClient.get<{ revisions: AnalystRevision[]; total: number; as_of: string | null }>('/api/analyst-revisions')

export interface AnalystRevisionHistory {
  date: string
  target_mean: number | null
  reco_mean: number | null
  analyst_count: number | null
}

export const fetchAnalystRevisionsTicker = (ticker: string) =>
  apiClient.get<{ ticker: string; history: AnalystRevisionHistory[]; latest: AnalystRevision | null }>(`/api/analyst-revisions/${ticker}`)

// ── Entry Verdicts ───────────────────────────────────────────────────────
export type EntryVerdictKind = 'ENTRY' | 'WAIT' | 'AVOID' | 'NEUTRAL'

export interface EntryVerdict {
  ticker: string
  origin: string | null
  verdict: EntryVerdictKind
  confidence: number | null
  reasons: string | null
  blockers: string | null
  trigger: string | null
  source: 'rules' | 'ai' | null
}

export const fetchEntryVerdicts = () =>
  apiClient.get<{ verdicts: EntryVerdict[]; total: number; as_of: string | null }>('/api/entry-verdicts')

export const fetchEntryVerdictTicker = (ticker: string) =>
  apiClient.get<EntryVerdict & { ticker: string }>(`/api/entry-verdicts/${ticker}`)

export type EarningsThesisVerdict = 'HOLD' | 'REDUCE' | 'EXIT_BEFORE' | 'ADD_AFTER' | 'HOLD_THROUGH'

export interface EarningsThesis {
  ticker: string
  company_name?: string | null
  sector?: string | null
  earnings_date: string
  days_to_earnings: number
  current_price: number | null
  fifty_two_week_high?: number | null
  fifty_two_week_low?: number | null
  avg_price?: number | null
  shares?: number | null
  unrealized_pct?: number | null
  verdict: EarningsThesisVerdict
  sentiment_tone?: 'BULLISH' | 'NEUTRAL' | 'BEARISH' | null
  recent_headlines?: string[]
  implied_move_pct: number | null
  earnings_reaction?: ReaccionResultados | null
  expected_eps: number | null
  expected_revenue_millions: number | null
  beat_rate_last_4q: number | null
  key_risks: string[]
  key_catalysts: string[]
  thesis_summary: string
  confidence: number
  earnings_history?: Array<{
    period: string
    eps_estimate: number | null
    eps_actual: number | null
    surprise_pct: number | null
    beat: boolean | null
  }>
}

// Solo por la API con JWT: las tesis son de la cartera real y no se publican
export const fetchEarningsThesis = async (ticker: string): Promise<EarningsThesis | null> => {
  try {
    const res = await apiClient.get<{ ticker: string; thesis: EarningsThesis }>(`/api/earnings-thesis/${ticker.toUpperCase()}`)
    return res.data?.thesis ?? null
  } catch {
    return null
  }
}

export interface EconEvent {
  date: string
  event: string
  type: 'FED' | 'CPI' | 'PCE' | 'JOBS' | 'EARNINGS'
  impact: 'HIGH' | 'MEDIUM'
  description: string
}

export const fetchEconomicCalendar = () =>
  apiClient.get<{ events: EconEvent[]; total: number }>('/api/economic-calendar')

export interface CatalystEvent {
  id: string
  category: 'MACRO' | 'EARNINGS' | 'FDA' | 'OPTIONS_EXPIRY' | 'DIVIDEND'
  type: string
  date: string
  days_away: number
  title: string
  description: string
  impact: 'HIGH' | 'MEDIUM' | 'LOW'
  direction_bias: 'BULLISH' | 'BEARISH' | 'VOLATILE' | 'UNKNOWN'
  avg_move_pct: number | null
  affected_tickers: string[]
  bullish_sectors: string[]
  bearish_sectors: string[]
  source: string
  ticker: string | null
  company: string | null
  sector?: string
  current_price?: number | null
  market_cap?: number | null
  eps_estimate?: number | null
  earnings_history?: {
    beat_count: number
    miss_count: number
    total_quarters: number
    avg_surprise_pct: number
    beat_rate: number
    last_quarters: Array<{ date: string; eps_est: number; eps_act: number; surprise_pct: number; beat: boolean }>
  }
  earnings_warning?: boolean
  dividend_yield?: number
  dividend_rate?: number
  url?: string
}

export interface CatalystData {
  generated_at: string
  scan_date: string
  horizon_days: number
  total_events: number
  by_category: Record<string, number>
  events: CatalystEvent[]
}

export const fetchCatalysts = () =>
  apiClient.get<CatalystData>('/api/catalysts')

export interface DividendTrapEntry {
  ticker: string
  company: string
  sector: string
  current_price: number | null
  dividend_yield: number | null
  payout_ratio: number | null
  fcf_yield: number | null
  fundamental_score: number | null
  trap_score: number
  risk_level: 'HIGH' | 'MEDIUM' | 'LOW'
  reasons: string[]
}

export interface DividendTrapsData {
  date: string
  total_scanned: number
  traps_high: number
  traps_medium: number
  safe_count: number
  traps: DividendTrapEntry[]
  safe_dividends: DividendTrapEntry[]
}

export const fetchDividendTraps = () =>
  apiClient.get<DividendTrapsData>('/api/dividend-traps')

export interface DividendCalendarEvent {
  ticker: string
  company: string
  sector: string
  ex_dividend_date: string
  payment_date: string | null
  days_to_exdiv: number
  dividend_per_share: number | null
  current_price: number | null
  capture_yield_pct: number | null
  dividend_yield_annual: number | null
  fundamental_score: number | null
  value_score: number | null
  conviction_grade: string
  ai_verdict: string
  ai_confidence: string
  source: 'value_filtered'
}

export interface DividendCalendarData {
  events: DividendCalendarEvent[]
  total: number
  tickers_scanned: number
  as_of: string
}

export const fetchDividendCalendar = () =>
  apiClient.get<DividendCalendarData>('/api/dividend-calendar')

export interface CorrelationData {
  tickers: string[]
  matrix: Record<string, number>[]
  days: number
  as_of: string
}

export const fetchCorrelationMatrix = () =>
  apiClient.get<CorrelationData>('/api/correlation-matrix')

// Theses are served as a static JSON from GitHub Pages (always fresh from pipeline)
let _thesesCache: Record<string, unknown> | null = null
let _thesesCachePromise: Promise<Record<string, unknown>> | null = null

const _loadTheses = (): Promise<Record<string, unknown>> => {
  if (_thesesCache) return Promise.resolve(_thesesCache)
  if (_thesesCachePromise) return _thesesCachePromise
  const csvBase = (import.meta.env.VITE_CSV_BASE as string | undefined) || ''
  _thesesCachePromise = fetch(`${csvBase}/theses.json`, { cache: 'default' })
    .then(r => r.ok ? r.json() : {})
    .then(data => { _thesesCache = data; _thesesCachePromise = null; return data })
    .catch(() => { _thesesCachePromise = null; return {} })
  return _thesesCachePromise
}

/**
 * Texto de una tesis, o null si no hay ninguno utilizable.
 *
 * Las tres páginas que enseñan tesis hacían lo mismo por su cuenta:
 *
 *     t.thesis_narrative || t.overview || JSON.stringify(t)
 *
 * y `overview` es un DICCIONARIO de métricas (score, precio, sector), sin una
 * sola frase dentro. Cuando faltaba la narrativa, ese objeto se pasaba tal cual
 * a ThesisBody, que hace `.replace()` sobre él y reventaba la página entera con
 * "n.replace is not a function". Nunca fue un respaldo válido: es metadato.
 *
 * Devolver null deja que cada página use SU propio respaldo — el de Value US
 * arma un texto con el razonamiento de la IA y las razones de convicción, que
 * sí es algo que leer.
 */
function textoDeTesis(t: unknown): string | null {
  if (typeof t === 'string') return t.trim() || null
  if (t && typeof t === 'object') {
    const n = (t as Record<string, unknown>).thesis_narrative
    if (typeof n === 'string' && n.trim()) return n
  }
  return null
}

export const fetchThesis = async (ticker: string): Promise<{ data: { ticker: string; thesis: string | null } }> => {
  const data = await _loadTheses()
  const bruto = data[`${ticker}__value`] ?? data[`${ticker}__momentum`] ?? data[ticker] ?? null
  return { data: { ticker, thesis: textoDeTesis(bruto) } }
}

export const analyzeTicker = (ticker: string) =>
  apiClient.get(`/api/analyze/${ticker}`)

export interface SearchResult {
  ticker: string
  company_name: string
  sector?: string
}

export const searchTickers = (q: string) =>
  apiClient.get<{ results: SearchResult[] }>(`/api/search?q=${encodeURIComponent(q)}`)

// CSV filenames by dataset key
const CSV_FILES: Record<string, string> = {
  'value-us':       'value_opportunities.csv',
  'value-eu':       'european_value_opportunities.csv',
  'value-global':   'global_value_opportunities.csv',
  'value-us-full':  'value_conviction.csv',
  'value-eu-full':  'european_value_conviction.csv',
  'mean-reversion': 'mean_reversion_opportunities.csv',
  'insiders':       'recurring_insiders.csv',
  'insiders-eu':    'eu_recurring_insiders.csv',
  'options-flow':   'options_flow.csv',
  'momentum':       'momentum_opportunities.csv',
  'fundamental':    'fundamental_scores.csv',
  'fundamental-eu': 'european_fundamental_scores.csv',
  // 'micro-cap' fuera: ningún script generaba micro_cap_opportunities.csv, así
  // que la descarga servía un CSV congelado desde abril-2026 sin avisar de ello
  'commodities':    'commodity_opportunities.csv',
}

export const downloadCsv = (dataset: string) => {
  const csvBase = import.meta.env.VITE_CSV_BASE as string | undefined
  const filename = CSV_FILES[dataset]
  if (!filename) return

  if (csvBase) {
    // Production: CSVs are served directly from GitHub Pages (always up-to-date)
    window.open(`${csvBase}/${filename}`, '_blank')
  } else {
    // Development: route through Vite proxy → local Flask API
    window.open(`/api/download/${dataset}`, '_blank')
  }
}

export const getCsvUrl = (dataset: string): string => {
  const csvBase = import.meta.env.VITE_CSV_BASE as string | undefined
  const filename = CSV_FILES[dataset]
  if (!filename) return ''
  if (csvBase) return `${csvBase}/${filename}`
  return `/api/download/${dataset}`
}

// Reverse lookup: filename → CSV_FILES key (for dev API download endpoint)
const CSV_KEY_BY_FILE: Record<string, string> = Object.fromEntries(
  Object.entries(CSV_FILES).map(([k, v]) => [v, k])
)

/** Fetch ticker→sector mapping from fundamental_scores CSVs (broad coverage) */
export const fetchTickerSectorMap = async (): Promise<Record<string, string>> => {
  const csvBase = import.meta.env.VITE_CSV_BASE as string | undefined
  const map: Record<string, string> = {}

  const fetchCsv = async (filename: string) => {
    try {
      const key = CSV_KEY_BY_FILE[filename] ?? filename.replace('.csv', '')
      const url = csvBase ? `${csvBase}/${filename}` : `/api/download/${key}`
      const res = await fetch(url)
      if (!res.ok) return
      const rows = parseCsvRows(await res.text())
      for (const row of rows) {
        const ticker = (row.ticker || '').trim()
        const sector = (row.sector || '').trim()
        if (ticker && sector) map[ticker] = sector
      }
    } catch { /* ignore */ }
  }

  await Promise.all([
    fetchCsv('fundamental_scores.csv'),
    fetchCsv('european_fundamental_scores.csv'),
  ])
  return map
}

export interface ScoreHistoryPoint { date: string; score: number; grade: string | null }
export const fetchScoreHistory = (ticker: string) =>
  apiClient.get<{ ticker: string; history: ScoreHistoryPoint[]; points: number }>(`/api/score-history/${ticker}`)

export interface PricePoint { date: string; close: number }
export const fetchPriceHistory = (ticker: string) =>
  apiClient.get<{ ticker: string; prices: PricePoint[] }>(`/api/price-history/${ticker}`)

export default apiClient

export interface TechnicalSignal {
  ticker: string
  company_name: string
  source: string
  signal_name: string
  direction: 'BULLISH' | 'BEARISH' | 'NEUTRAL'
  timeframe: 'DAILY' | 'WEEKLY'
  triggered_date: string
  days_ago: number
  description: string
  strength: number
}

export interface TechnicalSummary {
  ticker: string
  company_name: string
  source: string
  sector: string
  bullish_count: number
  bearish_count: number
  net_signals: number
  net_score: number
  bias: 'BULLISH' | 'BEARISH' | 'NEUTRAL'
  top_bullish_signal: string
  top_bearish_signal: string
  most_recent_signal: string
  generated_at: string
}

const TECH_SUMMARY_NUMERIC = new Set(['bullish_count','bearish_count','net_signals','net_score'])

export const fetchTechnicalSignals = async (): Promise<{ signals: TechnicalSignal[]; summary: TechnicalSummary[] }> => {
  const csvBase = import.meta.env.VITE_CSV_BASE as string | undefined

  // Development: use local API endpoint
  if (!csvBase) {
    const res = await apiClient.get<{ signals: TechnicalSignal[]; summary: TechnicalSummary[] }>('/api/technical-signals')
    return res.data
  }

  // Production: read CSVs directly from GitHub Pages
  const [resSig, resSum] = await Promise.all([
    fetch(`${csvBase}/technical_signals.csv`),
    fetch(`${csvBase}/technical_signals_summary.csv`)
  ])
  if (!resSig.ok || !resSum.ok) throw new Error('Technical signals CSV not available yet')
  const [textSig, textSum] = await Promise.all([resSig.text(), resSum.text()])

  const signals = parseCsvRows(textSig).map(row => {
    const obj: Record<string, unknown> = {}
    for (const [k, v] of Object.entries(row)) {
      if (k === 'days_ago' || k === 'strength') obj[k] = v === '' ? 0 : Number(v)
      else obj[k] = v === '' ? '' : v
    }
    return obj as unknown as TechnicalSignal
  })
  const summary = parseCsvRows(textSum).map(row => {
    const obj: Record<string, unknown> = {}
    for (const [k, v] of Object.entries(row)) {
      if (TECH_SUMMARY_NUMERIC.has(k)) obj[k] = v === '' ? 0 : Number(v)
      else obj[k] = v === '' ? '' : v
    }
    return obj as unknown as TechnicalSummary
  })
  return { signals, summary }
}

export interface ChartSignal {
  ticker: string
  entry_quality: 'ideal' | 'acceptable' | 'wait' | 'avoid'
  trend_direction: 'uptrend' | 'downtrend' | 'sideways'
  above_200ma: boolean
  above_150ma: boolean
  base_forming: boolean
  base_type: string
  base_weeks: number | null
  volume_dryup_visible: boolean
  volume_breakout: boolean
  extended_from_base: boolean
  distribution_signs: boolean
  risk_level: 'low' | 'medium' | 'high'
  confidence: 'high' | 'medium' | 'low'
  entry_rationale: string | null
  notes: string | null
  analyzed_at: string
  model: string
  error?: string
}

export const fetchChartSignals = async (): Promise<Record<string, ChartSignal>> => {
  const csvBase = import.meta.env.VITE_CSV_BASE as string | undefined
  if (csvBase) {
    const res = await apiClient.get<{ signals: Record<string, ChartSignal> }>(
      `${csvBase}/chart_signals.json`,
      { transformResponse: [(d) => typeof d === 'string' ? JSON.parse(d) : d] }
    )
    return res.data?.signals ?? {}
  }
  const res = await apiClient.get<{ signals: Record<string, ChartSignal> }>('/api/chart-signals')
  return res.data?.signals ?? {}
}

export interface PreferredStock {
  ticker: string
  name: string
  issuer: string
  sector: string
  par_value: number
  stated_div_pct: number
  annual_div: number
  price: number | null
  pct_from_par: number | null
  week52_high: number | null
  week52_low: number | null
  pct_from_high: number | null
  current_yield: number | null
  yield_to_call_1y_pct: number | null
  call_risk: string
  risk_tier: string
  value_rating: string
  recommendation: string
  avg_volume_3m: number | null
  spread_pct: number | null
  liquidity_rating: string
  liquidity_note: string
  currency: string
  generated_at: string
}

export async function fetchPreferredStocks(): Promise<PreferredStock[]> {
  const csvBase = import.meta.env.VITE_CSV_BASE as string | undefined
  if (csvBase) {
    const url = `${csvBase}/preferred_stocks.csv`
    const res = await apiClient.get<string>(url, { transformResponse: [(d) => d] })
    return parseCsvRows(res.data).map(row => ({
      ticker:         row.ticker ?? '',
      name:           row.name ?? '',
      issuer:         row.issuer ?? '',
      sector:         row.sector ?? '',
      par_value:      row.par_value ? parseFloat(row.par_value) : 25,
      stated_div_pct: row.stated_div_pct ? parseFloat(row.stated_div_pct) : 0,
      annual_div:     row.annual_div ? parseFloat(row.annual_div) : 0,
      price:          row.price ? parseFloat(row.price) : null,
      pct_from_par:   row.pct_from_par ? parseFloat(row.pct_from_par) : null,
      week52_high:    row.week52_high ? parseFloat(row.week52_high) : null,
      week52_low:     row.week52_low ? parseFloat(row.week52_low) : null,
      pct_from_high:  row.pct_from_high ? parseFloat(row.pct_from_high) : null,
      current_yield:  row.current_yield ? parseFloat(row.current_yield) : null,
      yield_to_call_1y_pct: row.yield_to_call_1y_pct ? parseFloat(row.yield_to_call_1y_pct) : null,
      call_risk:      row.call_risk ?? '',
      risk_tier:      row.risk_tier ?? '',
      value_rating:   row.value_rating ?? '',
      recommendation: row.recommendation ?? '',
      avg_volume_3m:    row.avg_volume_3m ? parseFloat(row.avg_volume_3m) : null,
      spread_pct:       row.spread_pct ? parseFloat(row.spread_pct) : null,
      liquidity_rating: row.liquidity_rating ?? '',
      liquidity_note:   row.liquidity_note ?? '',
      currency:       row.currency ?? 'USD',
      generated_at:   row.generated_at ?? '',
    }))
  }
  const res = await apiClient.get<{ data: PreferredStock[] }>('/api/preferred-stocks')
  return res.data.data ?? []
}

/** Precio, divisa y cambio a euros de unos tickers (Railway). Lo usa «Qué hacer hoy» para
 *  pasar los pesos a acciones; la cartera se queda en el navegador. */
export async function fetchCotizaciones(tickers: string[]): Promise<import('@/lib/hoyEnAcciones').Cotizaciones | null> {
  if (!tickers.length) return null
  try {
    const res = await apiClient.post<{ prices: Record<string, number>; divisas?: Record<string, string>; a_eur?: Record<string, number> }>(
      '/api/portfolio-prices', { tickers })
    if (!res.data.divisas || !res.data.a_eur) return null      // la API de antes: sin divisa no se convierte
    return { precios: res.data.prices ?? {}, divisas: res.data.divisas, aEur: res.data.a_eur }
  } catch {
    return null
  }
}

export async function fetchPortfolioPrices(tickers: string[]): Promise<Record<string, number>> {
  if (!tickers.length) return {}
  try {
    const res = await apiClient.post<{ prices: Record<string, number> }>('/api/portfolio-prices', { tickers })
    return res.data.prices ?? {}
  } catch {
    return {}
  }
}

export interface BondOpportunity {
  ticker: string
  name: string
  short_name: string
  bond_type: string
  currency: string
  price: number | null
  week52_high: number | null
  week52_low: number | null
  pct_from_high: number | null
  yield_pct: number | null
  sec_yield_pct: number | null
  hist_avg_yield_pct: number | null
  yield_vs_avg_pct: number | null
  duration_years: number | null
  modified_duration: number | null
  expense_ratio_pct: number | null
  value_rating: string
  recommendation: string
  avg_volume_3m: number | null
  spread_pct: number | null
  liquidity_rating: string
  liquidity_note: string
  generated_at: string
}

export async function fetchBonds(): Promise<BondOpportunity[]> {
  const csvBase = import.meta.env.VITE_CSV_BASE as string | undefined
  if (csvBase) {
    const url = `${csvBase}/bonds_opportunities.csv`
    const res = await apiClient.get<string>(url, { transformResponse: [(d) => d] })
    return parseCsvRows(res.data).map(row => ({
      ticker:              row.ticker ?? '',
      name:                row.name ?? '',
      short_name:          row.short_name ?? '',
      bond_type:           row.bond_type ?? '',
      currency:            row.currency ?? 'USD',
      price:               row.price ? parseFloat(row.price) : null,
      week52_high:         row.week52_high ? parseFloat(row.week52_high) : null,
      week52_low:          row.week52_low ? parseFloat(row.week52_low) : null,
      pct_from_high:       row.pct_from_high ? parseFloat(row.pct_from_high) : null,
      yield_pct:           row.yield_pct ? parseFloat(row.yield_pct) : null,
      sec_yield_pct:       row.sec_yield_pct ? parseFloat(row.sec_yield_pct) : null,
      hist_avg_yield_pct:  row.hist_avg_yield_pct ? parseFloat(row.hist_avg_yield_pct) : null,
      yield_vs_avg_pct:    row.yield_vs_avg_pct ? parseFloat(row.yield_vs_avg_pct) : null,
      duration_years:      row.duration_years ? parseFloat(row.duration_years) : null,
      modified_duration:   row.modified_duration ? parseFloat(row.modified_duration) : null,
      expense_ratio_pct:   row.expense_ratio_pct ? parseFloat(row.expense_ratio_pct) : null,
      value_rating:        row.value_rating ?? '',
      recommendation:      row.recommendation ?? '',
      avg_volume_3m:       row.avg_volume_3m ? parseFloat(row.avg_volume_3m) : null,
      spread_pct:          row.spread_pct ? parseFloat(row.spread_pct) : null,
      liquidity_rating:    row.liquidity_rating ?? '',
      liquidity_note:      row.liquidity_note ?? '',
      generated_at:        row.generated_at ?? '',
    }))
  }
  const res = await apiClient.get<{ data: BondOpportunity[] }>('/api/bonds')
  return res.data.data ?? []
}

export interface CommodityOpportunity {
  ticker: string
  name: string
  short_name: string
  commodity_type: string
  sector: string
  currency: string
  ibkr_ireland: boolean
  eu_alternative: string
  price: number | null
  week52_high: number | null
  week52_low: number | null
  pct_from_high: number | null
  pct_from_low: number | null
  range_position: number | null
  avg_2y_price: number | null
  pct_vs_2y_avg: number | null
  vol_ratio: number | null
  change_1d: number | null
  dist_yield_pct: number | null
  expense_ratio_pct: number | null
  momentum_signal: string
  seasonality: string
  value_rating: string
  recommendation: string
  cycle_driver: string
  cycle_bullish: string
  cycle_bearish: string
  generated_at: string
  etf_estructura: string
  data_ok: boolean
  data_motivo: string
  ai_verified: boolean | null
  ai_gate_motivo: string
  ai_narrative_veredicto: string
  ai_narrative_resumen: string
  ai_narrative_fuentes: string
  ai_narrative_fecha: string
}

export async function fetchCommodities(): Promise<CommodityOpportunity[]> {
  try {
    const csvBase = import.meta.env.VITE_CSV_BASE as string | undefined
    if (!csvBase) throw new Error('no csvBase')
    const url = `${csvBase}/commodity_opportunities.csv`
    const res = await fetch(url, { cache: 'no-store' })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    const text = await res.text()
    // parseCsvRows (no un split(',') ingenuo): recommendation/cycle_bullish/
    // cycle_bearish siempre contienen comas dentro de comillas — un split
    // naive desplazaba TODAS las columnas desde recommendation en adelante
    // en TODAS las filas (cycle_bullish/bearish vienen de un diccionario fijo
    // que siempre lleva coma).
    return parseCsvRows(text).map(row => {
      return {
        ticker:           row.ticker ?? '',
        name:             row.name ?? '',
        short_name:       row.short_name ?? '',
        commodity_type:   row.commodity_type ?? '',
        sector:           row.sector ?? '',
        currency:         row.currency ?? '',
        ibkr_ireland:     row.ibkr_ireland === 'True',
        eu_alternative:   row.eu_alternative ?? '',
        price:            row.price ? parseFloat(row.price) : null,
        week52_high:      row.week52_high ? parseFloat(row.week52_high) : null,
        week52_low:       row.week52_low ? parseFloat(row.week52_low) : null,
        pct_from_high:    row.pct_from_high ? parseFloat(row.pct_from_high) : null,
        pct_from_low:     row.pct_from_low ? parseFloat(row.pct_from_low) : null,
        range_position:   row.range_position ? parseFloat(row.range_position) : null,
        avg_2y_price:     row.avg_2y_price ? parseFloat(row.avg_2y_price) : null,
        pct_vs_2y_avg:    row.pct_vs_2y_avg ? parseFloat(row.pct_vs_2y_avg) : null,
        vol_ratio:        row.vol_ratio ? parseFloat(row.vol_ratio) : null,
        change_1d:        row.change_1d ? parseFloat(row.change_1d) : null,
        dist_yield_pct:   row.dist_yield_pct ? parseFloat(row.dist_yield_pct) : null,
        expense_ratio_pct: row.expense_ratio_pct ? parseFloat(row.expense_ratio_pct) : null,
        momentum_signal:  row.momentum_signal ?? '',
        seasonality:      row.seasonality ?? '',
        value_rating:     row.value_rating ?? '',
        recommendation:   row.recommendation ?? '',
        cycle_driver:     row.cycle_driver ?? '',
        cycle_bullish:    row.cycle_bullish ?? '',
        cycle_bearish:    row.cycle_bearish ?? '',
        generated_at:     row.generated_at ?? '',
        etf_estructura:   row.etf_estructura ?? '',
        data_ok:          row.data_ok !== 'False',
        data_motivo:      row.data_motivo ?? '',
        ai_verified:      row.ai_verified === 'True' ? true : row.ai_verified === 'False' ? false : null,
        ai_gate_motivo:   row.ai_gate_motivo ?? '',
        ai_narrative_veredicto: row.ai_narrative_veredicto ?? '',
        ai_narrative_resumen:   row.ai_narrative_resumen ?? '',
        ai_narrative_fuentes:   row.ai_narrative_fuentes ?? '',
        ai_narrative_fecha:     row.ai_narrative_fecha ?? '',
      }
    })
  } catch {
    try {
      const res = await apiClient.get<{ data: CommodityOpportunity[] }>('/api/commodities')
      return res.data.data ?? []
    } catch {
      return []
    }
  }
}

export interface MlWinPrediction {
  probability: number
  percentile: number
  label: 'ALTA' | 'MEDIA' | 'BAJA'
}

// Probabilidad de ganarle al S&P a 90 días. Solo hay predicciones si el modelo
// pasa la validación fuera de muestra; si no, `publica` es false y `motivo` dice
// por qué (11-nov-2026: antes medía 14 días con un AUC que no se reproducía).
export interface MlWinProbabilityData {
  generated_at: string
  horizonte_dias: number
  publica: boolean
  motivo: string | null
  auc_fuera_de_muestra: number | null
  predictions: Record<string, MlWinPrediction>
}

export interface ContrarianPick {
  ticker: string
  company_name: string
  sector: string | null
  current_price: number | null
  drawdown_from_52w: number
  analyst_upside_pct: number | null
  analyst_count: number | null
  piotroski_score: number | null
  roe_pct: number | null
  fcf_yield_pct: number | null
  profit_margin_pct: number | null
  debt_to_equity: number | null
  verdict: 'CONTRARIAN_BUY' | 'WATCH' | 'AVOID'
  confidence: number
  drop_reason: string
  is_circumstantial: boolean
  recovery_thesis: string
  key_risks: string
}

export interface ContrarianData {
  generated_at: string
  count: number
  contrarian_buys: number
  picks: ContrarianPick[]
}

export type ScoreAlertType = 'NEW_ENTRY' | 'EXITED' | 'SCORE_UP' | 'SCORE_DOWN'

export interface ScoreAlert {
  type: ScoreAlertType
  ticker: string
  company_name: string
  sector: string
  score_today: number | null
  score_prev: number | null
  delta: number | null
  grade: string
}

export interface ScoreAlertsData {
  generated_at: string
  alerts: ScoreAlert[]
  counts: {
    new_entries: number
    exited: number
    score_up: number
    score_down: number
  }
}

export async function fetchScoreAlerts(): Promise<ScoreAlertsData | null> {
  try {
    const url = `${STATIC_DATA_BASE}/score_alerts.json`
    const res = await fetch(url, { cache: 'no-store' })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    return await res.json() as ScoreAlertsData
  } catch {
    try {
      const res = await apiClient.get<ScoreAlertsData>('/api/score-alerts')
      return res.data
    } catch {
      return null
    }
  }
}

export async function fetchContrarianPicks(): Promise<ContrarianData | null> {
  try {
    // Try static GitHub Pages first (always fresh), fallback to Railway API
    const url = `${STATIC_DATA_BASE}/contrarian_picks.json`
    const res = await fetch(url, { cache: 'no-store' })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    return await res.json() as ContrarianData
  } catch {
    try {
      const res = await apiClient.get<ContrarianData>('/api/contrarian-picks')
      return res.data
    } catch {
      return null
    }
  }
}

export async function fetchMlWinProbability(): Promise<MlWinProbabilityData | null> {
  try {
    const url = `${STATIC_DATA_BASE}/ml_win_probability.json`
    const res = await apiClient.get<MlWinProbabilityData>(url, {
      transformResponse: [(d) => typeof d === 'string' ? JSON.parse(d) : d],
    })
    return res.data
  } catch {
    return null
  }
}

// ── LEAPS (deep-ITM long-dated calls como sustituto apalancado de acciones) ───
export interface LeapsContract {
  expiry: string
  dte: number
  t_years: number
  strike: number
  bid: number
  ask: number
  mid: number
  cost_per_contract: number
  iv_pct: number
  open_interest: number
  volume: number
  spread_pct: number
  contract_score: number
  target_return_pct: number
  delta: number | null
  intrinsic: number
  extrinsic: number
  extrinsic_pct: number | null
  annual_carry_pct: number | null
  forgone_dividend_pct?: number
  total_annual_cost_pct?: number | null
  roundtrip_spread_usd?: number
  iv_vs_hv?: number | null
  iv_richness?: 'barata' | 'normal' | 'cara' | null
  leverage: number | null
  breakeven: number
  breakeven_move_pct: number | null
}

export interface LeapsProfitAtTarget {
  target_price: number
  stock_return_pct: number
  option_return_pct: number
  leverage_realized: number | null
  /** Lo que te llevas de MÁS que comprando acciones con el mismo dinero, ya
   *  pagado el spread de entrada y salida. Es la cifra que decide si el LEAPS
   *  compensa: el `leverage` de la ficha es nominal y engaña (AXP mostraba
   *  2,5x y dejaba $7 netos sobre una prima de $11.018). */
  ventaja_neta_pct?: number | null
  ventaja_neta_usd?: number | null
  /** Lo que pasa si la acción NO se mueve: el LEAPS pierde todo su valor
   *  temporal y la acción no pierde nada. Es el desenlace más probable de
   *  los tres y el único que no se publicaba. */
  si_no_se_mueve?: {
    precio: number
    option_return_pct: number
    stock_return_pct: number
    nota?: string
  } | null
  /** El mismo contrato contra el objetivo más bajo de tus propios modelos. */
  escenario_prudente?: {
    target_price: number
    target_origen?: string
    stock_return_pct?: number | null
    option_return_pct: number
    nota?: string
  } | null
}

export interface LeapsExitPlan {
  take_profit?: string
  roll?: string
  thesis_break?: string
}

export type LeapsSituation = 'CAIDA_CIRCUNSTANCIAL' | 'CALIDAD_RAZONABLE' | 'DIP_GANADOR' | 'DETERIORO'

export interface LeapsVerdict {
  verdict: 'OPORTUNIDAD' | 'RAZONABLE' | 'EVITAR'
  reason: string
}

/** Lo que dicen los modelos de la casa, al lado del consenso del analista. */
export interface LeapsValoracionPropia {
  upside_dcf_pct: number | null
  upside_pe_pct: number | null
  upside_triangulado_pct: number | null
  modelos_acuerdo: string | null
  /** El consenso dice que sube y los modelos propios que está cara. */
  contradice_al_analista: boolean
  aviso: string | null
  /** El objetivo más bajo de los modelos propios. */
  target_prudente: number | null
  upside_prudente_pct: number | null
}

export interface LeapsOpportunity {
  ticker: string
  company_name: string
  sector?: string | null
  spot: number
  quality_score: number | null
  timing_score: number
  analyst_upside_pct: number | null
  conviction_grade?: string | null
  opportunity_score: number
  situation?: LeapsSituation
  pct_from_52w_high?: number | null
  ytd_pct?: number | null
  forward_pe?: number | null
  trailing_pe?: number | null
  hv_1y_pct?: number | null
  days_to_earnings?: number | null
  earnings_warning?: boolean
  data_warning?: string
  recommended_contract: LeapsContract
  alternative_contracts?: LeapsContract[]
  profit_at_target?: LeapsProfitAtTarget | null
  valoracion_propia?: LeapsValoracionPropia | null
  in_value_list: boolean
  /** Timing de entrada de la ACCIÓN (technical_filter). Puede contradecir
   *  al `timing_score` del propio LEAPS — ver el aviso en la ficha. */
  entry_readiness?: 'ESPERAR' | 'VIGILAR' | 'ENTRADA' | null
  entry_readiness_reason?: string | null
  /** Por qué ha caído, investigado con búsqueda web (why_cheap_analyzer). */
  why_cheap?: 'DETERIORO' | 'CICLICO' | 'EVENTO' | 'SENTIMIENTO' | 'SIN_DATOS' | null
  why_cheap_resumen?: string | null
  ai_narrative?: string
  situation_verdict?: LeapsVerdict
  exit_plan?: LeapsExitPlan
  /** Desde cuándo se publica la idea: se mantiene hasta dos semanas salvo que se rompa. */
  publicada_desde?: string | null
  /** Idea ya publicada con resultados cerca: si no la has comprado, espera. */
  aviso_resultados?: string | null
  generated_at?: string
  risk_free_rate_pct?: number
  error?: string
}

export interface LeapsData {
  generated_at: string
  risk_free_rate_pct: number
  universe_size: number
  analyzed: number
  methodology: {
    delta_band: [number, number]
    min_dte: number
    max_carry_pct: number
    note: string
  }
  opportunities: LeapsOpportunity[]
}

export interface ThesisDriftAlert {
  ticker: string
  type: string        // THESIS_BROKEN | FUND_DETERIORATING | STOP_BREACHED
  reason: string
  severity: string    // HIGH | MEDIUM
}

// Output de thesis_drift_monitor.py (backend) — la sección standalone se retiró;
// esto alimenta el badge de drift en las tarjetas de Mi cartera.
export async function fetchThesisDriftAlerts(): Promise<ThesisDriftAlert[]> {
  try {
    const res = await fetch(`${STATIC_DATA_BASE}/portfolio_tracker/thesis_drift_alerts.json`, { cache: 'no-store' })
    if (!res.ok) return []
    const data = await res.json()
    return (data?.alerts ?? []) as ThesisDriftAlert[]
  } catch {
    return []
  }
}

export async function fetchLeaps(): Promise<LeapsData | null> {
  // El ranking precalculado vive en GitHub Pages (output del pipeline diario).
  // Railway solo tiene el snapshot del último deploy → quedaría desactualizado.
  try {
    const res = await fetch(`${STATIC_DATA_BASE}/leaps_opportunities.json`, { cache: 'no-store' })
    if (!res.ok) return null
    return await res.json() as LeapsData
  } catch {
    return null
  }
}

export async function fetchLeapsTicker(ticker: string): Promise<LeapsOpportunity> {
  const res = await apiClient.get<LeapsOpportunity>(`/api/leaps/${encodeURIComponent(ticker)}`)
  return res.data
}
