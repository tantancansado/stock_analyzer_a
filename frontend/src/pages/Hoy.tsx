import { Link } from 'react-router-dom'
import { ShoppingCart, LogOut, Hand, Wallet, ChevronRight, Check, Scale, Radio } from 'lucide-react'
import { fetchValueOpportunities, fetchPesosValue, fetchResultados, type ValueOpportunity, type PesoIdea, type IdeaReal } from '../api/client'
import { useApi } from '../hooks/useApi'
import TickerLogo from '../components/TickerLogo'
import CarteraFrenteAlSp500 from '../components/CarteraFrenteAlSp500'
import PageHeader from '@/components/PageHeader'
import PageShell from '@/components/PageShell'
import SignalBadge, { type TonoSenal } from '../components/SignalBadge'
import { usePersonalPortfolio } from '../context/PersonalPortfolioContext'
import { getValueDecision } from '@/lib/valueDecision'

/**
 * Qué hacer hoy (3-dic-2026): la portada. Comprar, vender y mantener, y si la app
 * funciona. Antes estaba repartido entre el Centro de mando, Mi cartera, Peso en
 * cartera y el briefing. Todo sale de lo publicado (GitHub Pages): las acciones de
 * cada posición tuya, que necesitan tu cartera, siguen en Mi cartera.
 */

const DIAS_VENTA_RECIENTE = 7
const minuscula = (t: string) => t.charAt(0).toLowerCase() + t.slice(1)
const fmtPct = (v: number, signo = true) =>
  `${signo && v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toLocaleString('es-ES', { maximumFractionDigits: 1 })} %`

function Bloque({ icono: Icono, titulo, vacio, children }: {
  readonly icono: typeof ShoppingCart
  readonly titulo: string
  readonly vacio?: string | false
  readonly children?: React.ReactNode
}) {
  return (
    <section className="mb-5">
      <h2 className="flex items-center gap-2 text-cuerpo font-semibold text-foreground mb-2">
        <Icono size={16} className="text-muted-foreground" />{titulo}
      </h2>
      {vacio
        ? <p className="glass rounded-2xl px-4 py-3 text-apoyo text-muted-foreground">{vacio}</p>
        : <ul className="glass rounded-2xl divide-y divide-border/30">{children}</ul>}
    </section>
  )
}

function Fila({ ticker, titulo, texto, cifra, sub, laTienes }: {
  readonly ticker: string; readonly titulo?: string; readonly texto: string; readonly cifra?: string; readonly sub?: string
  /** Tus posiciones (Supabase): con ellas, «si la tienes» pasa a decir que la tienes. */
  readonly laTienes?: TonoSenal | false
}) {
  return (
    <li>
      <Link to="/value" className="flex items-start gap-3 px-4 py-3 hover:bg-muted/20 transition-colors">
        <TickerLogo ticker={ticker} size="sm" className="mt-0.5 shrink-0" />
        <div className="min-w-0 flex-1">
          <div className="flex items-baseline justify-between gap-3">
            <span className="min-w-0 truncate">
              <span className="font-mono font-bold text-cuerpo text-foreground">{ticker}</span>
              {titulo && <span className="text-mini text-muted-foreground ml-2">{titulo}</span>}
            </span>
            {cifra && <span className="font-bold text-cuerpo tabular-nums text-foreground shrink-0">{cifra}</span>}
          </div>
          <p className="text-apoyo text-foreground/90 mt-0.5 leading-relaxed">{texto}</p>
          {sub && <p className="text-mini text-muted-foreground mt-0.5">{sub}</p>}
          {laTienes && <div className="mt-1.5"><SignalBadge icon={Check} texto="La tienes" tono={laTienes} tamano="micro" /></div>}
        </div>
      </Link>
    </li>
  )
}

export default function Hoy() {
  const { isOwned } = usePersonalPortfolio()
  const lista = useApi(() => fetchValueOpportunities().then(r => ({ data: r.data.data })), [])
  const pesos = useApi(() => fetchPesosValue().then(d => ({ data: d })).catch(() => ({ data: [] as PesoIdea[] })), [])
  const resultados = useApi(() => fetchResultados().then(d => ({ data: d })).catch(() => ({ data: { reales: null, simulacion: null, modelo: null } })), [])

  const cabecera = { title: 'Qué hacer hoy', subtitle: 'Comprar, vender y mantener, según la regla de Value US' } as const
  if (lista.loading || lista.error) return <PageShell {...cabecera} loading={lista.loading} error={lista.error} />

  const filas: ValueOpportunity[] = lista.data ?? []
  const peso = new Map((pesos.data ?? []).map(p => [p.ticker, p]))
  const prioridad = filas.filter(r => r.value_grupo === 'PRIORIDAD')
  const comprar = prioridad.filter(r => (peso.get(r.ticker)?.peso_objetivo_pct ?? 0) > 0)
  const sinDineroNuevo = prioridad.filter(r => !comprar.includes(r))

  const ideas: IdeaReal[] = resultados.data?.reales?.ideas ?? []
  const generado = resultados.data?.reales?.generado
  const hoy = generado ? new Date(generado) : new Date()
  // La venta más reciente de cada empresa: BRO se vendió el 26-nov y, tras volver a
  // Prioridad, otra vez el 2-dic; dos filas de BRO en «vender» confundían.
  const ventasPorTicker = new Map<string, IdeaReal>()
  for (const i of ideas) {
    if (i.abierta || !i.salida || (hoy.getTime() - new Date(i.salida).getTime()) / 86_400_000 > DIAS_VENTA_RECIENTE) continue
    const previa = ventasPorTicker.get(i.ticker)
    if (!previa || (previa.salida ?? '') < i.salida) ventasPorTicker.set(i.ticker, i)
  }
  const ventas = [...ventasPorTicker.values()].sort((a, b) => (b.salida ?? '').localeCompare(a.salida ?? ''))
  const enLista = new Set(prioridad.map(r => r.ticker))
  const abiertasFuera = ideas.filter(i => i.abierta && !enLista.has(i.ticker))
  const sim = resultados.data?.simulacion
  const modelo = resultados.data?.modelo

  return (
    <>
      <PageHeader {...cabecera} />

      <Bloque icono={ShoppingCart} titulo="Comprar"
              vacio={comprar.length === 0 && 'Hoy no hay nada que comprar: ninguna empresa está a la vez barata frente a su historia y creciendo. Esperar también es una decisión.'}>
        {comprar.map(r => {
          const p = peso.get(r.ticker)
          const pot = r.upside_triangulated_pct
          return (
            <Fila key={r.ticker} ticker={r.ticker} titulo={r.company_name ?? undefined}
                  texto={getValueDecision({ row: r }).headline}
                  cifra={p?.peso_objetivo_pct != null ? `${fmtPct(p.peso_objetivo_pct, false)} de la cartera` : undefined}
                  sub={pot != null ? `Nuestro potencial: ${fmtPct(pot)}` : undefined}
                  laTienes={isOwned(r.ticker) && 'info'} />
          )
        })}
      </Bloque>

      <Bloque icono={LogOut} titulo="Vender, si la tienes"
              vacio={ventas.length === 0 && `Ninguna idea ha recibido señal de venta en los últimos ${DIAS_VENTA_RECIENTE} días.`}>
        {ventas.map(i => (
          <Fila key={`${i.ticker}-${i.entrada}`} ticker={i.ticker} titulo={i.empresa}
                texto={`Toca vender: ${i.motivo_salida ?? 'la regla dice vender'}.`}
                cifra={i.resultado_pct != null ? fmtPct(i.resultado_pct) : undefined}
                sub={`Desde que saltó la idea, el ${new Date(i.entrada).toLocaleDateString('es-ES', { day: 'numeric', month: 'short' })}`}
                laTienes={isOwned(i.ticker) && 'alarma'} />
        ))}
      </Bloque>

      {(sinDineroNuevo.length > 0 || abiertasFuera.length > 0) && (
        <Bloque icono={Hand} titulo="Mantener, si la tienes">
          {sinDineroNuevo.map(r => (
            <Fila key={r.ticker} ticker={r.ticker} titulo={r.company_name ?? undefined}
                  texto={`Sigue en Prioridad, sin dinero nuevo: ${minuscula(peso.get(r.ticker)?.peso_motivo || 'no tiene peso calculado.')}`}
                  laTienes={isOwned(r.ticker) && 'info'} />
          ))}
          {abiertasFuera.map(i => (
            <Fila key={`${i.ticker}-${i.entrada}`} ticker={i.ticker} titulo={i.empresa}
                  texto="Ya no está en Prioridad, pero no tiene motivo de venta: la regla dice mantener."
                  cifra={i.resultado_pct != null ? fmtPct(i.resultado_pct) : undefined} sub="Desde que saltó la idea"
                  laTienes={isOwned(i.ticker) && 'info'} />
          ))}
        </Bloque>
      )}

      <Link to="/position-sizing" className="glass rounded-2xl px-4 py-3 mb-3 flex items-center gap-3 hover:bg-muted/20 transition-colors">
        <Scale size={16} className="text-muted-foreground shrink-0" />
        <span className="flex-1 text-apoyo text-foreground">Lo que no está en ideas: 80 % en un fondo del S&P 500 y 20 % en oro</span>
        <ChevronRight size={16} className="text-muted-foreground" />
      </Link>

      <Link to="/my-portfolio" className="glass rounded-2xl px-4 py-3 mb-5 flex items-center gap-3 hover:bg-muted/20 transition-colors">
        <Wallet size={16} className="text-muted-foreground shrink-0" />
        <span className="flex-1 text-apoyo text-foreground">Tu cartera: qué toca en cada posición que tienes</span>
        <ChevronRight size={16} className="text-muted-foreground" />
      </Link>

      {modelo && modelo.serie.length > 0 && (() => {
        const u = modelo.serie[modelo.serie.length - 1]
        return (
          <Link to="/resultados" className="glass rounded-2xl px-4 py-3 mb-5 flex items-center gap-3 hover:bg-muted/20 transition-colors">
            <Radio size={16} className="text-muted-foreground shrink-0" />
            <span className="flex-1 text-apoyo text-foreground">
              La app seguida al pie de la letra desde el 9 nov: {fmtPct(u.valor - 100)} · el S&P, {fmtPct(u.sp500 - 100)}.
              <span className="block text-mini text-muted-foreground">Se juzga a los 12 meses, con el criterio fijado de antemano.</span>
            </span>
            <ChevronRight size={16} className="text-muted-foreground" />
          </Link>
        )
      })()}

      {sim?.cartera && sim.resumen_cartera && (
        <>
          <CarteraFrenteAlSp500 serie={sim.cartera} resumen={sim.resumen_cartera} empresas={sim.empresas} compacta />
          <Link to="/resultados" className="text-mini font-semibold text-primary hover:underline">Ver cada idea y su resultado →</Link>
        </>
      )}
    </>
  )
}
