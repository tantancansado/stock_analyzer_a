import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Search, Star, Eye, CircleSlash, Loader2 } from 'lucide-react'
import PageHeader from '@/components/PageHeader'
import SignalBadge, { type TonoSenal } from '../components/SignalBadge'
import TickerLogo from '../components/TickerLogo'
import {
  fetchEstadoValue, fetchValueOpportunities, fetchReglaParaCualquiera,
  type VeredictoRegla,
} from '../api/client'
import { getValueDecision } from '@/lib/valueDecision'
import { precio } from '@/lib/moneda'

/**
 * «¿Y esta?» (4-dic-2026): la regla de Value US para cualquier empresa de EE. UU. Las del
 * universo enseñan lo publicado (lo mismo que la lista); las de fuera se calculan en el
 * momento con las cuentas de la SEC (regla_cualquiera.py). El usuario compra cosas que no
 * salen en la app: así sabe qué diría la regla de ellas.
 */

const GRUPO: Record<string, { texto: string; tono: TonoSenal; icono: typeof Star }> = {
  PRIORIDAD: { texto: 'Prioridad', tono: 'favor', icono: Star },
  OBSERVAR: { texto: 'Observar', tono: 'info', icono: Eye },
  FUERA: { texto: 'Fuera de la regla', tono: 'neutro', icono: CircleSlash },
}

const pct = (v: number | null | undefined) =>
  v == null ? '—' : `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toLocaleString('es-ES', { maximumFractionDigits: 1 })} %`
const num = (v: number | null | undefined) => (v == null ? '—' : v.toLocaleString('es-ES', { maximumFractionDigits: 1 }))
const primeraMayuscula = (t: string) => t.charAt(0).toUpperCase() + t.slice(1)

type Resultado =
  | { tipo: 'universo'; ticker: string; grupo: string; porque: string }
  | { tipo: 'calculado'; v: VeredictoRegla }
  | { tipo: 'error'; ticker: string; texto: string }

async function consultar(ticker: string): Promise<Resultado> {
  const [estado, lista] = await Promise.all([
    fetchEstadoValue().catch(() => []),
    fetchValueOpportunities().then(r => r.data.data).catch(() => []),
  ])
  const e = estado.find(x => x.ticker.toUpperCase() === ticker)
  if (e) {
    const fila = lista.find(r => r.ticker.toUpperCase() === ticker)
    const grupo = e.value_grupo || 'FUERA'
    const porque = fila && (grupo === 'PRIORIDAD' || grupo === 'OBSERVAR')
      ? getValueDecision({ row: fila }).headline
      : e.motivo_fuera ? `${primeraMayuscula(e.motivo_fuera)}.` : 'No pasa la puerta de la regla hoy.'
    return { tipo: 'universo', ticker, grupo, porque }
  }
  try {
    return { tipo: 'calculado', v: await fetchReglaParaCualquiera(ticker) }
  } catch {
    return { tipo: 'error', ticker, texto: 'Ahora no se ha podido calcular. Prueba en un rato.' }
  }
}

function Insignia({ grupo }: { readonly grupo: string | null }) {
  const g = GRUPO[grupo ?? '']
  return g ? <SignalBadge icon={g.icono} texto={g.texto} tono={g.tono} /> : null
}

function Dato({ etiqueta, valor }: { readonly etiqueta: string; readonly valor: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-1.5">
      <dt className="text-apoyo text-muted-foreground">{etiqueta}</dt>
      <dd className="text-apoyo font-semibold tabular-nums text-foreground">{valor}</dd>
    </div>
  )
}

export default function Consulta() {
  const [params, setParams] = useSearchParams()
  const [texto, setTexto] = useState(params.get('t') ?? '')
  const [cargando, setCargando] = useState(false)
  const [res, setRes] = useState<Resultado | null>(null)

  useEffect(() => {
    const t = (params.get('t') ?? '').trim().toUpperCase()
    if (!t) return
    let vivo = true
    setCargando(true)
    setRes(null)
    consultar(t).then(r => { if (vivo) { setRes(r); setCargando(false) } })
    return () => { vivo = false }
  }, [params])

  const enviar = (ev: React.FormEvent) => {
    ev.preventDefault()
    const t = texto.trim().toUpperCase()
    if (t) setParams({ t })
  }

  return (
    <>
      <PageHeader title="¿Y esta?" subtitle="Lo que diría la regla de Value US de cualquier empresa de EE. UU." />

      <form onSubmit={enviar} className="glass rounded-2xl p-3 mb-5 flex flex-col sm:flex-row sm:flex-wrap sm:items-center gap-2">
        <label htmlFor="ticker-consulta" className="sr-only">Ticker</label>
        <input id="ticker-consulta" value={texto} onChange={e => setTexto(e.target.value)} placeholder="Ticker, por ejemplo NKE"
               autoCapitalize="characters" autoComplete="off" spellCheck={false}
               className="w-full sm:flex-1 sm:min-w-[12rem] bg-transparent border border-border/50 rounded-lg px-3 py-2 text-cuerpo font-mono uppercase text-foreground placeholder:normal-case placeholder:font-sans placeholder:text-muted-foreground" />
        <button type="submit" className="filter-btn active inline-flex items-center justify-center gap-1.5 w-full sm:w-auto" disabled={cargando}>
          {cargando ? <Loader2 size={12} className="animate-spin" /> : <Search size={12} />}Pasarla por la regla
        </button>
      </form>

      {cargando && <p className="text-apoyo text-muted-foreground">Leyendo sus cuentas en la SEC y su precio de hoy…</p>}

      {res?.tipo === 'universo' && (
        <section className="glass rounded-2xl p-4">
          <div className="flex flex-wrap items-center gap-3 mb-2">
            <TickerLogo ticker={res.ticker} size="sm" />
            <span className="font-mono font-bold text-cuerpo text-foreground">{res.ticker}</span>
            <Insignia grupo={res.grupo} />
          </div>
          <p className="text-apoyo text-foreground/90 leading-relaxed mb-2">{res.porque}</p>
          <p className="text-mini text-muted-foreground">
            Está en el universo: es lo publicado hoy, con el estudio de las noticias. <Link to="/value" className="underline">Ver en Value</Link>
          </p>
        </section>
      )}

      {res?.tipo === 'calculado' && (
        <section className="glass rounded-2xl p-4">
          <div className="flex flex-wrap items-center gap-3 mb-2">
            <TickerLogo ticker={res.v.ticker} size="sm" />
            <span className="min-w-0">
              <span className="font-mono font-bold text-cuerpo text-foreground">{res.v.ticker}</span>
              {res.v.nombre && <span className="text-mini text-muted-foreground ml-2">{res.v.nombre}</span>}
            </span>
            <Insignia grupo={res.v.grupo} />
            {res.v.precio != null && <span className="ml-auto text-apoyo tabular-nums text-muted-foreground">{precio(res.v.precio, res.v.ticker)}</span>}
          </div>
          <p className="text-apoyo text-foreground/90 leading-relaxed">{primeraMayuscula(res.v.porque)}.</p>
          {res.v.a_falta_del_estudio && (
            <p className="text-mini text-muted-foreground mt-1">
              A falta del estudio de las noticias (por qué ha caído y si es deterioro), que la app solo hace para las de la lista.
            </p>
          )}
          {!!res.v.falta?.length && (
            <>
              <p className="text-apoyo font-semibold text-foreground mt-3 mb-1">Le falta</p>
              <ul className="list-disc pl-5 space-y-0.5 text-apoyo text-foreground/90">
                {res.v.falta.map(f => <li key={f}>{primeraMayuscula(f)}</li>)}
              </ul>
            </>
          )}
          {res.v.datos && (
            <dl className="mt-3 divide-y divide-border/30">
              <Dato etiqueta="Ventas del último ejercicio" valor={pct(res.v.datos.ventas_anual_pct)} />
              <Dato etiqueta="Ventas del último trimestre, frente al de hace un año" valor={pct(res.v.datos.ventas_trimestre_pct)} />
              <Dato etiqueta="PER de hoy" valor={num(res.v.datos.per_hoy)} />
              <Dato etiqueta="Su PER medio en sus últimos años" valor={num(res.v.datos.per_media)} />
              <Dato etiqueta="Nuestro recorrido (P/E y caja libre)" valor={pct(res.v.recorrido_pct)} />
              <Dato etiqueta="Hasta el objetivo de los analistas" valor={pct(res.v.datos.analistas_pct)} />
            </dl>
          )}
          {res.v.fuente && <p className="text-mini text-muted-foreground mt-3">{res.v.fuente}</p>}
        </section>
      )}

      {res?.tipo === 'error' && (
        <p className="glass rounded-2xl px-4 py-3 text-apoyo text-muted-foreground">{res.ticker}: {res.texto}</p>
      )}
    </>
  )
}
