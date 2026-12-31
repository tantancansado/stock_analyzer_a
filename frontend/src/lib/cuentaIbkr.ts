/**
 * Lo ganado en la cuenta de IBKR, día a día, y los dividendos de cada año.
 *
 * Sale de dos tablas privadas de Supabase que llena `ibkr_rendimiento.py` con un
 * informe Flex: el valor de la cuenta al cierre de cada día y cada movimiento de
 * dinero. La cartera del último día no sirve para esto: cambia con cada compra y
 * venta, y no dice cuánto se ganó por el camino.
 *
 * Lo ganado un día es lo que sube el valor menos lo que se ingresó ese día (o más
 * lo que se retiró): meter 1.000 € no es ganar 1.000 €. La rentabilidad es la
 * encadenada día a día (la que usan los brókers para que los ingresos no la
 * muevan): lo que entra cuenta desde por la mañana y lo que sale, al cierre. Una
 * retirada restada por la mañana dejaba el día en manos de los euros que quedan:
 * con 42.000 € fuera y 10 € dentro, ganar 5 € ese día salía +100 %.
 */

export interface ValorDiario {
  readonly fecha: string
  readonly total: number
  readonly moneda: string
  readonly sp500: number | null
}

export interface Movimiento {
  readonly id: string
  readonly fecha: string
  readonly tipo: string
  readonly simbolo: string | null
  readonly descripcion?: string | null
  readonly importe: number
  readonly moneda: string
  readonly cambio_a_base: number | null
}

export interface DiaDeCuenta {
  readonly fecha: string
  /** Lo ganado en el año hasta ese día, en la divisa de la cuenta. */
  readonly ganado: number
  /** Lo ganado ese día. */
  readonly dia: number
  /** Rentabilidad del año hasta ese día, en %. */
  readonly rentabilidad: number
  /** Lo que hizo el S&P 500 con dividendos en el año hasta ese día, en %. */
  readonly sp500: number | null
}

export interface Dividendos {
  readonly bruto: number
  /** En positivo: lo que se quedó Hacienda (la de allí). */
  readonly retencion: number
  readonly neto: number
  readonly porMes: readonly number[]
  readonly porEmpresa: readonly { simbolo: string; neto: number }[]
}

export interface AnoDeCuenta {
  readonly ano: number
  readonly moneda: string
  readonly serie: readonly DiaDeCuenta[]
  readonly ganado: number
  readonly rentabilidad: number
  readonly sp500: number | null
  /** Lo ingresado menos lo retirado en el año. */
  readonly aportado: number
  readonly valorFinal: number
  readonly dividendos: Dividendos
  readonly porMes: readonly (number | null)[]
}

/** IBKR lo llama «Deposits & Withdrawals» o «Deposits/Withdrawals» según la versión. */
export const esAportacion = (tipo: string) => /deposit|withdraw/i.test(tipo)
/** Dividendos y pagos en lugar de dividendo (acciones prestadas). */
export const esDividendo = (tipo: string) => /dividend/i.test(tipo)
export const esRetencion = (tipo: string) => /withholding/i.test(tipo)

const enBase = (m: Movimiento, moneda: string) =>
  m.importe * (m.cambio_a_base ?? (m.moneda === moneda ? 1 : NaN))

export function anosConDatos(valores: readonly ValorDiario[]): number[] {
  const dias = new Map<number, number>()
  for (const v of valores) {
    const a = Number(v.fecha.slice(0, 4))
    dias.set(a, (dias.get(a) ?? 0) + 1)
  }
  // El informe trae un año hacia atrás: del anterior llegan los últimos días, que
  // son el punto de partida, no un año que enseñar. El más reciente, siempre.
  return [...dias.keys()].sort((a, b) => b - a).filter((a, i) => i === 0 || (dias.get(a) ?? 0) >= 5)
}

export function anoDeCuenta(valores: readonly ValorDiario[], movimientos: readonly Movimiento[], ano: number): AnoDeCuenta | null {
  const todos = [...valores].sort((a, b) => a.fecha.localeCompare(b.fecha))
  // IBKR da a cero los días de antes de abrir la cuenta: el año empieza al abrirla,
  // también para el S&P, y el último día a cero es el punto de partida.
  const apertura = todos.findIndex(v => v.total > 0)
  if (apertura < 0) return null
  const orden = todos.slice(Math.max(0, apertura - 1))
  const inicio = `${ano}-01-01`, fin = `${ano}-12-31`
  const desde = todos[apertura].fecha
  const delAno = orden.filter(v => v.fecha >= inicio && v.fecha <= fin && v.fecha >= desde)
  if (delAno.length === 0) return null
  const moneda = delAno[delAno.length - 1].moneda
  // El punto de partida: el cierre del último día del año anterior. Sin él, el
  // primer día con datos: contar desde cero daría por ganado todo lo que había.
  const previo = [...orden].reverse().find(v => v.fecha < delAno[0].fecha) ?? null

  const aportaciones = movimientos.filter(m => esAportacion(m.tipo))
  // Un ingreso que no se puede pasar a la divisa de la cuenta saldría como ganancia.
  if (aportaciones.some(m => !Number.isFinite(enBase(m, moneda)))) return null
  // Una cuenta abierta ese primer día empieza en cero: lo que hay es lo que se
  // ingresó más lo ganado ya ese día. Solo si el ingreso explica el valor; si no,
  // es una cuenta de antes y el informe empieza ahí.
  const primero = delAno[0]
  const alAbrir = aportaciones.filter(m => m.fecha <= primero.fecha).reduce((s, m) => s + (enBase(m, moneda) || 0), 0)
  const recienAbierta = previo?.total === 0 || !previo && alAbrir > 0 && Math.abs(primero.total / alAbrir - 1) < 0.2
  let anterior: ValorDiario = recienAbierta ? { ...primero, fecha: '', total: 0 } : previo ?? primero
  let ganado = 0, indice = 1, aportado = 0
  const porMes: (number | null)[] = Array(12).fill(null)
  const serie: DiaDeCuenta[] = []
  for (const v of delAno) {
    // El dinero de un fin de semana cuenta el siguiente día con valor.
    const importes = aportaciones
      .filter(m => m.fecha > anterior.fecha && m.fecha <= v.fecha && (m.fecha >= inicio || recienAbierta))
      .map(m => enBase(m, moneda) || 0)
    const entra = importes.filter(x => x > 0).reduce((s, x) => s + x, 0)
    const sale = -importes.filter(x => x < 0).reduce((s, x) => s + x, 0)
    const flujo = entra - sale
    aportado += flujo
    const base = anterior.total
    const dia = v.total - base - flujo
    const capital = base + entra
    if (capital > 0) indice *= (v.total + sale) / capital
    ganado += dia
    const mes = Number(v.fecha.slice(5, 7)) - 1
    porMes[mes] = (porMes[mes] ?? 0) + dia
    serie.push({ fecha: v.fecha, ganado, dia, rentabilidad: (indice - 1) * 100, sp500: null })
    anterior = v
  }

  // El S&P desde el mismo punto de partida.
  const sp0 = previo?.sp500 ?? delAno.find(v => v.sp500 != null)?.sp500 ?? null
  const conSp = serie.map((d, i) => {
    const sp = delAno[i].sp500
    return sp0 && sp != null ? { ...d, sp500: (sp / sp0 - 1) * 100 } : d
  })

  return {
    ano, moneda, serie: conSp, ganado, rentabilidad: (indice - 1) * 100,
    sp500: conSp[conSp.length - 1].sp500, aportado, valorFinal: delAno[delAno.length - 1].total,
    dividendos: dividendosDelAno(movimientos, ano, moneda), porMes,
  }
}

export function dividendosDelAno(movimientos: readonly Movimiento[], ano: number, moneda: string): Dividendos {
  const delAno = movimientos.filter(m => m.fecha.startsWith(`${ano}-`) && (esDividendo(m.tipo) || esRetencion(m.tipo)))
  let bruto = 0, retencion = 0
  const porMes = Array(12).fill(0)
  const porEmpresa = new Map<string, number>()
  for (const m of delAno) {
    const x = enBase(m, moneda)
    if (!Number.isFinite(x)) continue
    if (esDividendo(m.tipo)) bruto += x
    else retencion -= x
    porMes[Number(m.fecha.slice(5, 7)) - 1] += x
    const s = m.simbolo || 'Otros'
    porEmpresa.set(s, (porEmpresa.get(s) ?? 0) + x)
  }
  return {
    bruto, retencion, neto: bruto - retencion, porMes,
    porEmpresa: [...porEmpresa.entries()].map(([simbolo, neto]) => ({ simbolo, neto })).sort((a, b) => b.neto - a.neto),
  }
}

export interface MesDeOrdenes {
  /** «2026-12» */
  readonly mes: string
  readonly ordenes: number
  /** Lo pagado en comisiones, en positivo y en la divisa de la cuenta. */
  readonly comisiones: number
  /** Órdenes de acciones de menos de 1.500. */
  readonly pequenas: number
  readonly porEmpresa: number
}

/** Una fila por mes, que ya llega contada de `ibkr_rendimiento.py`; el más reciente primero. */
export function ordenesDelAno(movimientos: readonly Movimiento[], ano: number): MesDeOrdenes[] {
  return movimientos
    .filter(m => m.tipo === 'Órdenes del mes' && m.fecha.startsWith(`${ano}-`))
    .flatMap(m => {
      try {
        const c = JSON.parse(m.descripcion ?? '') as { ordenes: number; empresas: number; pequenas: number }
        if (![c.ordenes, c.empresas, c.pequenas].every(Number.isFinite)) return []
        return [{ mes: m.fecha.slice(0, 7), ordenes: c.ordenes, comisiones: -m.importe, pequenas: c.pequenas,
          porEmpresa: c.empresas ? c.ordenes / c.empresas : 0 }]
      } catch { return [] }
    })
    .sort((a, b) => b.mes.localeCompare(a.mes))
}

export interface IdeaPropia {
  readonly simbolo: string
  readonly entra: string
  readonly abierta: boolean
  /** Comprarla el primer día y no tocarla 90 días (%), y el S&P en los mismos días. */
  readonly eleccion: number | null
  readonly eleccion_sp: number | null
  /** Lo ganado operándola, sobre lo más que tuvo invertido (%). */
  readonly sacado: number | null
}

export interface GrupoDeIdeas {
  readonly grupo: string
  readonly ideas: number
  readonly basta: boolean
  readonly mediana: number | null
  readonly le_ganan: number
}

/** Tus ideas, sacadas y medidas por `ideas_propias.py` con tus compras de IBKR. */
export function ideasPropias(movimientos: readonly Movimiento[]): { ideas: IdeaPropia[]; grupos: GrupoDeIdeas[] } {
  const leer = <T,>(m: Movimiento): T | null => { try { return JSON.parse(m.descripcion ?? '') as T } catch { return null } }
  const resumen = movimientos.find(m => m.tipo === 'Resumen de ideas')
  const grupos = resumen ? leer<GrupoDeIdeas[]>(resumen) : null
  return {
    ideas: movimientos.filter(m => m.tipo === 'Idea propia').flatMap(m => leer<IdeaPropia>(m) ?? [])
      .sort((a, b) => b.entra.localeCompare(a.entra)),
    grupos: Array.isArray(grupos) ? grupos : [],
  }
}
