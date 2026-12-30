import { useEffect, useState } from 'react'
import { supabase } from '@/lib/supabase'
import { useAuth } from '@/context/AuthContext'
import type { Movimiento, ValorDiario } from '@/lib/cuentaIbkr'

export interface HistorialCuenta { readonly valores: ValorDiario[]; readonly movimientos: Movimiento[] }

/** El historial de la cuenta de IBKR de quien ha entrado, de sus dos tablas privadas
 *  de Supabase. null sin sesión, sin datos o si falla: quien lo usa no pinta nada. */
export function useCuentaIbkr(): HistorialCuenta | null {
  const { user } = useAuth()
  const [datos, setDatos] = useState<HistorialCuenta | null>(null)

  useEffect(() => {
    if (!user) return
    let vivo = true
    // Lo más reciente primero: el servidor corta en 1.000 filas, unos cuatro años de días.
    Promise.all([
      supabase.from('ibkr_valor_diario').select('fecha,total,moneda,sp500')
        .eq('user_id', user.id).order('fecha', { ascending: false }).limit(1000),
      supabase.from('ibkr_movimientos').select('id,fecha,tipo,simbolo,descripcion,importe,moneda,cambio_a_base')
        .eq('user_id', user.id).order('fecha', { ascending: false }).limit(1000),
    ]).then(([v, m]) => {
      if (!vivo || v.error || m.error) return
      setDatos({
        valores: (v.data ?? []).map(r => ({ ...r, total: Number(r.total), sp500: r.sp500 == null ? null : Number(r.sp500) })),
        movimientos: (m.data ?? []).map(r => ({ ...r, importe: Number(r.importe), cambio_a_base: r.cambio_a_base == null ? null : Number(r.cambio_a_base) })),
      })
    }).catch(() => { /* sin historial, la sección no se pinta */ })
    return () => { vivo = false }
  }, [user])

  return user ? datos : null
}
