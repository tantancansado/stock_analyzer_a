import { describe, expect, it } from 'vitest'
import { anoDeCuenta, anosConDatos, dividendosDelAno, ideasPropias, ordenesDelAno, type Movimiento, type ValorDiario } from '../lib/cuentaIbkr'

const v = (fecha: string, total: number, sp500: number | null = null): ValorDiario => ({ fecha, total, moneda: 'EUR', sp500 })
const m = (id: string, fecha: string, tipo: string, importe: number, extra: Partial<Movimiento> = {}): Movimiento =>
  ({ id, fecha, tipo, simbolo: null, importe, moneda: 'EUR', cambio_a_base: 1, ...extra })

const valores = [
  v('2025-12-31', 10000, 500),
  v('2026-01-02', 10100, 505),
  v('2026-01-05', 11150, 510),
  v('2026-01-06', 11200, 505),
]
const movimientos = [
  // Ingreso en sábado: cuenta el lunes, el siguiente día con valor.
  m('1', '2026-01-03', 'Deposits & Withdrawals', 1000),
  m('2', '2026-01-05', 'Dividends', 15.425, { simbolo: 'ITUB', moneda: 'USD', cambio_a_base: 0.8 }),
  m('3', '2026-01-05', 'Withholding Tax', -2.3125, { simbolo: 'ITUB', moneda: 'USD', cambio_a_base: 0.8 }),
]

describe('anoDeCuenta', () => {
  it('lo ingresado no es ganancia y la rentabilidad no se mueve por ingresar', () => {
    const a = anoDeCuenta(valores, movimientos, 2026)!
    expect(a.serie.map(d => Math.round(d.dia))).toEqual([100, 50, 50])
    expect(a.ganado).toBeCloseTo(200)
    expect(a.aportado).toBe(1000)
    expect(a.valorFinal).toBe(11200)
    const twr = (10100 / 10000) * (11150 / 11100) * (11200 / 11150) - 1
    expect(a.rentabilidad).toBeCloseTo(twr * 100, 6)
    expect(a.sp500).toBeCloseTo(1, 6)
    expect(a.porMes[0]).toBeCloseTo(200)
    expect(a.porMes[1]).toBeNull()
  })

  it('una retirada tampoco es pérdida', () => {
    const conRetirada = [...valores, v('2026-01-07', 10700)]
    const a = anoDeCuenta(conRetirada, [...movimientos, m('4', '2026-01-07', 'Deposits/Withdrawals', -500)], 2026)!
    expect(Math.round(a.serie[a.serie.length - 1].dia)).toBe(0)
    expect(a.aportado).toBe(500)
  })

  it('sin el cierre del año anterior, empieza a contar el primer día y no desde cero', () => {
    const a = anoDeCuenta(valores.slice(1), movimientos, 2026)!
    expect(a.serie[0].ganado).toBe(0)
    expect(a.ganado).toBeCloseTo(100)
  })

  it('vaciar la cuenta un día no convierte unos euros en una rentabilidad enorme', () => {
    const vaciada = [v('2025-12-31', 42000), v('2026-05-13', 10), v('2026-06-01', 15010)]
    const a = anoDeCuenta(vaciada, [
      m('1', '2026-05-13', 'Deposits/Withdrawals', -42410),
      m('2', '2026-06-01', 'Deposits/Withdrawals', 15000),
    ], 2026)!
    expect(a.ganado).toBeCloseTo(420)
    expect(a.rentabilidad).toBeCloseTo(1, 6)
  })

  it('una cuenta abierta ese año cuenta desde el primer ingreso, con lo ganado el primer día', () => {
    const nueva = [v('2026-03-09', 1020), v('2026-03-10', 1040)]
    const a = anoDeCuenta(nueva, [m('1', '2026-03-06', 'Deposits/Withdrawals', 1000)], 2026)!
    expect(a.ganado).toBeCloseTo(40)
    expect(a.aportado).toBe(1000)
    expect(a.rentabilidad).toBeCloseTo(4, 6)
  })

  it('los días a cero de antes de abrir la cuenta no cuentan, tampoco para el S&P', () => {
    const a = anoDeCuenta(
      [v('2025-12-31', 0, 400), v('2026-03-06', 0, 500), v('2026-03-09', 1020, 505), v('2026-03-10', 1040, 510)],
      [m('1', '2026-03-06', 'Deposits/Withdrawals', 1000)], 2026)!
    expect(a.serie.map(d => d.fecha)).toEqual(['2026-03-09', '2026-03-10'])
    expect(a.rentabilidad).toBeCloseTo(4, 6)
    expect(a.sp500).toBeCloseTo(2, 6)
  })

  it('un ingreso en otra divisa sin su cambio no sale como ganancia: no se enseña el año', () => {
    const sinCambio = m('9', '2026-01-05', 'Deposits/Withdrawals', 1000, { moneda: 'USD', cambio_a_base: null })
    expect(anoDeCuenta(valores, [sinCambio], 2026)).toBeNull()
  })

  it('un ingreso el primer día del informe no convierte en ganancia lo que ya había', () => {
    const a = anoDeCuenta([v('2026-03-09', 50000), v('2026-03-10', 50500)], [m('1', '2026-03-09', 'Deposits/Withdrawals', 1000)], 2026)!
    expect(a.ganado).toBeCloseTo(500)
    expect(a.rentabilidad).toBeCloseTo(1, 6)
  })

  it('un año sin datos no se inventa', () => {
    expect(anoDeCuenta(valores, movimientos, 2024)).toBeNull()
  })
})

describe('dividendosDelAno', () => {
  it('pasa cada uno a la divisa de la cuenta y separa la retención', () => {
    const d = dividendosDelAno(movimientos, 2026, 'EUR')
    expect(d.bruto).toBeCloseTo(12.34)
    expect(d.retencion).toBeCloseTo(1.85)
    expect(d.neto).toBeCloseTo(10.49)
    expect(d.porMes[0]).toBeCloseTo(10.49)
    expect(d.porEmpresa).toEqual([{ simbolo: 'ITUB', neto: expect.closeTo(10.49, 6) }])
  })
})

describe('ideasPropias', () => {
  it('lee las ideas y el resumen, y lo roto no rompe', () => {
    const idea = { simbolo: 'X', entra: '2026-05-04', abierta: false, eleccion: 5, eleccion_sp: 2, sacado: 1 }
    const grupo = { grupo: 'Todas', ideas: 12, basta: true, mediana: 3, le_ganan: 7 }
    const r = ideasPropias([
      m('idea-X-2026-05-04', '2026-05-04', 'Idea propia', 1, { descripcion: JSON.stringify(idea) }),
      m('idea-Y', '2026-05-05', 'Idea propia', 1, { descripcion: '{' }),
      m('ideas-resumen', '2026-12-31', 'Resumen de ideas', 0, { descripcion: JSON.stringify([grupo]) }),
    ])
    expect(r).toEqual({ ideas: [idea], grupos: [grupo] })
    expect(ideasPropias([])).toEqual({ ideas: [], grupos: [] })
  })
})

describe('ordenesDelAno', () => {
  const mes = (ym: string, importe: number, descripcion: string | null) =>
    m(`ordenes-${ym}`, `${ym}-01`, 'Órdenes del mes', importe, { descripcion })
  it('un mes por fila, el último primero, y lo que no se entiende no sale', () => {
    const filas = [mes('2026-11', -500, '{"ordenes":500,"empresas":25,"pequenas":200}'), mes('2026-12', -300, '{"ordenes":300,"empresas":10,"pequenas":90}'),
      mes('2026-10', -1, null), mes('2025-12', -9, '{"ordenes":1,"empresas":1,"pequenas":0}')]
    expect(ordenesDelAno(filas, 2026)).toEqual([
      { mes: '2026-12', ordenes: 300, comisiones: 300, pequenas: 90, porEmpresa: 30 },
      { mes: '2026-11', ordenes: 500, comisiones: 500, pequenas: 200, porEmpresa: 20 },
    ])
    expect(anoDeCuenta(valores, [...movimientos, ...filas], 2026)).toEqual(anoDeCuenta(valores, movimientos, 2026))
  })
})

describe('anosConDatos', () => {
  it('los últimos días del año anterior son el punto de partida, no un año', () => {
    expect(anosConDatos(valores)).toEqual([2026])
    const conAnoEntero = [...['01-02', '03-02', '06-01', '09-01', '12-30'].map(d => v(`2025-${d}`, 9000)), ...valores]
    expect(anosConDatos(conAnoEntero)).toEqual([2026, 2025])
  })
})
