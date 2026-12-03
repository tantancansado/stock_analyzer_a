import { Link, useLocation } from 'react-router-dom'
import { PauseCircle } from 'lucide-react'
import PageHeader from '@/components/PageHeader'
import EmptyState from '../components/EmptyState'

/**
 * Secciones en pausa desde el 3-dic-2026 (MODULOS_DE_TRADER y NUEVAS_LEAPS en los
 * workflows). Medidas, no ganaban, o no son la forma de invertir del usuario. El
 * código sigue ahí; sus datos de entonces, en data/pausado_modulos_trader/. Una ruta
 * vieja enseña esto en lugar de datos congelados o una página rota.
 */

const SECCIONES: Record<string, { titulo: string; por_que: string }> = {
  '/leaps': {
    titulo: 'LEAPS',
    por_que: 'De 44 contratos con 90 días cumplidos, ganaba el 27 % y perdían un 17 % de media; '
      + 'las empresas de debajo, un 5 % de mediana. Las LEAPS que ya tengas se siguen vigilando y avisan por Telegram.',
  },
  '/bounce': {
    titulo: 'Rebotes técnicos',
    por_que: 'De 52 señales, acertaba el 31 % y la mediana perdía un 1,5 %. Son operaciones de días y no es tu forma de invertir.',
  },
  '/entry-setups': {
    titulo: 'Entry setups',
    por_que: 'Patrones de momentum y VCP: no es tu forma de invertir y su escaneo era el trabajo más largo del cálculo diario.',
  },
  '/options': {
    titulo: 'Opciones inusuales',
    por_que: 'Medido el 22 de noviembre, el flujo de opciones es el eco de una caída, no un aviso de nada.',
  },
}

export default function EnPausa() {
  const { pathname } = useLocation()
  const s = SECCIONES[pathname] ?? { titulo: 'Sección en pausa', por_que: 'Esta sección no se está calculando.' }
  return (
    <>
      <PageHeader title={s.titulo} subtitle="En pausa desde el 3 de diciembre de 2026" />
      <div className="glass rounded-2xl">
        <EmptyState
          icon={<PauseCircle size={32} strokeWidth={1.5} />}
          title="No se calcula: medida, no ganaba"
          subtitle={s.por_que}
        />
        <p className="text-mini text-muted-foreground text-center pb-6 px-4">
          Lo que sí funciona está en <Link to="/value" className="underline">Value</Link> y se mide en{' '}
          <Link to="/resultados" className="underline">Resultados</Link>.
        </p>
      </div>
    </>
  )
}
