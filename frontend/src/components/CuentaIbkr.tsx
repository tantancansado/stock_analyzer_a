import { useMemo, useState } from 'react'
import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, ReferenceLine } from 'recharts'
import { Landmark } from 'lucide-react'
import { useCuentaIbkr } from '@/hooks/useCuentaIbkr'
import { precio } from '@/lib/moneda'
import { cn } from '@/lib/utils'
import { anoDeCuenta, anosConDatos, ideasPropias, ordenesDelAno, type GrupoDeIdeas, type IdeaPropia, type MesDeOrdenes, type AnoDeCuenta, type DiaDeCuenta } from '@/lib/cuentaIbkr'
import CifrasClave from './CifrasClave'
import { BotonMasDatos, useMasDatos } from './MasDatos'

/**
 * «Tu cuenta en IBKR»: lo ganado en el año día a día y los dividendos, con los
 * datos de la cuenta y no los de la cartera del último día (`lib/cuentaIbkr.ts`).
 * Los llena `ibkr_rendimiento.py` con un informe Flex en dos tablas privadas de
 * Supabase: solo las lee su dueño, y nada de esto pasa por `docs/` (el repo es
 * público). Sin datos (sin sesión o sin la consulta Flex), no se pinta.
 */

const MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic']
const MESES_LARGOS = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre']
const COLOR_CUENTA = 'var(--primary)'
const COLOR_SP = 'var(--muted-foreground)'

const fecha = (iso: string, conAno = false) => {
  const [a, m, d] = iso.split('-').map(Number)
  return `${d} ${MESES[m - 1]}${conAno ? ` ${a}` : ''}`
}

/** Dinero en la divisa de la cuenta, sin decimales: «+1.234 €», como la portada. */
function importe(x: number, moneda: string, conSigno = false): string {
  const r = Math.round(x)
  const signo = r > 0 && conSigno ? '+' : r < 0 ? '−' : ''
  if (moneda === 'EUR') return `${signo}${Math.abs(r).toLocaleString('es-ES')} €`
  return `${signo}${precio(Math.abs(r), null, moneda, 0)}`
}

function pct(v: number | null | undefined): string {
  if (v == null) return '—'
  const r = Math.round(v * 10) / 10
  return `${r > 0 ? '+' : r < 0 ? '−' : ''}${Math.abs(r).toLocaleString('es-ES', { maximumFractionDigits: 1 })} %`
}

function TooltipGanado({ active, payload, moneda }: { active?: boolean; payload?: { payload: DiaDeCuenta }[]; moneda: string }) {
  if (!active || !payload?.length) return null
  const d = payload[0].payload
  return (
    <div className="rounded-md border border-border/50 bg-card px-3 py-2 text-mini shadow-sm tabular-nums">
      <div className="text-muted-foreground mb-0.5">{fecha(d.fecha, true)}</div>
      <div className="text-foreground">En el año: {importe(d.ganado, moneda, true)}</div>
      <div className="text-muted-foreground">Ese día: {importe(d.dia, moneda, true)}</div>
    </div>
  )
}

function TooltipFrente({ active, payload }: { active?: boolean; payload?: { payload: DiaDeCuenta }[] }) {
  if (!active || !payload?.length) return null
  const d = payload[0].payload
  return (
    <div className="rounded-md border border-border/50 bg-card px-3 py-2 text-mini shadow-sm tabular-nums">
      <div className="text-muted-foreground mb-0.5">{fecha(d.fecha, true)}</div>
      <div className="text-foreground">Tu cuenta: {pct(d.rentabilidad)}</div>
      {d.sp500 != null && <div className="text-foreground">S&P 500: {pct(d.sp500)}</div>}
    </div>
  )
}

const eje = { fontSize: 11, fill: 'var(--muted-foreground)' }

function Detalle({ a }: { readonly a: AnoDeCuenta }) {
  const conSp = a.serie.some(d => d.sp500 != null)
  const meses = a.porMes.map((g, i) => ({ mes: i, ganado: g, dividendos: a.dividendos.porMes[i] })).filter(x => x.ganado != null || x.dividendos)
  return (
    <>
      {conSp && (
        <figure className="glass rounded-2xl p-4">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-mini text-muted-foreground mb-1" aria-hidden>
            <span className="flex items-center gap-1.5"><span className="inline-block h-0.5 w-4 rounded-full" style={{ background: COLOR_CUENTA }} />Tu cuenta</span>
            <span className="flex items-center gap-1.5"><span className="inline-block h-0.5 w-4 rounded-full" style={{ background: COLOR_SP }} />S&P 500</span>
          </div>
          <ResponsiveContainer width="100%" height={180}>
            <LineChart data={a.serie as DiaDeCuenta[]} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
              <XAxis dataKey="fecha" tickFormatter={(v: string) => fecha(v)} minTickGap={40} tick={eje} axisLine={false} tickLine={false} />
              <YAxis width={46} tickFormatter={(v: number) => `${Math.round(v)}\u00a0%`} domain={['auto', 'auto']} tickCount={5} tick={eje} axisLine={false} tickLine={false} />
              <ReferenceLine y={0} stroke="var(--border)" />
              <Tooltip content={<TooltipFrente />} cursor={{ stroke: 'var(--border)' }} />
              <Line type="monotone" dataKey="sp500" stroke={COLOR_SP} strokeWidth={2} dot={false} isAnimationActive={false} />
              <Line type="monotone" dataKey="rentabilidad" stroke={COLOR_CUENTA} strokeWidth={2} dot={false} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
          <figcaption className="text-mini text-muted-foreground mt-1">
            Rentabilidad encadenada día a día: lo que ingresas o retiras no la mueve.
            El S&P 500, con dividendos{a.moneda !== 'USD' ? ` y pasado a ${a.moneda === 'EUR' ? 'euros' : a.moneda}` : ''}, desde el mismo día.
          </figcaption>
        </figure>
      )}

      <section>
        <h3 className="etiqueta-seccion mb-2">Mes a mes</h3>
        <div className="glass rounded-2xl table-x-wrap">
        <table className="w-full text-mini tabular-nums">
          <thead>
            <tr className="text-muted-foreground text-left">
              <th className="px-4 py-2 font-medium">Mes</th>
              <th className="px-4 py-2 font-medium text-right">Ganado</th>
              <th className="px-4 py-2 font-medium text-right">Dividendos netos</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border/30">
            {meses.map(x => (
              <tr key={x.mes}>
                <td className="px-4 py-2 text-foreground">{MESES_LARGOS[x.mes]}</td>
                <td className="px-4 py-2 text-right text-foreground">{x.ganado != null ? importe(x.ganado, a.moneda, true) : '—'}</td>
                <td className="px-4 py-2 text-right text-muted-foreground">{x.dividendos ? importe(x.dividendos, a.moneda) : '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      </section>

      {a.dividendos.porEmpresa.length > 0 && (
        <section>
          <h3 className="etiqueta-seccion mb-2">Dividendos por empresa</h3>
          <ul className="glass rounded-2xl divide-y divide-border/30">
            {a.dividendos.porEmpresa.map(e => (
              <li key={e.simbolo} className="flex items-baseline justify-between gap-3 px-4 py-2.5">
                <span className="font-mono font-bold text-apoyo text-foreground">{e.simbolo}</span>
                <span className="text-apoyo tabular-nums text-foreground">{importe(e.neto, a.moneda)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  )
}

/** Cuánto opera, mes a mes (30-dic-2026, el usuario: «tengo que aprender a hacer menos
 *  operaciones»). Se cuenta, no se puntúa: sin verde ni rojo. */
function TusOperaciones({ meses, moneda }: { readonly meses: readonly MesDeOrdenes[]; readonly moneda: string }) {
  const [ultimo, ...antes] = meses
  const media = (f: (m: MesDeOrdenes) => number) => antes.reduce((s, m) => s + f(m), 0) / antes.length
  const n = (x: number, decimales = 0) => x.toLocaleString('es-ES', { maximumFractionDigits: decimales })
  const nombre = (m: string) => MESES_LARGOS[Number(m.slice(5, 7)) - 1]
  const sub = (texto: string) => (antes.length ? `media de los meses anteriores: ${texto}` : undefined)
  return (
    <section aria-labelledby="tus-operaciones">
      <h3 id="tus-operaciones" className="etiqueta-seccion mb-2">Cuánto operas · {nombre(ultimo.mes)}</h3>
      <CifrasClave cifras={[
        { etiqueta: 'Órdenes', valor: n(ultimo.ordenes), sub: sub(n(media(m => m.ordenes))) },
        { etiqueta: 'Comisiones', valor: importe(ultimo.comisiones, moneda), sub: sub(importe(media(m => m.comisiones), moneda)) },
        { etiqueta: 'Órdenes por empresa', valor: n(ultimo.porEmpresa, 1), sub: sub(n(media(m => m.porEmpresa), 1)) },
      ]} />
      <div className="glass rounded-2xl table-x-wrap">
        <table className="w-full text-mini tabular-nums">
          <thead>
            <tr className="text-muted-foreground text-right">
              <th style={{ letterSpacing: 0 }} className="px-2 py-2 font-medium text-left">Mes</th>
              <th style={{ letterSpacing: 0 }} className="px-2 py-2 font-medium">Órdenes</th>
              <th style={{ letterSpacing: 0 }} className="px-2 py-2 font-medium">Pequeñas</th>
              <th style={{ letterSpacing: 0 }} className="px-2 py-2 font-medium">Por emp.</th>
              <th style={{ letterSpacing: 0 }} className="px-2 py-2 font-medium">Coste</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border/30">
            {meses.map(m => (
              <tr key={m.mes} className="text-right text-foreground">
                <td className="px-2 py-2 text-left">{nombre(m.mes)}</td>
                <td className="px-2 py-2">{n(m.ordenes)}</td>
                <td className="px-2 py-2">{n(m.pequenas)}</td>
                <td className="px-2 py-2">{n(m.porEmpresa, 1)}</td>
                <td className="px-2 py-2">{importe(m.comisiones, moneda)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-mini text-muted-foreground mt-2">
        Coste: lo pagado en comisiones. Pequeñas: órdenes de acciones de menos de 1.500 $, donde la comisión pesa más. Por empresa: cuántas órdenes haces
        de media en cada una; cuanto más alto, más troceas. No cuentan los cambios de divisa, pero su comisión sí.
      </p>
    </section>
  )
}

const conSigno = (x: number) => `${x > 0 ? '+' : ''}${x.toLocaleString('es-ES', { maximumFractionDigits: 1 })}`

/** Qué clase de compras le funciona, sacado solo de sus operaciones (31-dic-2026). Se mide
 *  la elección a 90 días contra el S&P; con menos de diez ideas en un grupo no se dice. */
function LoQueTeFunciona({ ideas, grupos, mas }: { readonly ideas: readonly IdeaPropia[]; readonly grupos: readonly GrupoDeIdeas[]; readonly mas: boolean }) {
  const todas = grupos.find(g => g.grupo === 'Todas')
  const clases = grupos.filter(g => g !== todas && g.basta && g.mediana != null)
  if (!todas?.basta) return null
  return (
    <section aria-labelledby="lo-que-te-funciona">
      <h3 id="lo-que-te-funciona" className="etiqueta-seccion mb-2">Tus ideas, medidas</h3>
      <p className="text-apoyo text-foreground mb-3">
        De {todas.ideas} empresas que compraste hace más de 90 días, {todas.le_ganan} subieron más que el S&P 500 en los
        90 días siguientes.
      </p>
      <ul className="glass rounded-2xl divide-y divide-border/30 text-apoyo">
        {clases.map(g => (
          <li key={g.grupo} className="px-3 py-2.5">
            <p className="text-foreground">{g.grupo}</p>
            <p className="text-mini text-muted-foreground tabular-nums">
              {g.le_ganan} de {g.ideas} le ganaron · lo normal, {conSigno(g.mediana!)} puntos frente al S&P
            </p>
          </li>
        ))}
      </ul>
      <p className="text-mini text-muted-foreground mt-2">
        Sale solo de tus compras de acciones en dólares, sin opciones. Cuenta comprarla el primer día y no tocarla; son
        pocas ideas y es una pista, no una regla.
      </p>
      {mas && (
        <div className="glass rounded-2xl table-x-wrap mt-3">
          <table className="w-full text-mini tabular-nums">
            <thead>
              <tr className="text-muted-foreground text-right">
                {['Empresa', 'A 90 días', 'S&P', 'Sacaste'].map((t, i) => (
                  <th key={t} style={{ letterSpacing: 0 }} className={`px-2 py-2 font-medium ${i ? '' : 'text-left'}`}>{t}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-border/30">
              {ideas.map(i => (
                <tr key={`${i.simbolo}-${i.entra}`} className="text-right text-foreground">
                  <td className="px-2 py-2 text-left">{i.simbolo} <span className="text-muted-foreground">{i.entra.slice(8)}/{i.entra.slice(5, 7)}</span></td>
                  <td className="px-2 py-2">{i.eleccion == null ? 'aún no' : `${conSigno(i.eleccion)} %`}</td>
                  <td className="px-2 py-2">{i.eleccion_sp == null ? '' : `${conSigno(i.eleccion_sp)} %`}</td>
                  <td className="px-2 py-2">{i.sacado == null ? (i.abierta ? 'la tienes' : '') : `${conSigno(i.sacado)} %`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

export default function CuentaIbkr() {
  const datos = useCuentaIbkr()
  const [ano, setAno] = useState<number | null>(null)
  const [mas, alternarMas] = useMasDatos('cuenta-ibkr')

  const anos = useMemo(() => (datos ? anosConDatos(datos.valores) : []), [datos])
  const elegido = ano ?? anos[0] ?? null
  const a = useMemo(() => (datos && elegido ? anoDeCuenta(datos.valores, datos.movimientos, elegido) : null), [datos, elegido])
  const ordenes = useMemo(() => (datos && elegido ? ordenesDelAno(datos.movimientos, elegido) : []), [datos, elegido])
  const propias = useMemo(() => ideasPropias(datos?.movimientos ?? []), [datos])
  if (!a) return null

  const ultimo = a.serie[a.serie.length - 1]
  const d = a.dividendos

  return (
    <section className="space-y-4" aria-labelledby="cuenta-ibkr">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="cuenta-ibkr" className="flex items-center gap-2 text-cuerpo font-semibold text-foreground">
          <Landmark size={16} className="text-muted-foreground" />Tu cuenta en IBKR en {a.ano}
        </h2>
        <div className="flex flex-wrap items-center gap-2">
          {anos.length > 1 && (
            <div className="flex gap-1 p-1 bg-muted/20 rounded-lg border border-border/30">
              {anos.map(x => (
                <button key={x} type="button" onClick={() => setAno(x)} className={cn('seg-tab', x === elegido && 'active')}>{x}</button>
              ))}
            </div>
          )}
          <BotonMasDatos activo={mas} onClick={alternarMas} />
        </div>
      </div>

      <CifrasClave cifras={[
        { etiqueta: 'Ganado en el año', valor: importe(a.ganado, a.moneda, true), sub: 'sin contar lo que ingresaste o retiraste',
          tono: a.ganado >= 0 ? 'favor' : 'alarma' },
        { etiqueta: 'Rentabilidad', valor: pct(a.rentabilidad), sub: a.sp500 != null ? `S&P 500: ${pct(a.sp500)}` : undefined },
        { etiqueta: 'Dividendos', valor: importe(d.neto, a.moneda),
          sub: d.retencion >= 0.5 ? `${importe(d.bruto, a.moneda)} menos ${importe(d.retencion, a.moneda)} de retención` : 'cobrados en el año' },
      ]} />

      <figure className="glass rounded-2xl p-4">
        <ResponsiveContainer width="100%" height={200}>
          <LineChart data={a.serie as DiaDeCuenta[]} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <XAxis dataKey="fecha" tickFormatter={(v: string) => fecha(v)} minTickGap={40} tick={eje} axisLine={false} tickLine={false} />
            <YAxis width={48} tickFormatter={(v: number) => Math.round(v).toLocaleString('es-ES')} domain={['auto', 'auto']} tickCount={5} tick={eje} axisLine={false} tickLine={false} />
            <ReferenceLine y={0} stroke="var(--border)" />
            <Tooltip content={<TooltipGanado moneda={a.moneda} />} cursor={{ stroke: 'var(--border)' }} />
            <Line type="monotone" dataKey="ganado" stroke={COLOR_CUENTA} strokeWidth={2} dot={false} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
        <figcaption className="text-mini text-muted-foreground mt-1">
          Lo ganado en {a.ano}, día a día, hasta el {fecha(ultimo.fecha)}. Sale del valor de la cuenta al cierre de cada
          día según IBKR{a.moneda === 'EUR' ? ', en euros' : ` (${a.moneda})`}, quitando lo que ingresaste o retiraste.
        </figcaption>
      </figure>

      {ordenes.length > 0 && <TusOperaciones meses={ordenes} moneda={a.moneda} />}

      <LoQueTeFunciona {...propias} mas={mas} />

      {mas && <Detalle a={a} />}
    </section>
  )
}
