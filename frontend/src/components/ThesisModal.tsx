import { useState } from 'react'

import { X, TrendingUp, AlertTriangle, Copy, Check, ExternalLink, Shield, Award, CircleCheck, Eye } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import GradeBadge from './GradeBadge'
import SignalBadge from './SignalBadge'
import { precio } from '../lib/moneda'
import ThesisBody from './ThesisBody'
import TickerLogo from './TickerLogo'
import PriceChart from './PriceChart'
import ScoreBreakdown from './ScoreBreakdown'
import type { ValueOpportunity, TechnicalSignal } from '../api/client'
import { useTechnicalSignals } from '../hooks/useTechnicalSignals'
import CapaModal from './CapaModal'
import PanelAnimado, { FondoAnimado } from './PanelAnimado'
import { colorUpside } from '../lib/bandasUpside'
import TasaBase from './TasaBase'

// ── Technical signals panel ───────────────────────────────────────────────────

function TechnicalPanel({ ticker }: { ticker: string }) {
  const { signals, summary, loading } = useTechnicalSignals(ticker)

  if (loading) return (
    <div className="flex items-center gap-2 text-mini text-muted-foreground py-2">
      <div className="w-3 h-3 border-2 border-muted-foreground/30 border-t-primary rounded-full animate-spin" />
      Cargando señales...
    </div>
  )

  if (!summary && signals.length === 0) return null

  const bullish = signals.filter((s: TechnicalSignal) => s.direction === 'BULLISH')
  const bearish = signals.filter((s: TechnicalSignal) => s.direction === 'BEARISH')
  const top = [...signals]
    .sort((a: TechnicalSignal, b: TechnicalSignal) => a.days_ago - b.days_ago || b.strength - a.strength)
    .slice(0, 5)

  const biasColor = summary?.bias === 'BULLISH' ? 'text-emerald-400' : summary?.bias === 'BEARISH' ? 'text-red-400' : 'text-muted-foreground'
  const biasBg = summary?.bias === 'BULLISH' ? 'bg-emerald-500/15 border-emerald-500/30' : summary?.bias === 'BEARISH' ? 'bg-red-500/15 border-red-500/30' : 'bg-muted/30 border-border/30'
  const biasLabel = summary?.bias === 'BULLISH' ? 'ALCISTA' : summary?.bias === 'BEARISH' ? 'BAJISTA' : 'NEUTRO'

  return (
    <div>
      <div className="flex items-center gap-2.5 mb-3 flex-wrap">
        <h4 className="etiqueta-seccion">Señales Técnicas</h4>
        <span className={`text-micro font-bold px-2 py-0.5 rounded-full border ${biasBg} ${biasColor}`}>
          {biasLabel}
        </span>
        <span className="text-micro text-emerald-400 font-medium">+{bullish.length} alcistas</span>
        <span className="text-micro text-red-400 font-medium">−{bearish.length} bajistas</span>
      </div>
      <div className="space-y-1">
        {top.map((s: TechnicalSignal, i: number) => (
          <div key={i} className="flex items-center gap-2 py-1 px-2 rounded-lg bg-muted/20 hover:bg-muted/30 transition-colors">
            <span className={`shrink-0 text-micro font-bold w-8 text-center py-0.5 rounded border ${
              s.direction === 'BULLISH' ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/25' :
              s.direction === 'BEARISH' ? 'bg-red-500/10 text-red-400 border-red-500/25' :
              'bg-muted/20 text-muted-foreground border-border/20'
            }`}>
              {s.direction === 'BULLISH' ? '▲' : s.direction === 'BEARISH' ? '▼' : '—'}{s.timeframe === 'WEEKLY' ? 'W' : 'D'}
            </span>
            <span className="text-mini text-foreground/80 flex-1">{s.signal_name}</span>
            <span className="text-micro text-muted-foreground tabular-nums shrink-0">
              {s.days_ago === 0 ? 'hoy' : s.days_ago === 1 ? 'ayer' : `${s.days_ago}d`}
            </span>
          </div>
        ))}
      </div>
    </div>
  )
}

// ── Conviction panel ──────────────────────────────────────────────────────────

function ConvictionPanel({ row }: { row: ValueOpportunity }) {
  const reasons = row.conviction_reasons
    ? row.conviction_reasons.split(/\s*\|\|?\s*/).filter(Boolean)
    : []
  const pos   = row.conviction_positives ?? 0
  const flags = row.conviction_red_flags ?? 0
  const score = row.conviction_score
  const grade = row.conviction_grade

  if (!reasons.length && score == null) return null

  return (
    <div>
      <div className="flex items-center gap-2.5 mb-3 flex-wrap">
        <h4 className="etiqueta-seccion flex items-center gap-1.5">
          <Award size={12} className="text-primary" />
          {row.value_grupo ? 'A favor y en contra' : 'Conviction IA'}
        </h4>
        {/* En Value US decide el grupo: una segunda nota al lado dice otra cosa. */}
        {!row.value_grupo && grade && score != null && (
          <span className={`text-mini font-bold px-2.5 py-0.5 rounded-lg ${
            grade === 'A' || grade === 'A+' ? 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/25' :
            grade === 'B' ? 'bg-blue-500/15 text-blue-400 border border-blue-500/25' :
            'bg-amber-500/15 text-amber-400 border border-amber-500/25'
          }`}>
            {grade} — {score.toFixed(0)}pts
          </span>
        )}
      </div>

      {/* Score bar */}
      {!row.value_grupo && <div className="flex items-center gap-4 mb-3">
        <div className="flex items-center gap-2 flex-1">
          <span className="text-micro text-emerald-400 font-semibold shrink-0">+{pos}</span>
          <div className="flex-1 h-1.5 rounded-full barra-pista overflow-hidden flex">
            {pos > 0 && <div className="h-full bg-emerald-500/60 rounded-full" style={{ width: `${(pos / (pos + flags || 1)) * 100}%` }} />}
            {flags > 0 && <div className="h-full bg-red-500/60 rounded-full" style={{ width: `${(flags / (pos + flags || 1)) * 100}%` }} />}
          </div>
          <span className="text-micro text-red-400 font-semibold shrink-0">{flags}</span>
        </div>
      </div>}

      {reasons.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {reasons.map((r, i) => {
            const isPositive = /alta|strong|crecimiento|sólid|excelente|seguro|activo|buyback|favorable/i.test(r)
            const isNegative = /riesgo|alerta|bajo|débil|negativo|warning|alto endeud|red flags?:/i.test(r)
            return (
              <span key={i} className={`text-micro px-2 py-0.5 rounded-lg border ${
                isPositive ? 'bg-emerald-500/8 border-emerald-500/20 text-emerald-400' :
                isNegative ? 'bg-red-500/8 border-red-500/20 text-red-400' :
                'bg-muted/20 border-border/40 text-muted-foreground'
              }`}>
                {r}
              </span>
            )
          })}
        </div>
      )}

      {row.piotroski_score != null && (
        <div className="flex items-center gap-1.5 text-mini mt-3">
          <span className="text-muted-foreground">Piotroski</span>
          <span className={
            row.piotroski_score >= 7 ? 'font-bold tabular-nums text-emerald-400' :
            row.piotroski_score >= 5 ? 'font-bold tabular-nums text-cyan-400' :
            'font-bold tabular-nums text-muted-foreground'
          }>
            {row.piotroski_score}/9
          </span>
          {row.piotroski_label && <span className="text-muted-foreground text-micro">{row.piotroski_label}</span>}
        </div>
      )}
    </div>
  )
}

// ── Metric chip ───────────────────────────────────────────────────────────────

// ── Por qué está barata ───────────────────────────────────────────────────────
// La pregunta que decide una compra value: el castigo del mercado ¿es
// circunstancial o el negocio está peor? Lo responde why_cheap_analyzer con
// Claude + búsqueda web, y las fuentes salen de los bloques de resultado de la
// herramienta (un modelo escribe una URL plausible igual que escribe una cifra
// plausible). Solo DETERIORO veta; el resto informa.
const WHY_CHEAP_META: Record<string, { etiqueta: string; clase: string; nota: string }> = {
  DETERIORO:   { etiqueta: 'Deterioro del negocio', clase: 'bg-red-500/15 text-red-400 border-red-500/30',
                 nota: 'El negocio está peor, no solo la cotización — no es una oportunidad value' },
  CICLICO:     { etiqueta: 'Ciclo', clase: 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30',
                 nota: 'Parte baja del ciclo, el negocio aguanta' },
  EVENTO:      { etiqueta: 'Evento puntual', clase: 'bg-violet-500/15 text-violet-300 border-violet-500/30',
                 nota: 'Shock acotado (multa, litigio, salida de un directivo)' },
  SENTIMIENTO: { etiqueta: 'Sentimiento', clase: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
                 nota: 'Rotación, múltiplos o macro — nada específico de la empresa' },
  SIN_DATOS:   { etiqueta: 'Sin datos', clase: 'bg-muted/30 text-muted-foreground border-border/30',
                 nota: 'No se pudo verificar con fuentes: ni respalda ni veta' },
}

function WhyCheap({ row }: Readonly<{ row: ValueOpportunity }>) {
  const v = row.why_cheap
  if (!v) return null
  const meta = WHY_CHEAP_META[v] ?? WHY_CHEAP_META.SIN_DATOS
  const fuentes = (row.why_cheap_fuentes ?? '')
    .split('|').map(s => s.trim()).filter(s => s.startsWith('http'))

  return (
    <div className="mb-4">
      <h4 className="etiqueta-seccion mb-2">
        Por qué está barata
      </h4>
      {/* Un solo dispositivo de énfasis: el color lo lleva el badge, el
          contenedor va neutro (regla del proyecto). */}
      <div className="rounded-lg border border-border/20 bg-muted/10 p-3">
        <div className="flex flex-wrap items-center gap-2 mb-2">
          <span className={`text-micro font-bold uppercase tracking-wider px-2 py-1 rounded border ${meta.clase}`}>
            {meta.etiqueta}
          </span>
          <span className="text-micro text-muted-foreground">{meta.nota}</span>
        </div>
        {row.why_cheap_resumen && (
          <p className="text-apoyo leading-relaxed text-foreground/80">{row.why_cheap_resumen}</p>
        )}
        {fuentes.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 mt-2 pt-2 border-t border-border/15">
            <span className="etiqueta-seccion">
              Fuentes
            </span>
            {fuentes.map((u) => (
              <a
                key={u}
                href={u}
                target="_blank"
                rel="noopener noreferrer"
                onClick={e => e.stopPropagation()}
                className="inline-flex items-center gap-1 text-micro text-primary hover:text-primary underline underline-offset-2"
              >
                <ExternalLink size={12} />
                {new URL(u).hostname.replace('www.', '')}
              </a>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

// ── Interés corto ─────────────────────────────────────────────────────────────
// Se muestra, NO se puntúa. Medido sobre 6265 observaciones del propio universo
// (110 tickers × 24 fechas), el % de float en corto no predice el retorno:
// spearman +0,015 a 5d, +0,034 a 10d, +0,064 a 21d, y por bandas no hay patrón.
// Los tramos de abajo son los percentiles REALES del universo curado, no
// umbrales de mercado: su mediana es 2,80%, así que "más del 2%" describe a dos
// tercios de los candidatos y no distingue nada.
const CORTOS_P25 = 1.7
const CORTOS_P75 = 5.35
const CORTOS_P90 = 10.1
const CORTOS_EXTREMO = 20

function tramoCortos(v: number) {
  if (v >= CORTOS_EXTREMO) return { nota: 'muy alto — solo 2 de 111 del universo llegan aquí',
                                    clase: 'bg-red-500/15 text-red-400 border-red-500/30' }
  if (v >= CORTOS_P90) return { nota: 'alto — por encima del 90% del universo',
                                clase: 'bg-amber-500/15 text-amber-300 border-amber-500/30' }
  if (v >= CORTOS_P75) return { nota: 'por encima de lo habitual (p75 del universo)',
                                clase: 'bg-muted/30 text-foreground/70 border-border/30' }
  if (v >= CORTOS_P25) return { nota: 'normal — la mediana del universo es 2,8%',
                                clase: 'bg-muted/30 text-muted-foreground border-border/30' }
  return { nota: 'bajo — por debajo del 75% del universo',
           clase: 'bg-muted/30 text-muted-foreground border-border/30' }
}

function InteresCorto({ row }: Readonly<{ row: ValueOpportunity }>) {
  const v = row.short_percent_float
  if (v === null || v === undefined || Number.isNaN(v)) return null
  const t = tramoCortos(v)

  return (
    <div className="mb-4">
      <h4 className="etiqueta-seccion mb-2">
        Interés corto
      </h4>
      <div className="rounded-lg border border-border/20 bg-muted/10 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className={`text-micro font-bold uppercase tracking-wider px-2 py-1 rounded border ${t.clase}`}>
            {v.toFixed(1)}% del float
          </span>
          <span className="text-micro text-muted-foreground">{t.nota}</span>
        </div>
        <p className="text-micro leading-relaxed text-muted-foreground mt-2">
          Dato informativo, no penaliza el score: en este universo el interés corto
          no ha predicho el retorno (6265 observaciones). Buena parte es cobertura
          y arbitraje, no apuesta bajista.
        </p>
      </div>
    </div>
  )
}

// Los inversores que sigue Dataroma, sacados de sus 13F en la SEC
// (hedge_fund_tracker.py). Las frases vienen hechas y agrupadas por trimestre.
function GrandesInversores({ row }: Readonly<{ row: ValueOpportunity }>) {
  const tienen = row.hedge_fund_count ?? 0
  const compran = row.inversores_compran?.trim()
  const venden = row.inversores_venden?.trim()
  if (!tienen && !compran && !venden) return null
  const cuantos = tienen === 1 ? 'La tiene 1' : `La tienen ${tienen}`

  return (
    <div className="mb-4">
      <h4 className="etiqueta-seccion mb-2">Grandes inversores</h4>
      <div className="rounded-lg border border-border/20 bg-muted/10 p-3 space-y-1.5">
        <p className="text-micro text-foreground/80">
          {tienen > 0
            ? `${cuantos} de los inversores value que sigue Dataroma.`
            : 'Ya no la tiene ninguno de los inversores value que sigue Dataroma.'}
        </p>
        {compran && (
          <p className="text-micro leading-relaxed">
            <span className="font-semibold text-foreground">Compran: </span>
            <span className="text-muted-foreground">{compran}</span>
          </p>
        )}
        {venden && (
          <p className="text-micro leading-relaxed">
            <span className="font-semibold text-foreground">Venden: </span>
            <span className="text-muted-foreground">{venden}</span>
          </p>
        )}
        <p className="text-micro leading-relaxed text-muted-foreground">
          Dato, no señal. Medido con sus informes a la SEC desde 2013: en todo el universo, que
          compren o vendan no anticipa nada, y dentro de Prioridad las que compraban salieron peor
          que las demás. Sus carteras se conocen hasta 45 días después de cerrar el trimestre.
        </p>
      </div>
    </div>
  )
}

function Chip({ label, value, color }: { label: string; value: string; color?: string }) {
  const bg =
    color?.includes('emerald') ? 'bg-emerald-500/8 border-emerald-500/20' :
    color?.includes('red')     ? 'bg-red-500/8 border-red-500/15'         :
    color?.includes('amber')   ? 'bg-amber-500/8 border-amber-500/15'     :
    color?.includes('purple')  ? 'bg-purple-500/8 border-purple-500/15'   :
    color?.includes('primary') ? 'bg-primary/10 border-primary/20'         :
                                 'bg-muted/20 border-border/20'
  return (
    <div className={`flex flex-col items-center gap-0.5 px-3 py-2 rounded-lg border min-w-[56px] ${bg}`}>
      <span className="etiqueta-seccion leading-none">{label}</span>
      <span className={`text-apoyo font-bold tabular-nums leading-none ${color ?? 'text-foreground/70'}`}>{value}</span>
    </div>
  )
}

// ── Main modal ────────────────────────────────────────────────────────────────

interface Props {
  row: ValueOpportunity
  thesisText: string
  onClose: () => void
}

export default function ThesisModal({ row, thesisText, onClose }: Props) {
  const [copied, setCopied] = useState(false)

  const copyTicker = () => {
    navigator.clipboard.writeText(row.ticker)
      .then(() => {
        setCopied(true)
        setTimeout(() => setCopied(false), 1800)
      })
      .catch(() => {})
  }

  // Escape, bloqueo de scroll (con su propio contador para modales anidados),
  // foco atrapado y foco devuelto: todo en `CapaModal`.

  const grupo  = row.value_grupo
  // En Value US el potencial es el nuestro, el mismo de la tarjeta de la lista.
  const upside = grupo && row.upside_triangulated_pct != null ? row.upside_triangulated_pct : row.analyst_upside_pct
  const rr     = row.risk_reward_ratio
  const fcf    = row.fcf_yield_pct
  const earn   = row.days_to_earnings
  const price  = row.current_price

  return (
    <CapaModal
      onClose={onClose}
      etiqueta={`Tesis de ${row.ticker}`}
      className="fixed z-[500] bottom-0 left-0 right-0 sm:inset-0 sm:flex sm:items-center sm:justify-center sm:p-4"
      claseFondo={null}
    >
        <FondoAnimado onClose={onClose} className="fixed inset-0 cursor-default bg-black/70 backdrop-blur-md" />
        <PanelAnimado className="liquid-glass relative z-10 w-full sm:max-w-4xl rounded-t-2xl sm:rounded-2xl flex flex-col max-h-[92dvh] sm:max-h-[90dvh]">
          {/* Top accent */}
          <div className="absolute top-0 left-0 right-0 h-[2px] bg-gradient-to-r from-primary/50 via-primary to-purple-500/50 z-10" />

          {/* Handle (mobile) */}
          <div className="sm:hidden flex justify-center pt-3 pb-1 flex-shrink-0">
            <div className="w-10 h-1 rounded-full bg-muted-foreground/25" />
          </div>

          {/* ── Header ── */}
          <div className="flex items-start justify-between gap-4 px-5 lg:px-6 pt-4 pb-3 flex-shrink-0">
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2.5 flex-wrap mb-1">
                <TickerLogo ticker={row.ticker} size="md" />
                <span className="font-mono font-extrabold text-primary text-pagina tracking-tight">{row.ticker}</span>
                {grupo
                  ? <SignalBadge icon={grupo === 'PRIORIDAD' ? CircleCheck : Eye} tono={grupo === 'PRIORIDAD' ? 'favor' : 'info'}
                      texto={grupo === 'PRIORIDAD' ? 'Prioridad' : 'Observar'} />
                  : <GradeBadge grade={row.conviction_grade} score={row.conviction_score} />}
                {row.earnings_warning && (
                  <Badge variant="yellow" className="text-micro gap-1">
                    <AlertTriangle size={12} strokeWidth={2} /> Earnings
                  </Badge>
                )}
                {row.proximity_to_52w_high != null && row.proximity_to_52w_high > -5 && (
                  <Badge variant="green" className="text-micro">52w High</Badge>
                )}
              </div>
              <p className="text-cuerpo text-muted-foreground">{row.company_name}</p>
              {row.sector && <p className="text-micro text-muted-foreground">{row.sector}</p>}
            </div>
            <div className="flex items-start gap-1.5 shrink-0">
              {price != null && (
                <div className="text-right mr-2">
                  <div className="text-pagina font-extrabold tabular-nums tracking-tight">{precio(price, row.ticker)}</div>
                  {upside != null && (
                    <div className={`text-mini font-semibold tabular-nums flex items-center gap-1 justify-end ${upside >= 0 ? 'text-emerald-400' : 'text-red-400'}`}>
                      <TrendingUp size={12} />
                      {upside >= 0 ? '+' : ''}{upside.toFixed(1)}%
                    </div>
                  )}
                </div>
              )}
              <button onClick={copyTicker} className="p-1.5 rounded-lg text-muted-foreground hover:bg-muted/40 hover:text-foreground transition-colors" title="Copiar ticker">
                {copied ? <Check size={16} className="text-emerald-400" /> : <Copy size={16} />}
              </button>
              <a href={`https://www.tradingview.com/chart/?symbol=${row.ticker}`} target="_blank" rel="noopener noreferrer" className="p-1.5 rounded-lg text-muted-foreground hover:bg-muted/40 hover:text-foreground transition-colors" title="TradingView">
                <ExternalLink size={16} />
              </a>
              <button onClick={onClose} className="w-8 h-8 flex items-center justify-center rounded-lg text-muted-foreground hover:bg-red-500/15 hover:text-red-400 hover:border hover:border-red-500/30 transition-all" title="Cerrar (Esc)">
                <X size={16} />
              </button>
            </div>
          </div>

          {/* ── Value US: se vende a precio objetivo, no a un stop ni a un nivel técnico ── */}
          {grupo && price != null && row.upside_triangulated_pct != null && (
            <div className="flex flex-wrap gap-2 px-5 lg:px-6 pb-3 flex-shrink-0">
              <div className="flex-1 px-3 py-2 rounded-lg bg-emerald-500/6 border border-emerald-500/15">
                <div className="etiqueta-seccion text-emerald-400 mb-0.5">Nuestro objetivo</div>
                <div className="font-extrabold text-cuerpo tabular-nums text-emerald-400 leading-none">{precio(price * (1 + row.upside_triangulated_pct / 100), row.ticker)}</div>
              </div>
              {row.target_price_analyst != null && (
                <div className="flex-1 px-3 py-2 rounded-lg bg-muted/20 border border-border/40">
                  <div className="etiqueta-seccion mb-0.5">Consenso</div>
                  <div className="font-extrabold text-cuerpo tabular-nums leading-none">{precio(row.target_price_analyst, row.ticker)}</div>
                </div>
              )}
              {row.peso_objetivo_pct != null && (
                <div className="flex-1 px-3 py-2 rounded-lg bg-muted/20 border border-border/40" title={row.peso_motivo ?? undefined}>
                  <div className="etiqueta-seccion mb-0.5">Peso</div>
                  <div className="font-extrabold text-cuerpo tabular-nums leading-none">
                    {row.peso_objetivo_pct > 0 ? `${row.peso_objetivo_pct.toLocaleString('es-ES', { maximumFractionDigits: 1 })} %` : 'Nada nuevo'}
                  </div>
                </div>
              )}
            </div>
          )}
          {grupo && row.peso_motivo && (
            <p className="px-5 lg:px-6 -mt-1 pb-3 text-micro text-muted-foreground leading-relaxed flex-shrink-0">
              Peso en cartera: {row.peso_motivo.charAt(0).toLowerCase()}{row.peso_motivo.slice(1)}
            </p>
          )}

          {/* ── Entry / Stop / Target ── */}
          {!grupo && (row.entry_price != null || row.stop_loss != null || row.target_price != null) && (
            <div className="flex gap-2 px-5 lg:px-6 pb-3 flex-shrink-0">
              {row.entry_price != null && (
                <div className="flex-1 px-3 py-2 rounded-lg bg-primary/5 border border-primary/20">
                  <div className="etiqueta-seccion text-primary mb-0.5">Entrada</div>
                  <div className="font-extrabold text-cuerpo tabular-nums text-primary leading-none">{precio(row.entry_price, row.ticker)}</div>
                </div>
              )}
              {row.stop_loss != null && (
                <div className="flex-1 px-3 py-2 rounded-lg bg-red-500/6 border border-red-500/15">
                  <div className="etiqueta-seccion text-red-400 mb-0.5">Stop Loss</div>
                  <div className="font-extrabold text-cuerpo tabular-nums text-red-400 leading-none">{precio(row.stop_loss, row.ticker)}</div>
                </div>
              )}
              {row.target_price != null && (
                <div className="flex-1 px-3 py-2 rounded-lg bg-emerald-500/6 border border-emerald-500/15">
                  <div className="etiqueta-seccion text-emerald-400 mb-0.5">Objetivo</div>
                  <div className="font-extrabold text-cuerpo tabular-nums text-emerald-400 leading-none">{precio(row.target_price, row.ticker)}</div>
                </div>
              )}
            </div>
          )}

          {/* ── Metrics strip ── */}
          <div className="flex gap-1.5 px-5 lg:px-6 pb-3 overflow-x-auto flex-shrink-0 scrollbar-hide">
            <Chip label={grupo ? 'Nota' : 'Score'} value={row.value_score.toFixed(0)} color="text-primary" />
            {row.piotroski_score != null && (
              <Chip label="F-Score" value={`${row.piotroski_score}/9`} color={row.piotroski_score >= 8 ? 'text-emerald-400' : row.piotroski_score <= 2 ? 'text-red-400' : 'text-amber-400'} />
            )}
            {row.magic_formula_rank != null && (
              <Chip label="MF Rank" value={`#${row.magic_formula_rank}`} color="text-purple-400" />
            )}
            {row.peg_ratio != null && (
              <Chip label="PEG" value={row.peg_ratio.toFixed(2)} color={row.peg_ratio < 1 ? 'text-emerald-400' : row.peg_ratio < 2 ? 'text-amber-400' : 'text-red-400'} />
            )}
            {!grupo && rr != null && (
              /* El color sale de la banda de upside, no de la magnitud del R:R.
                 `risk_reward_ratio` es `analyst_upside_pct / 8`, así que pintar
                 verde a partir de 2 dejaba en verde todo el upside ≥16% —
                 incluido el que pasa de 25% y el que roza el HARD REJECT de 30. */
              <Chip label="R:R" value={rr.toFixed(1)}
                color={colorUpside(upside)} />
            )}
            {fcf != null && row.fcf_es_caja_libre !== false && (
              <Chip label="FCF%" value={`${fcf.toFixed(1)}%`} color={fcf >= 5 ? 'text-emerald-400' : fcf >= 3 ? 'text-amber-400' : fcf < 0 ? 'text-red-400' : ''} />
            )}
            {row.roic_greenblatt != null && (
              <Chip label="ROIC" value={`${row.roic_greenblatt.toFixed(0)}%`} color={row.roic_greenblatt >= 20 ? 'text-emerald-400' : row.roic_greenblatt >= 10 ? 'text-amber-400' : ''} />
            )}
            {row.dividend_yield_pct != null && row.dividend_yield_pct > 0 && (
              <Chip label="Div" value={`${row.dividend_yield_pct.toFixed(1)}%`} color="text-emerald-400" />
            )}
            {row.buyback_active && <Chip label="Buyback" value="Activo" color="text-emerald-400" />}
            {earn != null && (
              <Chip label="Earnings" value={`${earn}d`} color={earn <= 7 ? 'text-red-400' : earn <= 21 ? 'text-amber-400' : 'text-emerald-400'} />
            )}
            {!grupo && row.target_price_analyst != null && (
              <Chip label="Consenso" value={precio(row.target_price_analyst, row.ticker, null, 0)} />
            )}
            {row.analyst_count != null && (
              <Chip label="Analistas" value={String(row.analyst_count)} />
            )}
          </div>

          {/* ── Scrollable content — 2 columns on desktop ── */}
          <div className="flex-1 overflow-y-auto min-h-0 border-t border-border/30">
            <div className="grid grid-cols-1 lg:grid-cols-5 gap-0 lg:gap-0 lg:divide-x lg:divide-border/20">

              {/* Left column: Chart + Technicals + Conviction (2/5) */}
              <div className="lg:col-span-2 px-5 lg:px-5 py-4 space-y-5 lg:border-r-0">
                {/* Mini chart */}
                <div className="rounded-xl overflow-hidden border border-border/15 bg-muted/5">
                  <PriceChart ticker={row.ticker} height={140} />
                </div>

                {/* Technical Signals */}
                <TechnicalPanel ticker={row.ticker} />

                {/* Qué hizo las otras veces que estuvo así */}
                <TasaBase
                  frase={row.tasa_base_frase}
                  n={row.tasa_base_n}
                  bimodal={row.tasa_base_bimodal}
                  soporte={row.soporte_frase}
                  soporteAntiguo={row.soporte_antiguo}
                />

                {/* Conviction */}
                <ConvictionPanel row={row} />

                {/* Score breakdown */}
                <ScoreBreakdown row={row} />

                {/* Quick health summary */}
                {(row.roe_pct != null || row.profit_margin_pct != null || row.revenue_growth_pct != null) && (
                  <div>
                    <h4 className="etiqueta-seccion mb-2 flex items-center gap-1.5">
                      <Shield size={12} className="text-emerald-400" />
                      Salud Financiera
                    </h4>
                    <div className="grid grid-cols-3 gap-2">
                      {row.roe_pct != null && (
                        <div className="text-center py-2 px-1 rounded-lg bg-muted/15 border border-border/15">
                          <div className={`text-cuerpo font-bold tabular-nums ${row.roe_pct >= 15 ? 'text-emerald-400' : row.roe_pct < 0 ? 'text-red-400' : 'text-muted-foreground'}`}>
                            {row.roe_pct.toFixed(1)}%
                          </div>
                          <div className="text-micro text-muted-foreground font-medium uppercase">ROE</div>
                        </div>
                      )}
                      {row.profit_margin_pct != null && (
                        <div className="text-center py-2 px-1 rounded-lg bg-muted/15 border border-border/15">
                          <div className={`text-cuerpo font-bold tabular-nums ${row.profit_margin_pct >= 15 ? 'text-emerald-400' : row.profit_margin_pct < 0 ? 'text-red-400' : 'text-muted-foreground'}`}>
                            {row.profit_margin_pct.toFixed(1)}%
                          </div>
                          <div className="text-micro text-muted-foreground font-medium uppercase">Margen</div>
                        </div>
                      )}
                      {row.revenue_growth_pct != null && (
                        <div className="text-center py-2 px-1 rounded-lg bg-muted/15 border border-border/15">
                          <div className={`text-cuerpo font-bold tabular-nums ${row.revenue_growth_pct > 0 ? 'text-emerald-400' : 'text-red-400'}`}>
                            {row.revenue_growth_pct >= 0 ? '+' : ''}{row.revenue_growth_pct.toFixed(1)}%
                          </div>
                          <div className="text-micro text-muted-foreground font-medium uppercase">Revenue</div>
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </div>

              {/* Right column: Thesis (3/5) */}
              <div className="lg:col-span-3 px-5 lg:px-5 py-4 lg:border-t-0 border-t border-border/20">
                {/* Aviso de datos dudosos (verificación de Claude, mismo patrón que LEAPS) */}
                {row.data_warning && (
                  <div className="rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 mb-3 text-mini text-amber-300 flex items-start gap-1.5">
                    <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                    <span><strong>Datos a verificar:</strong> {row.data_warning}</span>
                  </div>
                )}
                <WhyCheap row={row} />
                <InteresCorto row={row} />
                <GrandesInversores row={row} />
                <h4 className="etiqueta-seccion mb-3">Tesis de Inversión</h4>
                <ThesisBody text={thesisText} />
              </div>
            </div>
          </div>
        </PanelAnimado>
    </CapaModal>
  )
}
