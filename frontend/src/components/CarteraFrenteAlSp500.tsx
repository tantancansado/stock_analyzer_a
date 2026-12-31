import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, ReferenceLine } from 'recharts'
import type { CandidataEnPrueba, PuntoCartera, ResumenCartera } from '../api/client'
import CifrasClave from './CifrasClave'

/**
 * «¿Me compensa usar la app frente a comprar el S&P?» (3-dic-2026). La cartera entera
 * siguiendo la app —el peso de la app para cada idea de Prioridad, el resto en el S&P,
 * vendiendo cuando la regla lo dice— contra tenerlo todo en el S&P, las dos desde 100.
 * Es una simulación (simulacion_value.py) y la tarjeta lo dice con sus límites.
 */

const MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic']
const COLOR_APP = 'var(--primary)'
const COLOR_SP = 'var(--muted-foreground)'

const pct = (v: number) => `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toLocaleString('es-ES', { maximumFractionDigits: 1 })} %`
const mes = (ym: string) => { const [a, m] = ym.split('-').map(Number); return `${MESES[m - 1]} ${a}` }

function TooltipCartera({ active, payload }: { active?: boolean; payload?: { payload: PuntoCartera }[] }) {
  if (!active || !payload?.length) return null
  const p = payload[0].payload
  return (
    <div className="rounded-md border border-border/50 bg-card px-3 py-2 text-mini shadow-sm tabular-nums">
      <div className="text-muted-foreground mb-0.5">{mes(p.mes)}</div>
      <div className="text-foreground">Siguiendo la app: {pct(p.app - 100)}</div>
      <div className="text-foreground">Solo el S&P: {pct(p.sp500 - 100)}</div>
      <div className="text-muted-foreground">{p.ideas} {p.ideas === 1 ? 'idea' : 'ideas'} · {p.invertido.toLocaleString('es-ES')}&nbsp;% en ellas</div>
    </div>
  )
}

const puntos = (v: number) => `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toLocaleString('es-ES', { maximumFractionDigits: 1 })} puntos`

export default function CarteraFrenteAlSp500({ serie, resumen, empresas, compacta = false, aPrueba = [] }: {
  readonly serie: PuntoCartera[]
  readonly resumen: ResumenCartera
  readonly empresas: number
  /** En la portada: sin los periodos ni la letra pequeña larga. */
  readonly compacta?: boolean
  /** Las reglas candidatas que compiten en vivo con la de hoy (simulacion_value.laboratorio). */
  readonly aPrueba?: readonly CandidataEnPrueba[]
}) {
  const t = resumen.todo
  if (!t || serie.length < 2) return null
  const ticks: string[] = []
  for (const p of serie) if (p.mes.endsWith('-01') || p === serie[0]) ticks.push(p.mes)
  const ultimo = serie[serie.length - 1]
  const desde = mes(serie[0].mes)

  return (
    <figure className="glass rounded-2xl p-4 mb-5">
      <figcaption className="mb-3">
        <span className="text-cuerpo font-semibold text-foreground">Siguiendo la app frente a comprar solo el S&P</span>
        <span className="block text-mini text-muted-foreground">
          Simulación desde {desde}: el peso de la app en cada idea de Prioridad (entre todas, la mitad como mucho), el resto en la base (80 % S&P y 20 % oro) y vendiendo cuando la regla lo dice.
        </span>
      </figcaption>

      <CifrasClave cifras={[
        { etiqueta: 'Siguiendo la app', valor: pct(t.app.anual_pct), sub: `al año · ${pct(t.app.total_pct)} en total`, tono: t.app.anual_pct >= t.sp500.anual_pct ? 'favor' : 'alarma' },
        { etiqueta: 'Solo el S&P', valor: pct(t.sp500.anual_pct), sub: `al año · ${pct(t.sp500.total_pct)} en total` },
        { etiqueta: 'Peor caída', valor: pct(t.app.peor_caida_pct), sub: `el S&P, ${pct(t.sp500.peor_caida_pct)}` },
      ]} />

      {(t.universo || t.app_neto) && (
        <CifrasClave cifras={[
          ...(t.app_neto ? [{ etiqueta: 'Siguiendo la app, tras impuestos', valor: pct(t.app_neto.anual_pct), sub: 'aprox.: 21 % sobre lo ganado al vender; el S&P sin vender no paga' }] : []),
          ...(t.universo ? [{ etiqueta: 'Todas las del universo por igual', valor: pct(t.universo.anual_pct), sub: 'el mismo sesgo de supervivencia: la diferencia con la app es lo que añade la regla' }] : []),
        ]} />
      )}

      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-mini text-muted-foreground mb-1" aria-hidden>
        <span className="flex items-center gap-1.5"><span className="inline-block h-0.5 w-4 rounded-full" style={{ background: COLOR_APP }} />Siguiendo la app</span>
        <span className="flex items-center gap-1.5"><span className="inline-block h-0.5 w-4 rounded-full" style={{ background: COLOR_SP }} />Solo el S&P</span>
      </div>
      <ResponsiveContainer width="100%" height={compacta ? 170 : 220}>
        <LineChart data={serie} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
          <XAxis dataKey="mes" ticks={ticks} tickFormatter={(v: string) => v.slice(0, 4)} interval={0}
                 tick={{ fontSize: 11, fill: 'var(--muted-foreground)' }} axisLine={false} tickLine={false} />
          <YAxis width={36} domain={[(min: number) => Math.floor(min / 20) * 20, (max: number) => Math.ceil(max / 20) * 20]}
                 tickCount={5} allowDecimals={false} tick={{ fontSize: 11, fill: 'var(--muted-foreground)' }} axisLine={false} tickLine={false} />
          <ReferenceLine y={100} stroke="var(--border)" />
          <Tooltip content={<TooltipCartera />} cursor={{ stroke: 'var(--border)' }} />
          <Line type="monotone" dataKey="sp500" stroke={COLOR_SP} strokeWidth={2} dot={false} isAnimationActive={false} />
          <Line type="monotone" dataKey="app" stroke={COLOR_APP} strokeWidth={2} dot={false} isAnimationActive={false} />
        </LineChart>
      </ResponsiveContainer>
      <p className="text-mini text-muted-foreground mt-1">
        100 € invertidos en {desde} serían hoy {ultimo.app.toLocaleString('es-ES', { maximumFractionDigits: 0 })}&nbsp;€ siguiendo la app
        y {ultimo.sp500.toLocaleString('es-ES', { maximumFractionDigits: 0 })}&nbsp;€ solo con el S&P.
      </p>

      {!compacta && (
        <>
          <div className="mt-4">
            <CifrasClave cifras={(['2021-23', '2024-26', 'ultimos_12_meses'] as const).flatMap(k => {
              const r = resumen[k]
              if (!r) return []
              const neto = r.app_neto ? ` · tras impuestos, ${pct(r.app_neto.anual_pct)}` : ''
              return [{ etiqueta: k === 'ultimos_12_meses' ? 'Últimos 12 meses' : k, valor: pct(r.app.anual_pct), sub: `al año · el S&P, ${pct(r.sp500.anual_pct)}${neto}` }]
            })} />
          </div>
          <p className="text-mini text-muted-foreground leading-relaxed">
            De media iba en ideas el {resumen.invertido_medio_pct.toLocaleString('es-ES')}&nbsp;% del dinero y {resumen.meses_sin_ideas} meses
            no hubo ninguna. Límites: son las {empresas} empresas del universo de hoy, que han sobrevivido (por eso se compara también
            con todas ellas por igual); el impuesto es una aproximación al 21 % y no cuenta lo que tributa vender parte del S&P para
            comprar cada idea; rebalancea cada mes; y no ve analistas ni noticias.
          </p>
          <p className="text-mini text-muted-foreground leading-relaxed mt-2">
            No esperes que se repita sin más. El 31-dic-2026 se pasó la misma regla por otras 736 empresas grandes: en
            2013-20 dio un 6,4&nbsp;% al año tras impuestos frente al 14,5&nbsp;% del S&P, y en 2021-26, un 15,2&nbsp;% frente
            al 13,5&nbsp;%. Comprar barato funciona unos años y otros no.
          </p>
          {aPrueba.map(c => (
            <p key={c.clave} className="text-mini text-muted-foreground leading-relaxed mt-2">
              <span className="text-foreground">A prueba: {c.texto.charAt(0).toLowerCase() + c.texto.slice(1)}.</span>{' '}
              {c.ventaja_pts == null
                ? 'Compite con la regla de hoy desde enero de 2027; aún no hay ningún mes cerrado.'
                : `En ${c.meses} ${c.meses === 1 ? 'mes' : 'meses'}, ${puntos(c.ventaja_pts)} frente a la regla de hoy.`}
              {' '}Solo entrará si en un año le saca 3 puntos.
            </p>
          ))}
        </>
      )}
      {compacta && (
        <p className="text-mini text-muted-foreground leading-relaxed">
          Es una simulación con las empresas de hoy, que han sobrevivido: por eso se compara también con todas ellas por igual.
        </p>
      )}
    </figure>
  )
}
