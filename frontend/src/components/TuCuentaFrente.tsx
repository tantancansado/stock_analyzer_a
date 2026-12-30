import { useMemo } from 'react'
import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, ReferenceLine } from 'recharts'
import type { CarteraModelo } from '../api/client'
import { useCuentaIbkr } from '@/hooks/useCuentaIbkr'
import { tuCuentaFrente, type PuntoFrente } from '@/lib/tuCuentaFrente'
import CifrasClave from './CifrasClave'

/**
 * Tu cuenta junto a la app y al S&P, desde que la cartera modelo empezó (30-dic-2026:
 * lo que hace el usuario y lo que dice la app no son lo mismo, y así se ve quién va
 * ganando). Los datos de la cuenta son privados: sin sesión o sin historial no se pinta.
 */

const MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic']
const LINEAS = [
  { clave: 'sp500', nombre: 'S&P 500', color: 'var(--muted-foreground)', trazo: undefined },
  { clave: 'app', nombre: 'La app', color: 'var(--primary)', trazo: undefined },
  { clave: 'tu', nombre: 'Tu cuenta', color: 'var(--foreground)', trazo: '6 3' },
] as const

function pct(v: number): string {
  const r = Math.round(v * 10) / 10
  return `${r > 0 ? '+' : r < 0 ? '−' : ''}${Math.abs(r).toLocaleString('es-ES', { maximumFractionDigits: 1 })}\u00a0%`
}
const fecha = (iso: string, anio = false) => {
  const [a, m, d] = iso.split('-').map(Number)
  return `${d} ${MESES[m - 1]}${anio ? ` ${a}` : ''}`
}
const mes = (ym: string) => `${MESES[Number(ym.slice(5, 7)) - 1]} ${ym.slice(0, 4)}`

function TooltipFrente({ active, payload }: { active?: boolean; payload?: { payload: PuntoFrente }[] }) {
  if (!active || !payload?.length) return null
  const p = payload[0].payload
  return (
    <div className="rounded-md border border-border/50 bg-card px-3 py-2 text-mini shadow-sm tabular-nums">
      <div className="text-muted-foreground mb-0.5">{fecha(p.fecha, true)}</div>
      {[...LINEAS].reverse().map(l => <div key={l.clave} className="text-foreground">{l.nombre}: {pct(p[l.clave])}</div>)}
    </div>
  )
}

export default function TuCuentaFrente({ modelo }: { readonly modelo: CarteraModelo }) {
  const cuenta = useCuentaIbkr()
  const f = useMemo(() => (cuenta ? tuCuentaFrente(cuenta.valores, cuenta.movimientos, modelo) : null), [cuenta, modelo])
  if (!f) return null
  const u = f.serie[f.serie.length - 1]
  const divisa = f.moneda === 'EUR' ? 'euros' : f.moneda
  return (
    <section className="mb-5" aria-labelledby="tu-cuenta-frente">
      <h2 id="tu-cuenta-frente" className="etiqueta-seccion mb-2">Tu cuenta, frente a la app</h2>
      <CifrasClave cifras={[
        { etiqueta: 'Tu cuenta', valor: pct(u.tu), sub: `desde el ${fecha(f.desde)}, en ${divisa}` },
        { etiqueta: 'La app', valor: pct(u.app), sub: 'en los mismos días' },
        { etiqueta: 'S&P 500', valor: pct(u.sp500), sub: 'con dividendos' },
      ]} />
      <figure className="glass rounded-2xl p-4 mb-3">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-mini text-muted-foreground mb-1" aria-hidden>
          {[...LINEAS].reverse().map(l => (
            <span key={l.clave} className="flex items-center gap-1.5">
              <svg width="16" height="4"><line x1="0" y1="2" x2="16" y2="2" stroke={l.color} strokeWidth="2" strokeDasharray={l.trazo} /></svg>{l.nombre}
            </span>
          ))}
        </div>
        <ResponsiveContainer width="100%" height={200}>
          <LineChart data={f.serie as PuntoFrente[]} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <XAxis dataKey="fecha" tickFormatter={(v: string) => fecha(v)} minTickGap={40}
                   tick={{ fontSize: 11, fill: 'var(--muted-foreground)' }} axisLine={false} tickLine={false} />
            <YAxis width={46} tickFormatter={(v: number) => `${Math.round(v)}\u00a0%`} domain={['auto', 'auto']} tickCount={5}
                   tick={{ fontSize: 11, fill: 'var(--muted-foreground)' }} axisLine={false} tickLine={false} />
            <ReferenceLine y={0} stroke="var(--border)" />
            <Tooltip content={<TooltipFrente />} cursor={{ stroke: 'var(--border)' }} />
            {LINEAS.map(l => (
              <Line key={l.clave} type="monotone" dataKey={l.clave} stroke={l.color} strokeWidth={2} strokeDasharray={l.trazo} dot={false} isAnimationActive={false} />
            ))}
          </LineChart>
        </ResponsiveContainer>
        <figcaption className="text-mini text-muted-foreground mt-1">
          Solo lo ves tú. Lo que ingresas o retiras no cuenta. Los tres van en {divisa}{f.moneda !== 'USD' ? ', así que el cambio del dólar está dentro' : ''}; por
          eso la app sale distinta que en las cifras de arriba, que van en dólares.
        </figcaption>
      </figure>
      <div className="glass rounded-2xl table-x-wrap">
        <table className="w-full text-mini tabular-nums">
          <thead>
            <tr className="text-muted-foreground text-right">
              <th className="px-4 py-2 font-medium text-left">Mes</th>
              <th className="px-4 py-2 font-medium">Tu cuenta</th>
              <th className="px-4 py-2 font-medium">La app</th>
              <th className="px-4 py-2 font-medium">S&P 500</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border/30">
            {[...f.meses].reverse().map(x => (
              <tr key={x.mes} className="text-right text-foreground">
                <td className="px-4 py-2 text-left">{mes(x.mes)}</td>
                <td className="px-4 py-2">{pct(x.tu)}</td>
                <td className="px-4 py-2">{pct(x.app)}</td>
                <td className="px-4 py-2 text-muted-foreground">{pct(x.sp500)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}
