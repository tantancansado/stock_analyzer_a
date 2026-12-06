import { describe, it, expect } from 'vitest'
import { etiquetaDeFecha, isPipelineStale, ultimoCierreExigible } from '@/components/StaleDataBanner'

/**
 * Desde el 6-dic-2026 el cálculo corre de martes a sábado: el cierre del viernes se
 * calcula el sábado. El aviso de «pipeline no ejecutado» mira si está el último
 * cierre que ya debería estar, no cuántas horas tiene el dato, para no saltar cada
 * lunes con el cálculo del sábado, que es el último que hay.
 */
const utc = (s: string) => new Date(s + 'Z')

describe('el último cierre exigible', () => {
  it('el fin de semana y el lunes es el del viernes', () => {
    for (const ahora of ['2026-12-05T18:00:00', '2026-12-06T12:00:00', '2026-12-07T13:59:00']) {
      expect(ultimoCierreExigible(utc(ahora)).toISOString()).toBe('2026-12-04T21:00:00.000Z')
    }
  })

  it('el martes, desde la apertura, es el del lunes', () => {
    expect(ultimoCierreExigible(utc('2026-12-08T14:00:00')).toISOString()).toBe('2026-12-07T21:00:00.000Z')
  })
})

describe('isPipelineStale', () => {
  const sabado = '2026-12-05T01:30:00Z'

  it('el cálculo del sábado no es viejo el lunes', () => {
    expect(isPipelineStale(sabado, utc('2026-12-07T20:00:00'))).toBe(false)
  })

  it('sí lo es el martes a la apertura si no ha llegado el del lunes', () => {
    expect(isPipelineStale(sabado, utc('2026-12-08T14:30:00'))).toBe(true)
  })

  it('el sábado por la tarde exige el cierre del viernes', () => {
    expect(isPipelineStale('2026-12-04T07:30:00Z', utc('2026-12-05T15:00:00'))).toBe(true)
  })
})

describe('etiquetaDeFecha', () => {
  it('cuenta los días en el navegador, no con lo que dijo el health al generarse', () => {
    expect(etiquetaDeFecha('2026-12-07', '2026-12-07')).toBe('Datos de hoy')
    expect(etiquetaDeFecha('2026-12-05', '2026-12-06')).toBe('Datos de ayer')
    expect(etiquetaDeFecha('2026-12-05', '2026-12-07')).toBe('Datos de hace 2 días')
  })
})
