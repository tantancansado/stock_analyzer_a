import { describe, it, expect } from 'vitest'
import appSource from '../App.tsx?raw'

const fuentes = import.meta.glob(['../**/*.{ts,tsx}', '!../test/**'], {
  query: '?raw', import: 'default', eager: true,
}) as Record<string, string>

const rutas = new Set([...appSource.matchAll(/<Route\s+path="([^"]+)"/g)].map(m => m[1]))

// Destinos escritos en literal: to="/x", to={`/x?...`}, navigate('/x'), navigate(`/x...`)
const DESTINO = /(?:\bto=\{?|navigate\()\s*[`'"](\/[a-z0-9\-/]*)/gi

describe('los enlaces internos llevan a una página que existe', () => {
  it('ninguno apunta a una ruta que no está en App.tsx', () => {
    // El 14-sep-2026 se retiró /search y se quedaron 34 enlaces a ella en Entry Setup,
    // Cerebro y el Dashboard: el 1-dic, pinchar ADBE llevaba a «página no encontrada».
    const rotos = Object.entries(fuentes).flatMap(([archivo, src]) =>
      [...src.matchAll(DESTINO)]
        .map(m => m[1].replace(/(.)\/$/, '$1'))
        .filter(ruta => !rutas.has(ruta))
        .map(ruta => `${archivo.replace('../', '')}: ${ruta}`))
    expect(rotos).toEqual([])
  })

  it('lee las rutas de verdad', () => {
    expect(rutas.has('/value')).toBe(true)
    expect(rutas.has('/entry-setups')).toBe(true)
  })
})
