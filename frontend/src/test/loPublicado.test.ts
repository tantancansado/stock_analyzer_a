import { describe, it, expect, vi } from 'vitest'
import { loPublicado } from '@/lib/loPublicado'

vi.mock('axios', () => ({ default: { create: vi.fn(() => ({ get: vi.fn(), post: vi.fn(), interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } } })) } }))
vi.mock('@/lib/supabase', () => ({ supabase: { auth: { onAuthStateChange: vi.fn(() => ({ data: { subscription: { unsubscribe: vi.fn() } } })), refreshSession: vi.fn() } } }))

const estado = (value_grupo: string, motivo_fuera = '') => ({ ticker: 'TEST', value_grupo, motivo_fuera })
const fila = (value_grupo: 'PRIORIDAD' | 'OBSERVAR') => ({ ticker: 'TEST', company_name: 'Test', current_price: 100, value_grupo }) as never

describe('loPublicado: manda la lista, no el grupo de antes del veto', () => {
  it('la vetada por las noticias no sale en Prioridad, y dice por qué', () => {
    const r = loPublicado(estado('PRIORIDAD'), undefined, { veredicto: 'DETERIORO', resumen: 'Perdió su posición.' })
    expect(r.grupo).toBe('FUERA')
    expect(r.porque).toContain('las noticias dicen que el negocio está peor. Perdió su posición.')
  })

  it.each([null, { veredicto: 'EVENTO', resumen: 'x' }])('sin veto conocido pero fuera de la lista, tampoco es Prioridad (%o)', noticias => {
    const r = loPublicado(estado('OBSERVAR'), undefined, noticias)
    expect(r.grupo).toBe('FUERA')
    expect(r.porque).toContain('no está en la lista')
  })

  it('en la lista, el grupo es el publicado aunque los números digan otro (sin estudio, Observar)', () => {
    expect(loPublicado(estado('PRIORIDAD'), fila('OBSERVAR'), null).grupo).toBe('OBSERVAR')
    expect(loPublicado(estado('PRIORIDAD'), fila('PRIORIDAD'), null).grupo).toBe('PRIORIDAD')
  })

  it('la que no pasa la puerta dice su motivo', () => {
    expect(loPublicado(estado('', 'ventas cayendo (-2.2%)'), undefined, null)).toEqual({ grupo: 'FUERA', porque: 'Ventas cayendo (-2.2%).' })
    expect(loPublicado(estado(''), undefined, null).porque).toBe('No pasa la puerta de la regla hoy.')
  })
})
