import { Users, Search, LayoutDashboard, Database, Ruler, CalendarDays, DollarSign, Wallet, Calculator, Shuffle, BookOpen, BarChart2 } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

export type NavLinkItem = { path: string; icon: LucideIcon; label: string; color: string; logo?: string; keywords?: string[]; adminOnly?: boolean }
export type NavCategory = { name: string; items: NavLinkItem[] }

// Reordenado el 3-dic-2026 alrededor de lo que tiene ventaja medida: qué hacer hoy, tu
// cartera y si funciona. Lo que no gana (LEAPS, rebotes, entry setups, opciones) está en
// pausa (pages/EnPausa.tsx); lo demás es consulta, sin veredictos. El 4-dic-2026 se pausa
// también lo que no decide (LO_QUE_NO_DECIDE): Macro, Sectores, Bonos, Materias primas,
// Dividendos en riesgo y Backtest; y se borran Corrupción institucional, Calibración,
// Estadísticas y el Centro de mando, que no tenían datos vivos.
export const NAV_CATEGORIES: NavCategory[] = [
  {
    name: 'Hoy',
    items: [
      { path: '/hoy',            icon: LayoutDashboard, label: 'Qué hacer hoy',  color: 'var(--primary)', logo: 'llama-charts.png', keywords: ['hoy', 'inicio', 'home', 'comprar', 'vender', 'mantener', 'portada', 'qué hago'] },
      { path: '/my-portfolio',   icon: Wallet,          label: 'Mi cartera',     color: 'var(--success)', logo: 'llama-safe.png',          keywords: ['mis posiciones', 'personal', 'posiciones', 'mi cartera'] },
      { path: '/resultados',       icon: BarChart2,      label: 'Resultados',     color: 'var(--success)', keywords: ['resultados', 'rendimiento', 'ideas', 'historial', 'cerradas', 'ganancias', 'seguimiento', 'tracker', 'portfolio', 'simulación'] },
    ]
  },
  {
    name: 'Ideas',
    items: [
      { path: '/value',          icon: DollarSign,      label: 'Value',          color: 'var(--success)', logo: 'llama-glasses-arrow.png', keywords: ['value', 'fundamental', 'us', 'eu', 'europa', 'global', 'acciones'] },
      { path: '/position-sizing', icon: Ruler,         label: 'Peso en cartera', color: 'var(--warn)', keywords: ['position', 'tamaño', 'sizing', 'peso', 'cuánto'] },
    ]
  },
  {
    name: 'Consulta',
    items: [
      { path: '/consulta',       icon: Search,          label: '¿Y esta?',       color: 'var(--primary)', keywords: ['consulta', 'cualquier empresa', 'ticker', 'regla', 'y esta', 'buscar', 'otra empresa'] },
      { path: '/earnings',        icon: CalendarDays,  label: 'Calendario',      color: 'var(--warn)', keywords: ['earnings', 'resultados', 'calendario', 'catalyst', 'catalizador', 'fda', 'pdufa'] },
      { path: '/insiders',       icon: Users,           label: 'Directivos comprando',       color: '#8b5cf6', logo: 'llama-bags.png',          keywords: ['insiders', 'directivos', 'compras'] },
      { path: '/owner-earnings', icon: Calculator,      label: 'Valoración',     color: '#06b6d4', logo: 'llama-plant.png',         keywords: ['owner earnings', 'valoracion', 'compra', 'buffett', 'fcf', 'precio objetivo', 'dcf'] },
      { path: '/compare',         icon: Shuffle,       label: 'Comparar',        color: '#0ea5e9', keywords: ['comparar', 'comparador', 'compare'] },
    ]
  },
  {
    name: 'Herramientas',
    items: [
      { path: '/datos',           icon: Database,      label: 'Exportar datos',  color: '#64748b', keywords: ['datos', 'historial', 'csv', 'descarga', 'exportar'] },
      { path: '/manual',          icon: BookOpen,      label: 'Manual',          color: 'var(--muted-foreground)', keywords: ['manual', 'ayuda', 'help', 'guia', 'documentacion', 'como funciona'] },
      { path: '/admin/usage',     icon: Users,         label: 'Admin',           color: '#e11d48', keywords: ['admin', 'usuarios', 'uso'], adminOnly: true },
    ]
  }
]

// All items flat (for command palette)
export const NAV_LINKS: NavLinkItem[] = NAV_CATEGORIES.flatMap(cat => cat.items)

// Legacy export — kept so CommandPalette doesn't break
export type NavSection = { section: string }
export type NavItem = NavSection | NavLinkItem
export const NAV: NavItem[] = NAV_LINKS
