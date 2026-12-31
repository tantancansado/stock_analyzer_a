import { useState } from 'react'
import { History, LineChart as IconoSimulacion, Clock, Radio } from 'lucide-react'
import { BarChart, Bar, Cell, XAxis, YAxis, Tooltip, ResponsiveContainer, ReferenceLine } from 'recharts'
import { fetchResultados, type IdeaReal, type OperacionSimulada, type TramoSimulacion, type SimulacionValue } from '../api/client'
import { useApi } from '../hooks/useApi'
import TickerLogo from '../components/TickerLogo'
import EmptyState from '../components/EmptyState'
import SignalBadge from '../components/SignalBadge'
import CifrasClave from '../components/CifrasClave'
import CarteraFrenteAlSp500 from '../components/CarteraFrenteAlSp500'
import CarteraEnVivo from '../components/CarteraEnVivo'
import { BotonMasDatos, useMasDatos } from '../components/MasDatos'
import PageHeader from '@/components/PageHeader'
import PageShell from '@/components/PageShell'
import { precio } from '@/lib/moneda'
import { cn } from '@/lib/utils'

/**
 * Resultados (3-dic-2026, el usuario: «que pudieran consultarse todas las ideas que
 * hemos sacado y con cuánto porcentaje hemos cerrado»).
 *
 * Dos cosas que no se mezclan nunca: las ideas reales de Prioridad (el registro las
 * abre al publicarse y las cierra cuando la regla dice vender) y la regla de hoy
 * aplicada hacia atrás desde 2021, que es una simulación y lo dice. El porcentaje va
 * en el color del texto; el color lo lleva solo la barra: un dato, un énfasis.
 */

const MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic']

function pct(v: number | null | undefined, unidad = '%'): string {
  if (v == null) return '—'
  const r = Math.round(v * 10) / 10          // -0,03 se lee «0 %», no «−0 %»
  return `${r > 0 ? '+' : r < 0 ? '−' : ''}${Math.abs(r).toLocaleString('es-ES', { maximumFractionDigits: 1 })} ${unidad}`
}

function fecha(iso: string | null, conAnio = false): string {
  if (!iso) return 'hoy'
  const [a, m, d] = iso.split('-').map(Number)
  return `${d} ${MESES[m - 1]}${conAnio ? ` ${a}` : ''}`
}

function mes(ym: string | null): string {
  if (!ym) return 'hoy'
  const [a, m] = ym.split('-').map(Number)
  return `${MESES[m - 1]} ${a}`
}

function Barra({ valor, escala }: { readonly valor: number | null; readonly escala: number }) {
  if (valor == null || !escala) return null
  const ancho = Math.min(Math.abs(valor) / escala, 1) * 50
  return (
    <div className="relative h-1.5 w-full rounded-full barra-pista" aria-hidden>
      <div className="absolute inset-y-0 left-1/2 w-px bg-border" />
      <div
        data-sin-brillo
        className="absolute inset-y-0 rounded-full"
        style={{ left: valor >= 0 ? '50%' : `${50 - ancho}%`, width: `${ancho}%`, background: valor >= 0 ? 'var(--success)' : 'var(--danger)' }}
      />
    </div>
  )
}

function FilaIdea({ idea, escala, avanzada }: { readonly idea: IdeaReal; readonly escala: number; readonly avanzada: boolean }) {
  return (
    <li className="px-4 py-3">
      <div className="flex items-start gap-3">
        <TickerLogo ticker={idea.ticker} size="sm" className="mt-0.5 shrink-0" />
        <div className="min-w-0 flex-1 space-y-1.5">
          <div className="flex items-baseline justify-between gap-3">
            <span className="min-w-0 truncate">
              <span className="font-mono font-bold text-cuerpo text-foreground">{idea.ticker}</span>
              <span className="text-mini text-muted-foreground ml-2">{idea.empresa}</span>
            </span>
            <span className="font-bold text-cuerpo tabular-nums text-foreground shrink-0">{pct(idea.resultado_pct)}</span>
          </div>
          <Barra valor={idea.resultado_pct} escala={escala} />
          <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 text-mini text-muted-foreground">
            <span>
              {fecha(idea.entrada)} → {idea.abierta ? 'hoy' : fecha(idea.salida)} · {idea.dias} {idea.dias === 1 ? 'día' : 'días'}
            </span>
            <span className="tabular-nums">S&P {pct(idea.sp500_pct)}</span>
          </div>
          {idea.abierta
            ? <SignalBadge icon={Clock} texto="Sigue abierta" tono="info" tamano="micro" />
            : idea.motivo_salida && <p className="text-mini text-muted-foreground leading-relaxed">Vendida: {idea.motivo_salida}.</p>}
          {avanzada && (
            <p className="text-mini text-muted-foreground tabular-nums">
              {precio(idea.precio_entrada, idea.ticker)} → {precio(idea.precio_salida, idea.ticker)}
              {idea.abierta && ' (precio de hoy)'}
              {idea.puede_doblar && ' · entró por «puede doblar»'}
            </p>
          )}
        </div>
      </div>
    </li>
  )
}

function IdeasReales({ ideas, resumen, avanzada }: {
  readonly ideas: IdeaReal[]
  readonly resumen: { cerradas: number; abiertas: number; ganadoras: number; le_ganan_al_sp500: number; resultado_medio_pct: number | null; sp500_medio_pct: number | null }
  readonly avanzada: boolean
}) {
  const escala = Math.max(5, ...ideas.map(i => Math.abs(i.resultado_pct ?? 0)))
  const cerradas = ideas.filter(i => !i.abierta).sort((a, b) => (b.salida ?? '').localeCompare(a.salida ?? ''))
  const abiertas = ideas.filter(i => i.abierta).sort((a, b) => b.entrada.localeCompare(a.entrada))
  const medio = resumen.resultado_medio_pct
  return (
    <>
      <CifrasClave cifras={[
        { etiqueta: 'Ideas cerradas', valor: resumen.cerradas, sub: `${resumen.abiertas} siguen abiertas` },
        { etiqueta: 'Cerradas con ganancia', valor: `${resumen.ganadoras} de ${resumen.cerradas}`, sub: `${resumen.le_ganan_al_sp500} le ganan al S&P` },
        { etiqueta: 'Resultado medio', valor: pct(medio), tono: medio == null ? 'apagado' : medio >= 0 ? 'favor' : 'alarma', sub: `S&P en esos días ${pct(resumen.sp500_medio_pct)}` },
      ]} />
      <p className="text-mini text-muted-foreground leading-relaxed mb-4 max-w-3xl">
        Desde el 9 de noviembre de 2026, cuando empezó la regla de hoy. Cada idea entra el día que sale en Prioridad
        y se cierra el día que la regla dice vender. Con semanas de historia esto aún dice poco: una idea se mide a 90 días como mínimo.
      </p>
      {abiertas.length > 0 && (
        <section className="mb-5">
          <h2 className="etiqueta-seccion mb-2">Abiertas</h2>
          <ul className="glass rounded-2xl divide-y divide-border/30">
            {abiertas.map(i => <FilaIdea key={`${i.ticker}-${i.entrada}`} idea={i} escala={escala} avanzada={avanzada} />)}
          </ul>
        </section>
      )}
      <section>
        <h2 className="etiqueta-seccion mb-2">Cerradas</h2>
        {cerradas.length === 0
          ? <div className="glass rounded-2xl"><EmptyState compact title="Aún no se ha cerrado ninguna idea" /></div>
          : (
            <ul className="glass rounded-2xl divide-y divide-border/30">
              {cerradas.map(i => <FilaIdea key={`${i.ticker}-${i.entrada}`} idea={i} escala={escala} avanzada={avanzada} />)}
            </ul>
          )}
      </section>
    </>
  )
}

interface PuntoGrafico extends OperacionSimulada { i: number; frente: number }

function TooltipOperacion({ active, payload }: { active?: boolean; payload?: { payload: PuntoGrafico }[] }) {
  if (!active || !payload?.length) return null
  const o = payload[0].payload
  return (
    <div className="rounded-md border border-border/50 bg-card px-3 py-2 text-mini shadow-sm">
      <div className="font-mono font-bold text-foreground">{o.ticker}</div>
      <div className="text-muted-foreground">{mes(o.entra)} → {mes(o.sale)}</div>
      <div className="tabular-nums text-foreground">Resultado {pct(o.resultado_pct)} · S&P {pct(o.sp500_pct)}</div>
      <div className="tabular-nums text-foreground">Frente al S&P {pct(o.frente, 'puntos')}</div>
    </div>
  )
}

function GraficoOperaciones({ operaciones }: { readonly operaciones: OperacionSimulada[] }) {
  const datos: PuntoGrafico[] = operaciones.map((o, i) => ({ ...o, i, frente: Math.round((o.resultado_pct - o.sp500_pct) * 10) / 10 }))
  // Una marca en el eje por año (la primera operación de cada uno), salvo que quede
  // pegada a la anterior: 2021 y 2024 tienen pocas y los años se montaban.
  const ticks: number[] = []
  for (const d of datos) {
    const nuevoAnio = d.i === 0 || d.entra.slice(0, 4) !== datos[d.i - 1].entra.slice(0, 4)
    if (nuevoAnio && (ticks.length === 0 || d.i - ticks[ticks.length - 1] >= datos.length / 8)) ticks.push(d.i)
  }
  return (
    <figure className="glass rounded-2xl p-4 mb-5">
      <figcaption className="mb-3">
        <span className="text-cuerpo font-semibold text-foreground">Cada operación frente al S&P</span>
        <span className="block text-mini text-muted-foreground">Por fecha de entrada. Hacia arriba, le ganó al S&P en esos mismos meses; hacia abajo, perdió.</span>
      </figcaption>
      <ResponsiveContainer width="100%" height={200}>
        <BarChart data={datos} margin={{ top: 4, right: 4, bottom: 0, left: 0 }} barCategoryGap={1}>
          <XAxis dataKey="i" ticks={ticks} tickFormatter={(v: number) => datos[v]?.entra.slice(0, 4) ?? ''}
                 tick={{ fontSize: 11, fill: 'var(--muted-foreground)' }} axisLine={false} tickLine={false} interval={0} />
          <YAxis tickFormatter={(v: number) => `${v}`} width={32} tick={{ fontSize: 11, fill: 'var(--muted-foreground)' }} axisLine={false} tickLine={false} />
          <ReferenceLine y={0} stroke="var(--border)" />
          <Tooltip content={<TooltipOperacion />} cursor={{ fill: 'color-mix(in oklab, var(--muted-foreground) 12%, transparent)' }} />
          <Bar dataKey="frente" isAnimationActive={false}>
            {datos.map(d => <Cell key={d.i} fill={d.frente >= 0 ? 'var(--success)' : 'var(--danger)'} />)}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
      <p className="text-mini text-muted-foreground mt-1">Puntos porcentuales frente al S&P</p>
    </figure>
  )
}

const cifraTramo = (nombre: string, t: TramoSimulacion | null) => ({
  etiqueta: nombre,
  valor: t ? `${t.le_ganan_al_sp500} de ${t.operaciones}` : '—',
  sub: t ? `le ganan al S&P · mediana ${pct(t.frente_al_sp500_mediana, 'puntos')}` : 'sin operaciones',
})

function Simulacion({ sim, avanzada }: { readonly sim: SimulacionValue; readonly avanzada: boolean }) {
  const { operaciones, resumen, empresas } = sim
  const cerradas = operaciones.filter(o => !o.abierta)
  const abiertas = operaciones.filter(o => o.abierta && o.meses > 0).sort((a, b) => a.resultado_pct - b.resultado_pct)
  const t = resumen.todas
  const escala = Math.max(5, ...operaciones.map(o => Math.abs(o.resultado_pct)))
  return (
    <>
      <p className="text-cuerpo text-muted-foreground leading-relaxed mb-4 max-w-3xl">
        Así habría ido la regla de hoy si hubiera existido desde 2021: cada mes, con lo que se sabía entonces, qué
        habría entrado en Prioridad y con cuánto se habría vendido. Es una simulación, no dinero real.
      </p>
      {sim.cartera && sim.resumen_cartera && (
        <CarteraFrenteAlSp500 serie={sim.cartera} resumen={sim.resumen_cartera} empresas={empresas} aPrueba={sim.laboratorio ?? []} />
      )}
      <h2 className="etiqueta-seccion mb-2">Cada operación por separado</h2>
      <CifrasClave cifras={[
        { etiqueta: 'Operaciones cerradas', valor: t?.operaciones ?? 0, sub: `de ${empresas} empresas` },
        { etiqueta: 'Le ganan al S&P', valor: t ? `${Math.round(t.le_ganan_al_sp500 / t.operaciones * 100)}` : '—', unidad: '%', sub: t ? `${t.le_ganan_al_sp500} de ${t.operaciones}` : undefined },
        { etiqueta: 'Mediana frente al S&P', valor: t ? pct(t.frente_al_sp500_mediana, 'puntos') : '—', tono: !t ? 'apagado' : t.frente_al_sp500_mediana >= 0 ? 'favor' : 'alarma', sub: t ? `por operación, ${t.meses_mediana.toLocaleString('es-ES')} meses de mediana` : undefined },
      ]} />
      <CifrasClave cifras={[cifraTramo('2021-23', resumen['2021-23']), cifraTramo('2024-26', resumen['2024-26'])]} />
      {cerradas.length > 0 && <GraficoOperaciones operaciones={cerradas} />}
      {abiertas.length > 0 && (
        <section className="mb-5">
          <h2 className="etiqueta-seccion mb-1">Siguen abiertas en la simulación</h2>
          <p className="text-mini text-muted-foreground mb-2 max-w-3xl">
            No cuentan arriba porque no se han cerrado, y algunas pierden mucho. La simulación no ve analistas ni noticias,
            así que puede tener abierta alguna que la lista de hoy no tiene.
          </p>
          <ul className="glass rounded-2xl divide-y divide-border/30">
            {abiertas.map(o => (
              <li key={`${o.ticker}-${o.entra}`} className="px-4 py-3 space-y-1.5">
                <div className="flex items-baseline justify-between gap-3">
                  <span className="font-mono font-bold text-cuerpo text-foreground">{o.ticker}</span>
                  <span className="font-bold text-cuerpo tabular-nums text-foreground">{pct(o.resultado_pct)}</span>
                </div>
                <Barra valor={o.resultado_pct} escala={escala} />
                <div className="flex flex-wrap justify-between gap-x-3 text-mini text-muted-foreground">
                  <span>Desde {mes(o.entra)} · {o.meses} {o.meses === 1 ? 'mes' : 'meses'}</span>
                  <span className="tabular-nums">S&P {pct(o.sp500_pct)}</span>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}
      {avanzada && cerradas.length > 0 && (
        <section className="mb-5">
          <h2 className="etiqueta-seccion mb-2">Todas las operaciones cerradas</h2>
          <ul className="glass rounded-2xl divide-y divide-border/30">
            {[...cerradas].reverse().map(o => (
              <li key={`${o.ticker}-${o.entra}`} className="px-4 py-2.5">
                <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
                  <span className="font-mono font-bold text-apoyo text-foreground">{o.ticker}</span>
                  <span className="text-mini text-muted-foreground">{mes(o.entra)} → {mes(o.sale)}</span>
                  <span className="text-apoyo font-semibold tabular-nums text-foreground">{pct(o.resultado_pct)}</span>
                  <span className="text-mini tabular-nums text-muted-foreground">S&P {pct(o.sp500_pct)}</span>
                </div>
                {o.motivo && <p className="text-mini text-muted-foreground">Vendida: {o.motivo}.</p>}
              </li>
            ))}
          </ul>
        </section>
      )}
      <p className="text-mini text-muted-foreground leading-relaxed max-w-3xl">
        Límites: usa las {empresas} empresas que hay hoy en el universo, que son las que han sobrevivido; no tiene los objetivos
        de los analistas ni el estudio de noticias, porque no hay historia de eso; y su valoración propia es una aproximación
        a la de la app. El PER contra su historia y las ventas, que son lo que decide el grupo, cuadran con los de la app.
      </p>
    </>
  )
}

export default function Resultados() {
  const [avanzada, alternar] = useMasDatos('resultados')
  const [pestana, setPestana] = useState<'vivo' | 'reales' | 'simulacion'>('vivo')
  const { data, loading, error } = useApi(() => fetchResultados().then(d => ({ data: d })), [])

  const cabecera = {
    title: 'Resultados',
    subtitle: 'Cada idea de Prioridad: cuándo entró, cuándo se vendió y con cuánto',
  } as const
  if (loading || error) return <PageShell {...cabecera} loading={loading} error={error} />

  const reales = data?.reales
  const simulacion = data?.simulacion
  return (
    <>
      <PageHeader {...cabecera}>
        <BotonMasDatos activo={avanzada} onClick={alternar} />
      </PageHeader>

      <div className="flex gap-1 p-1 mb-5 bg-muted/20 rounded-lg border border-border/30 w-fit">
        {([
          { id: 'vivo' as const, label: 'En vivo', icon: Radio },
          { id: 'reales' as const, label: 'Cada idea', icon: History },
          { id: 'simulacion' as const, label: 'Desde 2021', icon: IconoSimulacion },
        ]).map(({ id, label, icon: Icon }) => (
          <button key={id} type="button" onClick={() => setPestana(id)} className={cn('seg-tab', pestana === id && 'active')}>
            <Icon size={16} />
            {label}
          </button>
        ))}
      </div>

      {pestana === 'vivo' && (data?.modelo && data.modelo.serie.length > 0
        ? <CarteraEnVivo modelo={data.modelo} />
        : <div className="glass rounded-2xl"><EmptyState icon={<Radio size={32} strokeWidth={1.5} />} title="La cartera modelo aún no se ha calculado" subtitle="Sale con el próximo cálculo diario" /></div>)}

      {pestana === 'reales' && (reales && reales.ideas.length > 0
        ? <IdeasReales ideas={reales.ideas} resumen={reales.resumen} avanzada={avanzada} />
        : <div className="glass rounded-2xl"><EmptyState icon={<History size={32} strokeWidth={1.5} />} title="Aún no hay ideas registradas" subtitle="El historial se escribe con el cálculo diario" /></div>)}

      {pestana === 'simulacion' && (simulacion && simulacion.operaciones.length > 0
        ? <Simulacion sim={simulacion} avanzada={avanzada} />
        : <div className="glass rounded-2xl"><EmptyState icon={<IconoSimulacion size={32} strokeWidth={1.5} />} title="La simulación aún no se ha calculado" subtitle="Sale con el próximo cálculo diario" /></div>)}
    </>
  )
}
