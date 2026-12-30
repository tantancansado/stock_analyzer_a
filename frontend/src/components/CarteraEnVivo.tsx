import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, ReferenceLine } from 'recharts'
import { Target, Clock } from 'lucide-react'
import type { CarteraModelo } from '../api/client'
import CifrasClave from './CifrasClave'
import TickerLogo from './TickerLogo'
import SignalBadge from './SignalBadge'
import TuCuentaFrente from './TuCuentaFrente'

/**
 * La cartera modelo en vivo (cartera_modelo.py, 3-dic-2026): la app seguida al pie de la letra
 * desde el 9-nov-2026. Es lo que decide si el usuario puede fiarse de ella, y el criterio para
 * fiarse se fijó antes de saber el resultado. Cada movimiento quedó apuntado el día que pasó.
 */

const MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic']
const COLOR_APP = 'var(--primary)'
const COLOR_SP = 'var(--muted-foreground)'

function pct(v: number | null | undefined, unidad = '%'): string {
  if (v == null) return '—'
  const r = Math.round(v * 10) / 10
  return `${r > 0 ? '+' : r < 0 ? '−' : ''}${Math.abs(r).toLocaleString('es-ES', { maximumFractionDigits: 1 })} ${unidad}`
}
const fecha = (iso: string, anio = false) => {
  const [a, m, d] = iso.split('-').map(Number)
  return `${d} ${MESES[m - 1]}${anio ? ` ${a}` : ''}`
}

function TooltipVivo({ active, payload }: { active?: boolean; payload?: { payload: CarteraModelo['serie'][number] }[] }) {
  if (!active || !payload?.length) return null
  const p = payload[0].payload
  return (
    <div className="rounded-md border border-border/50 bg-card px-3 py-2 text-mini shadow-sm tabular-nums">
      <div className="text-muted-foreground mb-0.5">{fecha(p.fecha, true)}</div>
      <div className="text-foreground">Cartera modelo: {pct(p.valor - 100)}</div>
      <div className="text-foreground">S&P: {pct(p.sp500 - 100)}</div>
      <div className="text-muted-foreground">{p.en_ideas_pct.toLocaleString('es-ES')}&nbsp;% en ideas</div>
    </div>
  )
}

export default function CarteraEnVivo({ modelo }: { readonly modelo: CarteraModelo }) {
  const ultimo = modelo.serie[modelo.serie.length - 1]
  if (!ultimo) return null
  const c = modelo.criterio
  const progreso = Math.min(100, Math.round((c.dias_en_vivo / 365) * 100))
  const operaciones = [...modelo.operaciones].sort((a, b) => (b.salida ?? b.entrada).localeCompare(a.salida ?? a.entrada))

  return (
    <>
      <p className="text-cuerpo text-muted-foreground leading-relaxed mb-4 max-w-3xl">
        La app seguida al pie de la letra desde el {fecha(modelo.inicio, true)}: cada idea de Prioridad comprada el día
        que entró, con el peso que la app le daba ese día; vendida el día que la regla dijo vender; y el resto en la base
        ({100 - modelo.base_oro_pct}&nbsp;% S&P y {modelo.base_oro_pct}&nbsp;% oro). Cada movimiento quedó apuntado el día que pasó: no se retoca.
      </p>

      <CifrasClave cifras={[
        { etiqueta: 'Cartera modelo', valor: pct(ultimo.valor - 100), sub: `desde el ${fecha(modelo.inicio)}`, tono: ultimo.valor >= ultimo.sp500 ? 'favor' : 'alarma' },
        { etiqueta: 'S&P', valor: pct(ultimo.sp500 - 100), sub: 'en los mismos días' },
        { etiqueta: 'Diferencia tras impuestos', valor: pct(c.ventaja_tras_impuestos_pts, 'puntos'), sub: 'impuesto estimado del 21 % sobre lo ganado al vender' },
      ]} />

      <figure className="glass rounded-2xl p-4 mb-5">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-mini text-muted-foreground mb-1" aria-hidden>
          <span className="flex items-center gap-1.5"><span className="inline-block h-0.5 w-4 rounded-full" style={{ background: COLOR_APP }} />Cartera modelo</span>
          <span className="flex items-center gap-1.5"><span className="inline-block h-0.5 w-4 rounded-full" style={{ background: COLOR_SP }} />S&P</span>
        </div>
        <ResponsiveContainer width="100%" height={200}>
          <LineChart data={modelo.serie} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <XAxis dataKey="fecha" tickFormatter={(v: string) => fecha(v)} minTickGap={40}
                   tick={{ fontSize: 11, fill: 'var(--muted-foreground)' }} axisLine={false} tickLine={false} />
            <YAxis width={36} domain={['auto', 'auto']} tickCount={5} tick={{ fontSize: 11, fill: 'var(--muted-foreground)' }} axisLine={false} tickLine={false} />
            <ReferenceLine y={100} stroke="var(--border)" />
            <Tooltip content={<TooltipVivo />} cursor={{ stroke: 'var(--border)' }} />
            <Line type="monotone" dataKey="sp500" stroke={COLOR_SP} strokeWidth={2} dot={false} isAnimationActive={false} />
            <Line type="monotone" dataKey="valor" stroke={COLOR_APP} strokeWidth={2} dot={false} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
        <figcaption className="text-mini text-muted-foreground mt-1">100 € el {fecha(modelo.inicio)}. Precios sin dividendos en los dos lados.</figcaption>
      </figure>

      <TuCuentaFrente modelo={modelo} />

      <section className="glass rounded-2xl p-4 mb-5">
        <h2 className="flex items-center gap-2 text-cuerpo font-semibold text-foreground mb-2"><Target size={16} className="text-muted-foreground" />Cuándo fiarse de la app</h2>
        <p className="text-apoyo text-foreground/90 leading-relaxed mb-3">{c.texto}</p>
        <div className="h-1.5 w-full rounded-full barra-pista mb-1.5" aria-hidden>
          <div data-sin-brillo className="h-full rounded-full" style={{ width: `${progreso}%`, background: 'var(--primary)' }} />
        </div>
        <p className="text-mini text-muted-foreground mb-2">
          {c.dias_en_vivo} días en vivo de 365 · se juzga el {fecha(c.juzgar_el, true)} · fijado el {fecha(c.fijado_el, true)}, antes de saber el resultado
        </p>
        <p className="text-mini text-muted-foreground leading-relaxed">
          Hoy va {c.ventaja_tras_impuestos_pts >= 0 ? 'por delante' : 'por detrás'} del S&P {pct(Math.abs(c.ventaja_tras_impuestos_pts), 'puntos').replace('+', '')} tras impuestos
          {c.rango_simulacion_12m_pts ? `; la simulación, en 12 meses, iba de ${pct(c.rango_simulacion_12m_pts[0], 'puntos')} a ${pct(c.rango_simulacion_12m_pts[1], 'puntos')} frente al S&P` : ''}.
          Con semanas de historia esto no dice nada: el juicio es a los 12 meses.
        </p>
      </section>

      {modelo.posiciones.length > 0 && (
        <section className="mb-5">
          <h2 className="etiqueta-seccion mb-2">Lo que tiene hoy</h2>
          <ul className="glass rounded-2xl divide-y divide-border/30">
            {modelo.posiciones.map(p => (
              <li key={`${p.ticker}-${p.entrada}`} className="flex items-center gap-3 px-4 py-3">
                <TickerLogo ticker={p.ticker} size="sm" className="shrink-0" />
                <div className="min-w-0 flex-1">
                  <div className="flex items-baseline justify-between gap-3">
                    <span className="font-mono font-bold text-cuerpo text-foreground">{p.ticker}</span>
                    <span className="font-bold text-cuerpo tabular-nums text-foreground">{pct(p.resultado_pct)}</span>
                  </div>
                  <div className="text-mini text-muted-foreground">desde el {fecha(p.entrada)} · {p.peso_hoy_pct.toLocaleString('es-ES')}&nbsp;% de la cartera hoy</div>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="mb-5">
        <h2 className="etiqueta-seccion mb-2">El libro de operaciones</h2>
        <ul className="glass rounded-2xl divide-y divide-border/30">
          {operaciones.map(o => {
            const resultado = o.precio_salida != null ? (o.precio_salida / o.precio_entrada - 1) * 100 : null
            const sinComprar = !o.peso_pct
            return (
              <li key={`${o.ticker}-${o.entrada}`} className="px-4 py-2.5">
                <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
                  <span className="font-mono font-bold text-apoyo text-foreground">{o.ticker}</span>
                  <span className="text-mini text-muted-foreground">
                    {fecha(o.entrada)} {o.salida ? `→ ${fecha(o.salida)}` : ''}
                    {sinComprar ? ' · no se compró (sin peso ese día)' : ` · ${o.peso_pct?.toLocaleString('es-ES')} % al entrar`}
                  </span>
                  {resultado != null && !sinComprar && <span className="text-apoyo font-semibold tabular-nums text-foreground">{pct(resultado)}</span>}
                </div>
                {o.motivo
                  ? <p className="text-mini text-muted-foreground">Vendida: {o.motivo}.</p>
                  : !sinComprar && <div className="mt-1"><SignalBadge icon={Clock} texto="Abierta" tono="info" tamano="micro" /></div>}
              </li>
            )
          })}
        </ul>
      </section>
    </>
  )
}
