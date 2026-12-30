import type { CarteraModelo } from '../api/client'
import { anoDeCuenta, type Movimiento, type ValorDiario } from './cuentaIbkr'

/**
 * Tu cuenta de IBKR, la cartera modelo de la app y el S&P 500, desde el mismo día y
 * en la divisa de la cuenta. La cartera modelo se publica en dólares: comparada tal
 * cual con una cuenta en euros, la subida del dólar parecería mérito de quien invierte.
 *
 * El cambio sale de dividir el S&P de la cuenta (en su divisa) entre el de la cartera
 * modelo (en dólares), que son el mismo SPY los mismos días. El de la cuenta lleva
 * dividendos, así que a la app se le suman de paso los del S&P: es una aproximación,
 * a su favor o en contra por unas décimas al trimestre.
 */
export interface PuntoFrente {
  readonly fecha: string
  /** Rentabilidad desde el primer día, en %. */
  readonly tu: number
  readonly app: number
  readonly sp500: number
}

export interface TuCuentaFrente {
  readonly desde: string
  readonly moneda: string
  readonly serie: readonly PuntoFrente[]
  readonly meses: readonly { mes: string; tu: number; app: number; sp500: number }[]
}

/** La rentabilidad encadenada de todos los años, para cruzar el 1 de enero sin saltos. */
function indicePorDia(valores: readonly ValorDiario[], movimientos: readonly Movimiento[]): Map<string, number> {
  const anos = [...new Set(valores.map(v => Number(v.fecha.slice(0, 4))))].sort((a, b) => a - b)
  const indice = new Map<string, number>()
  let base = 1
  for (const ano of anos) {
    const a = anoDeCuenta(valores, movimientos, ano)
    if (!a) continue
    for (const d of a.serie) indice.set(d.fecha, base * (1 + d.rentabilidad / 100))
    base *= 1 + a.rentabilidad / 100
  }
  return indice
}

export function tuCuentaFrente(
  valores: readonly ValorDiario[], movimientos: readonly Movimiento[], modelo: Pick<CarteraModelo, 'serie'>,
): TuCuentaFrente | null {
  const indice = indicePorDia(valores, movimientos)
  const porFecha = new Map(valores.map(v => [v.fecha, v]))
  // Solo los días que tienen los tres: ninguno se rellena.
  const dias = modelo.serie.flatMap(m => {
    const tu = indice.get(m.fecha), sp = porFecha.get(m.fecha)?.sp500
    return tu && sp ? [{ fecha: m.fecha, tu, sp500: sp, app: m.valor * (sp / m.sp500) }] : []
  })
  if (dias.length < 2) return null
  const cero = dias[0]
  const entre = (a: typeof cero, b: typeof cero) => ({
    tu: (b.tu / a.tu - 1) * 100, app: (b.app / a.app - 1) * 100, sp500: (b.sp500 / a.sp500 - 1) * 100,
  })

  const cierres = new Map<string, typeof cero>()
  for (const d of dias) cierres.set(d.fecha.slice(0, 7), d)
  let anterior = cero
  const meses = [...cierres].map(([mes, d]) => {
    const fila = { mes, ...entre(anterior, d) }
    anterior = d
    return fila
  })

  return {
    desde: cero.fecha, moneda: porFecha.get(cero.fecha)?.moneda ?? '',
    serie: dias.map(d => ({ fecha: d.fecha, ...entre(cero, d) })), meses,
  }
}
