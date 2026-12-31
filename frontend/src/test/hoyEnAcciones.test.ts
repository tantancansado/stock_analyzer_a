import { describe, expect, it } from 'vitest'
import { enAcciones, type Cotizaciones } from '@/lib/hoyEnAcciones'

const cot: Cotizaciones = {
  precios: { PAYX: 100, CSPX: 600, AAPL: 200, SGLN: 5000, XYZ: 10 },
  divisas: { PAYX: 'USD', CSPX: 'USD', AAPL: 'USD', SGLN: 'GBp', XYZ: 'CHF' },
  aEur: { EUR: 1, USD: 0.9, GBp: 0.0118 },
}

describe('Qué hacer hoy en acciones y euros', () => {
  it('compra hasta el peso que le toca, en acciones enteras', () => {
    // CSPX: 20 × 600 × 0,9 = 10.800 €; SGLN: 100 × 5.000 × 0,0118 = 5.900 € → total 16.700 €
    const r = enAcciones([{ ticker: 'CSPX', shares: 20 }, { ticker: 'SGLN', shares: 100 }],
      [{ ticker: 'PAYX', pesoPct: 10 }], [], cot, 20)
    expect(r.totalEur).toBeCloseTo(16700)
    // 10 % = 1.670 € → 1.670 / (100 × 0,9) = 18,5 → 18 acciones
    expect(r.compras.PAYX.acciones).toBe(18)
    expect(r.compras.PAYX.importeEur).toBeCloseTo(1620)
  })

  it('si ya tienes parte, compra solo lo que falta; si ya tienes de sobra, nada', () => {
    const base = [{ ticker: 'CSPX', shares: 20 }]
    const algo = enAcciones([...base, { ticker: 'PAYX', shares: 5 }], [{ ticker: 'PAYX', pesoPct: 10 }], [], cot, 20)
    // total 10.800 + 450 = 11.250 → objetivo 1.125 €, tienes 450 → faltan 675 € → 7 acciones
    expect(algo.compras.PAYX.acciones).toBe(7)
    const mucho = enAcciones([...base, { ticker: 'PAYX', shares: 40 }], [{ ticker: 'PAYX', pesoPct: 10 }], [], cot, 20)
    expect(mucho.compras.PAYX.acciones).toBe(0)
  })

  it('vende lo que tienes y lo reparte en la base', () => {
    const r = enAcciones([{ ticker: 'CSPX', shares: 20 }, { ticker: 'AAPL', shares: 10 }], [], ['AAPL', 'BRO'], cot, 20)
    expect(r.ventas.AAPL).toEqual({ acciones: 10, importeEur: 1800 })
    expect(r.ventas.BRO).toBeUndefined()              // no la tienes: no hay nada que vender
    expect(r.aLaBase?.sp500Eur).toBeCloseTo(1440)
    expect(r.aLaBase?.oroEur).toBeCloseTo(360)
  })

  it('sin cambio a euros, no se inventa: queda fuera y se dice', () => {
    const r = enAcciones([{ ticker: 'CSPX', shares: 20 }, { ticker: 'XYZ', shares: 100 }], [], [], cot, 20)
    expect(r.sinPrecio).toEqual(['XYZ'])
    expect(r.totalEur).toBeCloseTo(10800)
  })

  it('las opciones no cuentan como acciones', () => {
    const r = enAcciones([{ ticker: 'CSPX', shares: 20 }, { ticker: 'AAPL', shares: 2, asset_type: 'option' }], [], [], cot, 20)
    expect(r.totalEur).toBeCloseTo(10800)
  })

  it('entre todas las ideas, como mucho la mitad: lo que ya tienes en ellas cuenta', () => {
    // CSPX 10.800 € + AAPL 40 × 180 = 7.200 € → total 18.000 €, tope 9.000 €: caben 1.800 €
    const mias = [{ ticker: 'CSPX', shares: 20 }, { ticker: 'AAPL', shares: 40 }]
    const pide = [{ ticker: 'PAYX', pesoPct: 20 }]
    expect(enAcciones(mias, pide, [], cot, 20).compras.PAYX.acciones).toBe(40)                    // AAPL no es idea de la app
    expect(enAcciones(mias, pide, [], cot, 20, ['PAYX', 'AAPL']).compras.PAYX.acciones).toBe(20)
    expect(enAcciones(mias, pide, ['AAPL'], cot, 20, ['PAYX', 'AAPL']).compras.PAYX.acciones).toBe(40)   // si toca venderla, deja sitio
    const lleno = enAcciones([{ ticker: 'CSPX', shares: 20 }, { ticker: 'AAPL', shares: 80 }], pide, [], cot, 20, ['PAYX', 'AAPL'])
    expect(lleno.compras.PAYX).toMatchObject({ acciones: 0, sinHueco: true })
  })

  it('sin cartera, no hay compras en acciones', () => {
    const r = enAcciones([], [{ ticker: 'PAYX', pesoPct: 10 }], [], cot, 20)
    expect(r.compras).toEqual({})
  })
})
