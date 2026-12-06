import { useEffect, useState } from 'react'
import { AlertCircle, AlertTriangle } from 'lucide-react'
import { fetchPipelineStatus, fetchPipelineHealth } from '../api/client'
import type { PipelineStatus, PipelineHealth } from '../api/client'

// ── Helpers ───────────────────────────────────────────────────────────────────

function daysSince(isoDate: string): number {
  return (Date.now() - new Date(isoDate).getTime()) / (1000 * 60 * 60 * 24)
}

// Viejo = anterior al último cierre de Wall Street que ya debería estar calculado:
// las 21:00 UTC del último día laborable, con margen hasta la apertura del día
// siguiente (los cuatro avisos del cálculo diario acaban antes). Desde el 6-dic-2026
// el cierre del viernes se calcula el sábado, y el lunes ese dato es el último que
// hay: con «más de día y medio» el aviso habría salido cada lunes.
const MARGEN_TRAS_EL_CIERRE_H = 17

export function ultimoCierreExigible(ahora: Date = new Date()): Date {
  const t = new Date(ahora.getTime() - MARGEN_TRAS_EL_CIERRE_H * 3600_000)
  const cierre = new Date(Date.UTC(t.getUTCFullYear(), t.getUTCMonth(), t.getUTCDate(), 21))
  if (cierre > t) cierre.setUTCDate(cierre.getUTCDate() - 1)
  while (cierre.getUTCDay() === 0 || cierre.getUTCDay() === 6) cierre.setUTCDate(cierre.getUTCDate() - 1)
  return cierre
}

export function isPipelineStale(lastRun: string, ahora: Date = new Date()): boolean {
  return new Date(lastRun) < ultimoCierreExigible(ahora)
}

function daysLabel(isoDate: string): string {
  const d = Math.floor(daysSince(isoDate))
  if (d === 0) return 'hoy'
  if (d === 1) return 'ayer'
  return `hace ${d} días`
}

const dias = (n: number) => `${n} ${n === 1 ? 'día' : 'días'}`

export function etiquetaDeFecha(fecha: string | null | undefined, hoy: string): string {
  if (!fecha) return 'Datos al día'
  const n = Math.round((Date.parse(hoy) - Date.parse(fecha.slice(0, 10))) / 86400_000)
  if (n <= 0) return 'Datos de hoy'
  if (n === 1) return 'Datos de ayer'
  return `Datos de hace ${n} días`
}

function formatDate(isoDate: string): string {
  return new Date(isoDate).toLocaleDateString('es-ES', {
    weekday: 'short', month: 'short', day: 'numeric',
    hour: '2-digit', minute: '2-digit', timeZone: 'UTC',
  }) + ' UTC'
}

function formatDateShort(isoDate: string): string {
  return new Date(isoDate + 'T12:00:00Z').toLocaleDateString('es-ES', {
    weekday: 'short', day: 'numeric', month: 'short',
  })
}

// ── Module-level caches ───────────────────────────────────────────────────────

let _statusCache: PipelineStatus | null | undefined = undefined
let _healthCache: PipelineHealth | null | undefined = undefined

export function usePipelineStatus() {
  const [status, setStatus] = useState<PipelineStatus | null | undefined>(_statusCache)
  useEffect(() => {
    if (_statusCache !== undefined) return
    fetchPipelineStatus().then(s => { _statusCache = s; setStatus(s) })
  }, [])
  if (!status) return null
  return { status, stale: isPipelineStale(status.last_run), label: daysLabel(status.last_run) }
}

export function usePipelineHealth() {
  const [health, setHealth] = useState<PipelineHealth | null | undefined>(_healthCache)
  useEffect(() => {
    if (_healthCache !== undefined) return
    fetchPipelineHealth().then(h => { _healthCache = h; setHealth(h) })
  }, [])
  return health ?? null
}

// ── Component ─────────────────────────────────────────────────────────────────

const ACTIONS_URL = 'https://github.com/tantancansado/stock_analyzer_a/actions/workflows/daily-analysis.yml'

interface StaleDataBannerProps {
  /** Module name from pipeline_health.json (e.g. "cerebro", "value_us") */
  module?: string
  /** Legacy: explicit date override — use module instead */
  dataDate?: string | null
  className?: string
}

export default function StaleDataBanner({ module, dataDate, className = '' }: StaleDataBannerProps) {
  const pipelineInfo = usePipelineStatus()
  const health = usePipelineHealth()

  // ── Case 1: module-aware mode ────────────────────────────────────────────
  if (module && health) {
    const mod = health.modules[module]
    const today = new Date().toISOString().slice(0, 10)
    const pipelineRanToday = health.pipeline_date === today
    const pipelineRanRecently = !isPipelineStale(health.generated_at)

    // Module is fresh → compact green badge (always visible so user can trust the data)
    if (mod?.status === 'ok') {
      // Decía "Datos en vivo · Actualizado hace 0d · vie, 11 sept": tres formas
      // de contar lo mismo, partidas en dos líneas a 390px. Y "hace 0d" es un
      // sinsentido que salía cuando days_ago era 0 pero la fecha del módulo no
      // coincidía con hoy por zona horaria. Ahora una frase, y la fecha exacta
      // en el tooltip para quien la necesite.
      //
      // Los días se cuentan aquí, no con `days_ago`: ese se calcula al generar el
      // health y vale 0 para siempre, así que el domingo decía «Datos de hoy» de un
      // cálculo del viernes.
      const dateFormatted = mod.date ? formatDateShort(mod.date) : ''
      const etiqueta = etiquetaDeFecha(mod.date ?? health.pipeline_date, today)
      // «Todo está bien» no merece una pastilla verde con borde ocupando su
      // propia línea encima del título. Un estado sano se dice en voz baja: un
      // punto y el texto, en gris, del tamaño de un pie de foto. Las pastillas
      // y los recuadros se reservan para cuando el dato SÍ está viejo, que es
      // cuando hace falta que te pares a leer.
      return (
        <div
          title={dateFormatted ? `Último scan: ${dateFormatted}` : undefined}
          className={`inline-flex items-center gap-1.5 text-mini text-muted-foreground mb-3 ${className}`}
        >
          <span className="size-1.5 rounded-full bg-success shrink-0" aria-hidden="true" />
          {etiqueta}
        </div>
      )
    }

    // Pipeline never ran recently → red global warning (not module-specific)
    if (!pipelineRanRecently) {
      const days = Math.floor(daysSince(health.generated_at))
      return (
        <div className={`rounded-xl border px-4 py-3 mb-5 animate-fade-in-up flex items-start gap-3 bg-red-500/8 border-red-500/30 ${className}`}>
          <span className="shrink-0 mt-0.5 relative flex">
            <AlertCircle size={16} className="text-red-400 relative z-10" />
            <AlertCircle size={16} className="text-red-400 absolute inset-0 animate-ping opacity-50" />
          </span>
          <div className="flex-1 min-w-0">
            <div className="text-cuerpo font-bold text-red-400 mb-0.5">
              Pipeline no ejecutado en {dias(days)}
              <span className="font-normal ml-1.5 text-apoyo text-red-300">— datos posiblemente incorrectos</span>
            </div>
            <div className="text-mini text-muted-foreground">Última ejecución: {formatDate(health.generated_at)}</div>
          </div>
          <a href={ACTIONS_URL} target="_blank" rel="noopener noreferrer"
            className="shrink-0 text-mini font-bold px-3 py-1.5 rounded-lg border bg-red-500/15 border-red-500/30 text-red-400 hover:bg-red-500/25 transition-colors">
            Lanzar pipeline →
          </a>
        </div>
      )
    }

    // If today's pipeline hasn't run yet (still overnight / in-progress),
    // don't raise an amber flag per-module — the whole pipeline is simply
    // one cycle behind. The global "pipelineRanRecently" check above
    // already covered the "really stale" case.
    if (!pipelineRanToday) return null

    // Pipeline ran today but this module didn't update → amber warning
    const moduleDate = mod?.date ?? null
    const daysOld = moduleDate ? Math.floor(daysSince(moduleDate)) : null
    return (
      <div className={`rounded-xl border px-4 py-3 mb-5 animate-fade-in-up flex items-start gap-3 bg-amber-500/8 border-amber-500/30 ${className}`}>
        <AlertTriangle size={16} className="text-amber-400 shrink-0 mt-0.5" />
        <div className="flex-1 min-w-0">
          <div className="text-cuerpo font-bold text-amber-400 mb-0.5">
            {mod?.status === 'missing' ? 'Módulo sin datos'
              : mod?.status === 'incompleto' ? 'Datos de hoy, pero incompletos'
              : 'Módulo no actualizado hoy'}
            {daysOld != null && daysOld > 0 && (
              <span className="font-normal ml-1.5 text-apoyo">— última actualización hace {dias(daysOld)}</span>
            )}
          </div>
          <div className="text-mini text-muted-foreground">
            {mod?.status === 'incompleto'
              ? <>El fichero es de hoy, pero le falta <code className="font-mono">{mod.columna_requerida}</code>: algún paso de la cadena no llegó a ejecutarse. Lo que ves está a medias.</>
              : 'El pipeline corrió hoy pero este módulo no generó datos nuevos — puede haber fallado o no tener datos disponibles.'}
          </div>
        </div>
        <a href={ACTIONS_URL} target="_blank" rel="noopener noreferrer"
          className="shrink-0 text-mini font-bold px-3 py-1.5 rounded-lg border bg-amber-500/15 border-amber-500/30 text-amber-400 hover:bg-amber-500/25 transition-colors">
          Ver pipeline →
        </a>
      </div>
    )
  }

  // ── Case 2: legacy date-override or global pipeline check ────────────────
  const checkDate = dataDate || pipelineInfo?.status?.last_run || null
  if (!checkDate) return null

  const days = daysSince(checkDate)
  const stale = isPipelineStale(checkDate)
  if (!stale) return null

  const daysOld = Math.floor(days)
  const isVeryStale = daysOld >= 3

  return (
    <div className={`rounded-xl border px-4 py-3 mb-5 animate-fade-in-up flex items-start gap-3 ${
      isVeryStale ? 'bg-red-500/8 border-red-500/30' : 'bg-amber-500/8 border-amber-500/30'
    } ${className}`}>
      {isVeryStale ? (
        <span className="shrink-0 mt-0.5 relative flex">
          <AlertCircle size={16} className="text-red-400 relative z-10" />
          <AlertCircle size={16} className="text-red-400 absolute inset-0 animate-ping opacity-50" />
        </span>
      ) : (
        <AlertTriangle size={16} className="text-amber-400 shrink-0 mt-0.5" />
      )}
      <div className="flex-1 min-w-0">
        <div className={`text-cuerpo font-bold mb-0.5 ${isVeryStale ? 'text-red-400' : 'text-amber-400'}`}>
          Datos posiblemente desactualizados
          <span className="font-normal ml-1.5 text-apoyo">— última actualización {daysLabel(checkDate)}</span>
        </div>
        {pipelineInfo?.status && (
          <div className="text-mini text-muted-foreground">
            Pipeline ejecutado: {formatDate(pipelineInfo.status.last_run)}
            {isVeryStale && (
              <span className="ml-2 text-red-400 font-semibold">
                · No ejecutado en {dias(daysOld)}
              </span>
            )}
          </div>
        )}
      </div>
      <a href={ACTIONS_URL} target="_blank" rel="noopener noreferrer"
        className={`shrink-0 text-mini font-bold px-3 py-1.5 rounded-lg border transition-colors ${
          isVeryStale
            ? 'bg-red-500/15 border-red-500/30 text-red-400 hover:bg-red-500/25'
            : 'bg-amber-500/15 border-amber-500/30 text-amber-400 hover:bg-amber-500/25'
        }`}>
        Lanzar pipeline →
      </a>
    </div>
  )
}
