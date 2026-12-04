import { Link, useLocation } from 'react-router-dom'
import { PauseCircle } from 'lucide-react'
import PageHeader from '@/components/PageHeader'
import EmptyState from '../components/EmptyState'

/**
 * Secciones en pausa. Desde el 3-dic-2026, los módulos de trader (MODULOS_DE_TRADER y
 * NUEVAS_LEAPS en los workflows): medidos, no ganaban, o no son la forma de invertir del
 * usuario. Desde el 4-dic-2026, lo que no decide (LO_QUE_NO_DECIDE): medido, no cambia qué
 * comprar ni cuándo vender. El código sigue ahí; sus datos de entonces, en
 * data/pausado_modulos_trader/ y data/pausado_lo_que_no_decide/. Una ruta vieja enseña esto
 * en lugar de datos congelados o una página rota.
 */

const TRADER = 'En pausa desde el 3 de diciembre de 2026'
const NO_DECIDE = 'En pausa desde el 4 de diciembre de 2026'

const SECCIONES: Record<string, { titulo: string; por_que: string; desde?: string; titular?: string }> = {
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
  '/macro-radar': {
    titulo: 'Macro', desde: NO_DECIDE, titular: 'No se calcula: medido, no decide',
    por_que: 'De 21 correcciones desde 1962, ninguna señal macro estaba encendida en el pico de forma que sirviera, '
      + 'y salir del mercado con ellas ganó menos que quedarse. La app no frena compras por el mercado: '
      + 'el briefing ya te dice cuándo el S&P cae otro 5 %.',
  },
  '/sectors': {
    titulo: 'Sectores', desde: NO_DECIDE, titular: 'No se calcula: medido, no decide',
    por_que: 'La rotación entre sectores no entra en la regla de Value US ni en el peso de cada idea, '
      + 'que ya limita a dos por tipo de negocio.',
  },
  '/bonds': {
    titulo: 'Bonos', desde: NO_DECIDE, titular: 'No se calcula: medido, no decide',
    por_que: 'Lo que no está en ideas va al 80 % en el S&P 500 y al 20 % en oro. Medido desde 2005, '
      + 'los bonos en lugar del oro bajaban la peor caída, pero también la rentabilidad.',
  },
  '/commodities': {
    titulo: 'Materias primas', desde: NO_DECIDE, titular: 'No se calcula: medido, no decide',
    por_que: 'El oro ya está en la base (20 %) por constancia, no por predicción. Elegir otras materias primas '
      + 'por su momento no es tu forma de invertir y no está medido.',
  },
  '/dividend-traps': {
    titulo: 'Dividendos en riesgo', desde: NO_DECIDE, titular: 'No se calcula: medido, no decide',
    por_que: 'La regla de Value US ya descarta lo que empeora (ventas cayendo, beneficio de pico, deterioro en las noticias). '
      + 'Este escáner era de una regla anterior.',
  },
  '/backtest': {
    titulo: 'Backtest', desde: NO_DECIDE, titular: 'Sustituido',
    por_que: 'Medía las señales de reglas anteriores. La regla de hoy, hacia atrás y con sus límites dichos, '
      + 'está en Resultados, en la pestaña «Desde 2021».',
  },
}

export default function EnPausa() {
  const { pathname } = useLocation()
  const s = SECCIONES[pathname] ?? { titulo: 'Sección en pausa', por_que: 'Esta sección no se está calculando.' }
  return (
    <>
      <PageHeader title={s.titulo} subtitle={s.desde ?? TRADER} />
      <div className="glass rounded-2xl">
        <EmptyState
          icon={<PauseCircle size={32} strokeWidth={1.5} />}
          title={s.titular ?? 'No se calcula: medida, no ganaba'}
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
