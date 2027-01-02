import type { EstadoValue, EstudioNoticias, ValueOpportunity } from '@/api/client'
import { getValueDecision } from './valueDecision'

const primeraMayuscula = (t: string) => t.charAt(0).toUpperCase() + t.slice(1)

/**
 * Lo que la app dice hoy de una empresa del universo. Manda la lista publicada: `value_estado.csv`
 * lleva el grupo que sale de los números, antes del veto de las noticias, y el 2-ene-2027 «¿Y esta?»
 * enseñaba en Prioridad a FICO, BSX y ADBE, vetadas por deterioro.
 */
export function loPublicado(
  estado: EstadoValue, fila: ValueOpportunity | undefined, noticias: EstudioNoticias | null,
): { grupo: 'PRIORIDAD' | 'OBSERVAR' | 'FUERA'; porque: string } {
  if (fila?.value_grupo) return { grupo: fila.value_grupo, porque: getValueDecision({ row: fila }).headline }
  if (estado.motivo_fuera) return { grupo: 'FUERA', porque: `${primeraMayuscula(estado.motivo_fuera)}.` }
  if (!estado.value_grupo) return { grupo: 'FUERA', porque: 'No pasa la puerta de la regla hoy.' }
  if (noticias?.veredicto === 'DETERIORO') {
    return { grupo: 'FUERA', porque: `Por números pasaría la regla, pero las noticias dicen que el negocio está peor. ${noticias.resumen ?? ''}`.trim() }
  }
  return { grupo: 'FUERA', porque: 'Por números pasaría la regla, pero hoy no está en la lista: le falta algún dato con el que comprobarla.' }
}
