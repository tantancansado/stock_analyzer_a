/**
 * «Qué hacer hoy» en acciones y euros (4-dic-2026). El peso de cada idea lo da la casa
 * (position_sizer); esto solo lo traduce a tu cartera: cuántas acciones comprar para
 * llegar a ese peso, cuántas vender y cuánto va a la base. Se calcula en el navegador con
 * tus posiciones (Supabase) y los precios de ahora: la cartera no sale de ahí.
 *
 * Sin precio o sin cambio a euros para una posición, no se inventa: queda fuera del total
 * y se dice cuál. Las opciones, los bonos y las preferentes no cuentan (su valor no es
 * acciones × precio).
 */

export interface PosicionPropia {
  ticker: string
  shares: number
  asset_type?: string | null
}

export interface Cotizaciones {
  precios: Record<string, number>
  divisas: Record<string, string>
  /** Cuánto vale en euros una unidad de cada divisa (GBp ya dividido entre 100). */
  aEur: Record<string, number>
}

export interface Compra { acciones: number; importeEur: number; yaTienesEur: number }
export interface Venta { acciones: number; importeEur: number }

export interface EnAcciones {
  totalEur: number
  sinPrecio: string[]
  compras: Record<string, Compra>
  ventas: Record<string, Venta>
  aLaBase: { sp500Eur: number; oroEur: number } | null
}

const esAccion = (p: PosicionPropia) => !p.asset_type || p.asset_type === 'stock'

function valorEur(ticker: string, acciones: number, c: Cotizaciones): number | null {
  const precio = c.precios[ticker]
  const cambio = c.aEur[c.divisas[ticker] ?? '']
  return precio && cambio ? acciones * precio * cambio : null
}

export function enAcciones(
  posiciones: PosicionPropia[],
  compras: { ticker: string; pesoPct: number }[],
  ventas: string[],
  c: Cotizaciones,
  baseOroPct: number,
): EnAcciones {
  const tuyas = new Map<string, number>()
  for (const p of posiciones.filter(esAccion)) tuyas.set(p.ticker, (tuyas.get(p.ticker) ?? 0) + p.shares)

  let totalEur = 0
  const sinPrecio: string[] = []
  for (const [t, n] of tuyas) {
    const v = valorEur(t, n, c)
    if (v == null) sinPrecio.push(t)
    else totalEur += v
  }

  const outCompras: Record<string, Compra> = {}
  if (totalEur > 0) {
    for (const { ticker, pesoPct } of compras) {
      const precio = c.precios[ticker]
      const cambio = c.aEur[c.divisas[ticker] ?? '']
      if (!precio || !cambio || pesoPct <= 0) continue
      const yaTienesEur = valorEur(ticker, tuyas.get(ticker) ?? 0, c) ?? 0
      const faltaEur = Math.max(0, totalEur * pesoPct / 100 - yaTienesEur)
      const acciones = Math.floor(faltaEur / (precio * cambio))
      outCompras[ticker] = { acciones, importeEur: acciones * precio * cambio, yaTienesEur }
    }
  }

  const outVentas: Record<string, Venta> = {}
  let liberadoEur = 0
  for (const t of ventas) {
    const n = tuyas.get(t)
    const v = n ? valorEur(t, n, c) : null
    if (!n || v == null) continue
    outVentas[t] = { acciones: n, importeEur: v }
    liberadoEur += v
  }

  return {
    totalEur, sinPrecio, compras: outCompras, ventas: outVentas,
    aLaBase: liberadoEur > 0
      ? { sp500Eur: liberadoEur * (1 - baseOroPct / 100), oroEur: liberadoEur * baseOroPct / 100 }
      : null,
  }
}

export const euros = (v: number) =>
  `${Math.round(v).toLocaleString('es-ES')} €`
