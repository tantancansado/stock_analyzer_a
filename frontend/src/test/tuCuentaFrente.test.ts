import { describe, expect, it } from 'vitest'
import { tuCuentaFrente } from '../lib/tuCuentaFrente'
import type { ValorDiario } from '../lib/cuentaIbkr'

const v = (fecha: string, total: number, sp500: number | null): ValorDiario => ({ fecha, total, moneda: 'EUR', sp500 })
const m = (fecha: string, valor: number, sp500: number) => ({ fecha, valor, sp500, en_ideas_pct: 20 })

describe('tuCuentaFrente', () => {
  // El dólar sube un 10 % y el S&P, en dólares, no se mueve.
  const valores = [v('2026-11-06', 900, 500), v('2026-11-09', 1000, 500), v('2026-11-30', 1050, 525), v('2026-12-31', 1100, 550), v('2027-01-04', 1155, 550)]
  const modelo = { serie: [m('2026-11-09', 100, 100), m('2026-11-30', 100, 100), m('2026-12-31', 95, 100), m('2027-01-04', 95, 100)] }

  it('los tres empiezan en cero el mismo día y la app se pasa a la divisa de la cuenta', () => {
    const f = tuCuentaFrente(valores, [], modelo)!
    expect(f.desde).toBe('2026-11-09')
    expect(f.serie[0]).toEqual({ fecha: '2026-11-09', tu: 0, app: 0, sp500: 0 })
    const dic = f.serie[2]
    expect(dic.tu).toBeCloseTo(10)
    expect(dic.sp500).toBeCloseTo(10)
    expect(dic.app).toBeCloseTo(4.5)       // -5 % en dólares, +10 % del dólar
  })

  it('cruza el año sin volver a cero y los meses encadenan hasta el total', () => {
    const f = tuCuentaFrente(valores, [], modelo)!
    expect(f.serie[3].tu).toBeCloseTo(15.5)
    expect(f.meses.map(x => x.mes)).toEqual(['2026-11', '2026-12', '2027-01'])
    const total = f.meses.reduce((s, x) => s * (1 + x.tu / 100), 1)
    expect((total - 1) * 100).toBeCloseTo(15.5)
  })

  it('un ingreso no cuenta como ganancia', () => {
    const f = tuCuentaFrente(
      [v('2026-11-09', 1000, 500), v('2026-11-30', 2000, 500)],
      [{ id: '1', fecha: '2026-11-30', tipo: 'Deposits/Withdrawals', simbolo: null, importe: 1000, moneda: 'EUR', cambio_a_base: 1 }],
      modelo)!
    expect(f.serie[1].tu).toBeCloseTo(0)
  })

  it('sin días en común, o sin S&P para el cambio, no se inventa', () => {
    expect(tuCuentaFrente([], [], modelo)).toBeNull()
    expect(tuCuentaFrente(valores.map(x => ({ ...x, sp500: null })), [], modelo)).toBeNull()
  })
})
