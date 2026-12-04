import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  BookOpen, Compass, Workflow, Bot, Shield, HelpCircle, Search, DollarSign, Users, Mail, Wallet, Calculator, CalendarDays, Ruler, Shuffle, Database, PauseCircle,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import PageHeader from '../components/PageHeader'

// ── Types ─────────────────────────────────────────────────────────────────────

type Section = {
  id: string
  title: string
  icon: LucideIcon
  group: 'intro' | 'pages' | 'agents' | 'concepts'
}

// ── Sections index ────────────────────────────────────────────────────────────

const SECTIONS: Section[] = [
  // Intro
  { id: 'bienvenida',         title: 'Bienvenida',            icon: BookOpen,   group: 'intro' },
  { id: 'filosofia',          title: 'Filosofía Value/GARP',  icon: Compass,    group: 'intro' },
  { id: 'como-leer',          title: 'Cómo leer los datos',   icon: HelpCircle, group: 'intro' },
  { id: 'flujo-diario',       title: 'Flujo diario sugerido', icon: Workflow,   group: 'intro' },
  { id: 'avisos',             title: 'Avisos: Telegram y correo', icon: Mail,   group: 'intro' },

  // Pages
  { id: 'value',              title: 'Value (US/EU/Global)',  icon: DollarSign,      group: 'pages' },
  { id: 'insiders',           title: 'Insiders',              icon: Users,           group: 'pages' },
  { id: 'mi-cartera',         title: 'Mi cartera',            icon: Wallet,          group: 'pages' },
  { id: 'owner-earnings',     title: 'Valoración',            icon: Calculator,      group: 'pages' },
  { id: 'calendario',         title: 'Calendario',            icon: CalendarDays,    group: 'pages' },
  { id: 'position-sizing',    title: 'Peso en cartera',       icon: Ruler,           group: 'pages' },
  { id: 'comparar',           title: 'Comparar',              icon: Shuffle,         group: 'pages' },
  { id: 'datos',              title: 'Exportar datos',        icon: Database,        group: 'pages' },
  { id: 'en-pausa',           title: 'En pausa',              icon: PauseCircle,     group: 'pages' },

  // Agents
  { id: 'agentes-overview',   title: 'Agentes — visión general', icon: Bot, group: 'agents' },
  { id: 'agente-fundamental', title: 'Fundamental scorer',    icon: Bot, group: 'agents' },
  { id: 'agente-super-score', title: 'Super Score Integrator',icon: Bot, group: 'agents' },
  { id: 'agente-ai-filter',   title: 'AI Quality Filter',     icon: Bot, group: 'agents' },
  { id: 'agente-thesis',      title: 'Thesis Generator',      icon: Bot, group: 'agents' },
  { id: 'agente-entry-exit',  title: 'Entry/Exit Calculator', icon: Bot, group: 'agents' },
  { id: 'agente-insiders',    title: 'Insider Scanners',      icon: Bot, group: 'agents' },
  { id: 'agente-catalyst',    title: 'Catalyst Scanner',      icon: Bot, group: 'agents' },
  { id: 'agente-portfolio',   title: 'Portfolio Tracker',     icon: Bot, group: 'agents' },
  { id: 'agente-leaps',       title: 'LEAPS Analyzer',        icon: Bot, group: 'agents' },
  { id: 'agente-why-cheap',   title: 'Why Cheap',             icon: Bot, group: 'agents' },

  // Concepts
  { id: 'glosario',           title: 'Glosario',              icon: Shield, group: 'concepts' },
  { id: 'faq',                title: 'Preguntas frecuentes',  icon: HelpCircle, group: 'concepts' },
]

const GROUP_LABELS: Record<Section['group'], string> = {
  intro: 'Empieza aquí',
  pages: 'Secciones de la app',
  agents: 'Agentes del pipeline',
  concepts: 'Glosario y ayuda',
}

// ── Helpers ───────────────────────────────────────────────────────────────────

function SectionHeader({ id, icon: Icon, title, subtitle }: { id: string; icon: LucideIcon; title: string; subtitle?: string }) {
  return (
    <header id={id} className="group scroll-mt-20 mb-4">
      <div className="flex items-center gap-2.5">
        <Icon size={16} className="text-primary transition-transform duration-300 group-hover:scale-110" />
        <h2 className="text-seccion font-extrabold tracking-tight">{title}</h2>
      </div>
      {subtitle && <p className="text-cuerpo text-muted-foreground mt-1">{subtitle}</p>}
    </header>
  )
}

function Card({ children, className = '' }: { children: React.ReactNode; className?: string }) {
  return (
    <div className={`glass rounded-xl border border-border/40 p-5 mb-6 transition-colors duration-300 hover:border-border/70 ${className}`}>
      {children}
    </div>
  )
}

function OpenLink({ to, label }: { to: string; label?: string }) {
  return (
    <Link
      to={to}
      className="inline-flex items-center gap-1 text-apoyo font-semibold text-primary hover:text-primary transition-colors"
    >
      {label ?? 'Abrir sección'} →
    </Link>
  )
}

// Color-code metric semantics (green=good, amber=caution, red=bad)
function Pill({ tone, children }: { tone: 'green' | 'amber' | 'red' | 'blue' | 'slate'; children: React.ReactNode }) {
  const map = {
    green: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30',
    amber: 'bg-amber-500/10 text-amber-400 border-amber-500/30',
    red:   'bg-red-500/10 text-red-400 border-red-500/30',
    blue:  'bg-cyan-500/10 text-cyan-400 border-cyan-500/30',
    slate: 'bg-muted/30 text-muted-foreground border-border/40',
  }[tone]
  return <span className={`inline-flex items-center text-micro font-bold uppercase tracking-wider px-2 py-0.5 rounded-md border ${map}`}>{children}</span>
}

// ── Main component ────────────────────────────────────────────────────────────

export default function Manual() {
  const [active, setActive] = useState<string>(SECTIONS[0].id)
  const [query, setQuery] = useState('')
  const [jumpTo, setJumpTo] = useState('')
  const [progress, setProgress] = useState(0)

  // IntersectionObserver for active TOC highlight
  useEffect(() => {
    const observer = new IntersectionObserver(
      entries => {
        const visible = entries.filter(e => e.isIntersecting).sort((a, b) => a.target.getBoundingClientRect().top - b.target.getBoundingClientRect().top)
        if (visible[0]) setActive((visible[0].target as HTMLElement).id)
      },
      { rootMargin: '-20% 0px -60% 0px', threshold: 0 }
    )
    SECTIONS.forEach(s => {
      const el = document.getElementById(s.id)
      if (el) observer.observe(el)
    })
    return () => observer.disconnect()
  }, [])

  // Barra de progreso de lectura — es un documento largo (30+ secciones), da
  // referencia de cuánto queda sin tener que mirar la scrollbar del navegador.
  // rAF-throttled: un listener de scroll sin esto dispara en cada pixel.
  useEffect(() => {
    let ticking = false
    function computeProgress() {
      const doc = document.documentElement
      const max = doc.scrollHeight - doc.clientHeight
      setProgress(max > 0 ? Math.min(100, (doc.scrollTop / max) * 100) : 0)
      ticking = false
    }
    function onScroll() {
      if (!ticking) {
        requestAnimationFrame(computeProgress)
        ticking = true
      }
    }
    computeProgress()
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [])

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return SECTIONS
    return SECTIONS.filter(s => s.title.toLowerCase().includes(q))
  }, [query])

  const byGroup = useMemo(() => {
    const m: Record<string, Section[]> = {}
    filtered.forEach(s => { (m[s.group] ??= []).push(s) })
    return m
  }, [filtered])

  return (
    <div className="mb-7 animate-fade-in-up">
      {/* Barra de progreso de lectura, pegada bajo el topbar sticky */}
      <div
        className="fixed left-0 z-40 h-0.5 bg-primary/70 transition-[width] duration-150 ease-out"
        style={{ top: 'var(--topbar-height, 50px)', width: `${progress}%` }}
        aria-hidden="true"
      />

      <PageHeader
        title="Manual de usuario"
        subtitle="Cómo funciona cada sección, qué hace cada agente y cómo interpretar los datos. Pensado para empezar de cero."
      />

      {/* Mobile section jump — el TOC con buscador de abajo solo se ve desde lg */}
      <div className="lg:hidden mb-5">
        <select
          value={jumpTo}
          onChange={e => {
            const id = e.target.value
            document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
            setJumpTo('')
          }}
          className="w-full px-3 py-2.5 text-cuerpo rounded-md bg-muted/20 border border-border/40 focus:border-primary/60 focus:outline-none transition-colors"
        >
          <option value="" disabled>Saltar a una sección…</option>
          {(['intro', 'pages', 'agents', 'concepts'] as const).map(g => (
            <optgroup key={g} label={GROUP_LABELS[g]}>
              {SECTIONS.filter(s => s.group === g).map(s => (
                <option key={s.id} value={s.id}>{s.title}</option>
              ))}
            </optgroup>
          ))}
        </select>
      </div>

      {/* Los enlaces internos (`#seccion`) del índice y del texto. La app navega
          con HashRouter, así que un `href="#leaps"` normal cambiaba de RUTA: te
          sacaba del manual a la página LEAPS, y las secciones sin página
          (Filosofía, Agentes, Glosario…) acababan en una pantalla en blanco. */}
      <div
        className="flex gap-8"
        onClickCapture={e => {
          const a = (e.target as HTMLElement).closest('a')
          const href = a?.getAttribute('href') ?? ''
          if (!href.startsWith('#') || href.length < 2) return
          e.preventDefault()
          const id = href.slice(1)
          document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
          setActive(id)
        }}
      >
        {/* TOC */}
        <aside className="hidden lg:block w-60 shrink-0">
          <div className="sticky top-20">
            <div className="relative mb-3">
              <Search size={16} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground" />
              <input
                type="text"
                value={query}
                onChange={e => setQuery(e.target.value)}
                placeholder="Buscar en manual…"
                className="w-full pl-8 pr-3 py-1.5 text-apoyo rounded-md bg-muted/20 border border-border/40 focus:border-primary/60 focus:outline-none transition-colors"
              />
            </div>
            <nav className="text-apoyo space-y-4 max-h-[calc(100vh-9rem)] overflow-y-auto">
              {(['intro', 'pages', 'agents', 'concepts'] as const).map(g => {
                const items = byGroup[g]
                if (!items?.length) return null
                return (
                  <div key={g}>
                    <div className="etiqueta-seccion tracking-[0.18em] mb-1.5 px-2">
                      {GROUP_LABELS[g]}
                    </div>
                    <ul className="space-y-0.5">
                      {items.map(s => (
                        <li key={s.id}>
                          <a
                            href={`#${s.id}`}
                            className={`flex items-center gap-2 pl-2 pr-2 py-1 rounded-md border-l-2 transition-all duration-200 ${
                              active === s.id
                                ? 'border-l-primary bg-primary/10 text-primary font-semibold translate-x-0.5'
                                : 'border-l-transparent text-muted-foreground hover:text-foreground hover:bg-muted/30'
                            }`}
                          >
                            <s.icon size={12} strokeWidth={1.75} className="shrink-0" />
                            <span className="truncate">{s.title}</span>
                          </a>
                        </li>
                      ))}
                    </ul>
                  </div>
                )
              })}
            </nav>
          </div>
        </aside>

        {/* Content */}
        <article className="flex-1 min-w-0 max-w-3xl text-cuerpo leading-relaxed">

          {/* ──────────────── Intro ──────────────── */}

          <SectionHeader id="bienvenida" icon={BookOpen} title="Bienvenida"
            subtitle="Qué es Stock Analyzer y qué puedes hacer aquí." />
          <Card>
            <p className="mb-3">
              <b>Stock Analyzer</b> es un sistema de análisis de acciones orientado a inversores que buscan <b>compañías sólidas a precio razonable</b>,
              no especulación a corto plazo. Combina tres capas:
            </p>
            <ul className="list-disc pl-5 space-y-1.5 mb-3">
              <li><b>Un pipeline automatizado</b> que cada día laborable puntúa unas 220 empresas seleccionadas (unas 160 de EE. UU. y 60 de Europa) por calidad fundamental, valoración, insiders y señales técnicas.</li>
              <li><b>Agentes especializados</b> que cruzan esos datos (ver <a href="#agentes-overview" className="text-primary hover:underline">Agentes</a>) y generan oportunidades filtradas por IA.</li>
              <li><b>Esta app</b>, con los datos de la última pasada (se actualizan una vez al día, de madrugada): las ideas ya revisadas, tu cartera sincronizada con Interactive Brokers y los avisos que te llegan solos por Telegram y correo.</li>
            </ul>
            <p className="text-cuerpo text-muted-foreground">
              Si es tu primera vez, empieza por <a href="#flujo-diario" className="text-primary hover:underline">Flujo diario sugerido</a>.
            </p>
          </Card>

          <SectionHeader id="filosofia" icon={Compass} title="Filosofía Value/GARP"
            subtitle="Por qué este sistema rechaza cosas que otros recomendarían." />
          <Card>
            <p className="mb-3">
              La app sigue la escuela de <b>Peter Lynch y Warren Buffett</b>: comprar negocios buenos cuando están temporalmente baratos, no perseguir la acción de moda.
              En la práctica esto significa:
            </p>
            <ul className="list-disc pl-5 space-y-1.5 mb-3">
              <li><b>ROE negativo = descarte automático.</b> Una empresa que destruye capital no es una oportunidad, por muy barata que parezca.</li>
              <li><b>Upside analista negativo = descarte.</b> Si todos los analistas que siguen la empresa piensan que está sobrevalorada, no la compramos.</li>
              <li><b>El objetivo del analista es un dato, no una sentencia.</b> Calculamos nuestro propio precio objetivo (DCF y múltiplo de beneficio). Si los analistas ven más de un 30% de subida, cuenta igual que cualquier otra cuando nuestra valoración lo respalda; si nuestros modelos lo niegan, se penaliza, porque ahí sí puede haber algo que el precio ya descuenta.</li>
              <li><b>Dato faltante ≠ dato bueno.</b> Cuando un score por defecto es 50 (información no disponible), el sistema <u>no puntúa</u> — prefiere no recomendar a inventarse números.</li>
              <li><b>Lo que fue Prioridad se vende cuando deja de serlo</b>: cuando su PER ya no está barato contra su historia (sale por encima de −0,75σ, con un margen para no vender y recomprar por un vaivén), las ventas dejan de crecer al 10 %, los analistas la ven por debajo del precio, sale de la puerta o las noticias dicen deterioro. Medido en 2020-26, gana lo mismo que esperar al objetivo pero mucho más constante: le gana al S&P en casi 9 de cada 10 periodos de un año, en vez de en 7 y medio.</li>
              <li><b>Lo demás se vende a precio objetivo, nunca a un % fijo de ganancia ni a un nivel técnico.</b> El objetivo se calcula (múltiplo × BPA limpio, DCF, consenso), y una empresa excepcional aguanta hasta el objetivo completo mientras una mediocre no.</li>
            </ul>
            <p className="text-cuerpo text-muted-foreground">
              Por eso hay días sin ninguna idea para entrar, o sin ningún LEAPS. Es lo correcto: cero señales antes que señales falsas.
            </p>
          </Card>

          <SectionHeader id="como-leer" icon={HelpCircle} title="Cómo leer los datos"
            subtitle="Códigos de color, banners y qué significa cada score." />
          <Card>
            <p className="font-semibold mb-2">Código de color general</p>
            <div className="flex flex-wrap gap-2 mb-4">
              <Pill tone="green">Verde · bueno / confirmado</Pill>
              <Pill tone="amber">Ámbar · precaución / dato sospechoso</Pill>
              <Pill tone="red">Rojo · riesgo alto / descarte</Pill>
              <Pill tone="blue">Azul · informativo / neutral</Pill>
            </div>

            <p className="font-semibold mb-2">Banners de frescura de datos</p>
            <ul className="list-disc pl-5 space-y-1.5 mb-4 text-cuerpo">
              <li><Pill tone="green">Datos en vivo</Pill> el módulo se actualizó hoy.</li>
              <li><Pill tone="amber">Módulo no actualizado hoy</Pill> el pipeline corrió pero este módulo concreto no generó datos.</li>
              <li><Pill tone="red">Pipeline no ejecutado en X días</Pill> fallo sistémico — clic en "Lanzar pipeline" para disparar manualmente.</li>
            </ul>

            <p className="font-semibold mb-2">Scores clave</p>
            <ul className="list-disc pl-5 space-y-1.5 text-cuerpo">
              <li><b>Nota de Value US (0–100):</b> PRIORIDAD (80–100) son las de ventas del último año al 10 % o más y PER a más de 1σ bajo su media de 10 años (o de los que tenga, desde dos: UBER gana dinero solo desde 2023), la única combinación con ventaja medida. Para entrar, además, el objetivo de los analistas tiene que estar al menos un 5 % por encima del precio: como se vende cuando queda por debajo, entrar con él pegado era comprar para vender a los pocos días (BRO, diciembre de 2026). OBSERVAR (40–60) pasan la puerta pero les falta algo, y la ficha dice qué. Dentro de cada grupo ordena lo barata que está. Value Europa y Global siguen con su propia suma.</li>
              <li><b>Grade A/B/C/D:</b> conviction grade. A = alta convicción (≥3 positivos, ≤1 red flag). D = evitar.</li>
              <li>
                <b>Upside de analistas — no es «cuanto más, mejor».</b> Por debajo del 10% el margen suele no compensar; entre 10% y 30% es la zona en la que se trabaja; por encima del 30% decide nuestra propia valoración (ver <a href="#filosofia" className="text-primary hover:underline">Filosofía</a>).
                Un R:R muy alto no es señal de calidad por sí solo.
              </li>
              <li><b>FCF %:</b> Free Cash Flow yield (FCF / market cap). ≥5% sólido, ≥8% excepcional, negativo = red flag.</li>
              <li><b>Por qué está barata (why_cheap):</b> DETERIORO / CÍCLICO / EVENTO / SENTIMIENTO / sin datos. Solo DETERIORO descarta el pick — el resto son caídas que no vienen del negocio rompiéndose. Ver <a href="#agente-why-cheap" className="text-primary hover:underline">Why Cheap</a>.</li>
            </ul>
          </Card>

          <SectionHeader id="flujo-diario" icon={Workflow} title="Flujo diario sugerido"
            subtitle="Qué mirar cada mañana en orden recomendado." />
          <Card>
            <ol className="list-decimal pl-5 space-y-3">
              <li>
                <b>El briefing de Telegram</b> → llega solo tras el cálculo de la noche: ideas nuevas, ventas de lo que fue Prioridad y tesis rotas en tu cartera.
                <div className="text-mini text-muted-foreground mt-0.5">Si solo tienes dos minutos, con esto basta. Ver <a href="#avisos" className="text-primary hover:underline">Avisos</a>.</div>
              </li>
              <li>
                <b>Qué hacer hoy</b> (la portada) → qué comprar y con cuánto, qué vender si la tienes y qué mantener.
              </li>
              <li>
                <b>Mi cartera</b> → tus posiciones reales con lo que la regla dice de cada una.
              </li>
              <li>
                <b>Value</b> → la lista entera: Prioridad (barata frente a su historia y creciendo) y Observar (le falta algo, y se dice qué). Toca una fila para ver su ficha.
              </li>
              <li>
                <b>Resultados</b> → si la app funciona: la cartera modelo en vivo desde el 9-nov-2026, cada idea con su resultado y la regla hacia atrás desde 2021.
              </li>
            </ol>
          </Card>

          <SectionHeader id="avisos" icon={Mail} title="Avisos: Telegram y correo"
            subtitle="La app te avisa sola; no hace falta entrar a mirar." />
          <Card>
            <ul className="list-disc pl-5 space-y-1.5 text-cuerpo mb-3">
              <li><b>Telegram:</b> ideas nuevas de Value, ventas de lo que fue Prioridad, tesis rotas en tu cartera y el día que la cartera de la app pasa a ir por detrás (o por delante) del S&amp;P en 12 meses. El ruido de mercado no se manda.</li>
              <li><b>Correo diario:</b> al terminar el pipeline de la mañana — tu cartera con la variación del día, las tesis rotas <u>confirmadas por IA</u> (lo que la IA descarta como ruido no llega) y las ideas nuevas. El asunto ya te dice si hay algo grave.</li>
            </ul>
            <p className="text-cuerpo text-muted-foreground">Los dos trabajan sobre tu cartera real, la que se sincroniza con Interactive Brokers.</p>
          </Card>

          {/* ──────────────── Pages ──────────────── */}

          <h2 className="text-seccion font-bold uppercase tracking-widest text-muted-foreground mt-10 mb-4 pb-1 border-b border-border/30">
            Secciones de la app
          </h2>

          <SectionHeader id="value" icon={DollarSign} title="Value (US / EU / Global)"
            subtitle="Ranking principal de oportunidades value con grades A–D." />
          <Card>
            <p className="mb-3">
              Usa las pestañas para cambiar entre <b>US</b>, <b>Europa</b> o <b>Global</b>. Solo aparece lo que la IA ha verificado. Los filtros están detrás de <b>Ver filtros</b>:
            </p>
            <ul className="list-disc pl-5 space-y-1.5 text-cuerpo mb-3">
              <li><b>Timing:</b> <b>Entra</b> (en suelo y sin nada en contra: se puede comprar hoy), <b>Vigila</b> (en el radar; por ejemplo, en suelo pero con resultados en pocos días) y <b>Espera</b> (aún cayendo). La etiqueta de cada fila dice lo mismo que el filtro.</li>
              <li><b>Grade:</b> A (mejor), B, C, D (evitar).</li>
              <li><b>Sector:</b> útil para diversificar.</li>
              <li><b>FCF%</b> mínimo.</li>
              <li><b>R:R</b> mínimo.</li>
              <li><b>Ocultar earnings en &lt; 7 días:</b> evita entradas arriesgadas cerca de resultados.</li>
            </ul>
            <p className="text-cuerpo mb-3">
              <b>Expandir una fila</b> muestra la <i>conviction panel</i>: positivos (ej. "ROE 22%, FCF 8%, insider buying"), red flags (ej. "analyst revisions cayendo") y la tesis generada por IA.
            </p>
            <div className="mt-3"><OpenLink to="/value" /></div>
          </Card>

          <SectionHeader id="insiders" icon={Users} title="Insiders"
            subtitle="Compras de directivos con su propio dinero — señal fuerte de infravaloración." />
          <Card>
            <p className="mb-3">
              Los directivos compran por una sola razón: creen que la acción subirá. Vender tiene 100 razones (diversificar, impuestos, divorcio). Por eso <b>solo miramos compras</b>.
            </p>
            <ul className="list-disc pl-5 space-y-1.5 text-cuerpo mb-3">
              <li><b>Confidence score:</b> normaliza importe, número de insiders, recencia y calidad (CEO &gt; director).</li>
              <li><b>Filtros US / EU / All</b> arriba a la derecha.</li>
              <li><b>Cluster buys:</b> cuando varios insiders compran en pocos días — señal mucho más fuerte que uno solo.</li>
            </ul>
            <OpenLink to="/insiders" />
          </Card>

          <SectionHeader id="mi-cartera" icon={Wallet} title="Mi cartera"
            subtitle="Tus posiciones reales + el historial de señales del sistema." />
          <Card>
            <ul className="list-disc pl-5 space-y-1.5 text-cuerpo mb-3">
              <li><b>Mis posiciones:</b> se sincronizan solas con <b>Interactive Brokers</b> dos veces cada día laborable (informe Flex de solo lectura: la app no puede operar en tu cuenta). Lo que compras aparece al día siguiente y lo que vendes desaparece. Para cada posición: análisis de la IA, tamaño óptimo y, si hay opciones, el contrato que recomienda (nunca vender una call por debajo de tu precio objetivo, ni añadir si ya estás sobreponderado).</li>
              <li><b>Historial de señales</b> (también en el menú como «Portfolio tracker»): todas las recomendaciones pasadas con su resultado a 90 y 180 días. Sirve para saber cuánto fiarse del sistema.</li>
            </ul>
            <OpenLink to="/my-portfolio" />
          </Card>

          <SectionHeader id="owner-earnings" icon={Calculator} title="Valoración"
            subtitle="Valoración estilo Buffett — FCF real, no beneficio contable." />
          <Card>
            <p className="mb-3">
              Calcula <b>Owner Earnings</b> (FCF ajustado a capex de mantenimiento) y compara con el precio actual. Da tres precios objetivo:
            </p>
            <ul className="list-disc pl-5 space-y-1.5 text-cuerpo mb-3">
              <li><b>DCF conservador</b> (crecimiento perpetuo bajo).</li>
              <li><b>Múltiplo P/E histórico</b>.</li>
              <li><b>Target analistas</b> (mediana).</li>
            </ul>
            <p className="text-cuerpo text-muted-foreground">
              Usa esta herramienta cuando ya tengas un ticker candidato y quieras confirmar margen de seguridad.
            </p>
            <div className="mt-3"><OpenLink to="/owner-earnings" /></div>
          </Card>

          <SectionHeader id="calendario" icon={CalendarDays} title="Calendario earnings + catalizadores"
            subtitle="Cuándo presentan resultados tus posiciones." />
          <Card>
            <p className="mb-3">
              Dos pestañas: <b>Earnings</b> (próximos 30 días) y <b>Catalysts</b> (FDA, PDUFA, M&amp;A, spin-offs conocidos).
              Filtra por "solo mi cartera" para no ver ruido.
            </p>
            <OpenLink to="/earnings" />
          </Card>

          <SectionHeader id="position-sizing" icon={Ruler} title="Peso en cartera"
            subtitle="Cuánto poner en cada idea de Value US, y cuánto deberían pesar las que ya tienes." />
          <Card>
            <ul className="list-disc pl-5 space-y-1.5 text-cuerpo">
              <li><b>Una posición completa por idea en Prioridad</b> (10 % de la cartera): medido, no se puede saber cuál de dos Prioridades ganará más.</li>
              <li><b>Menos si se mueve mucho</b>: la que se mueve el doble que la media pesa la mitad.</li>
              <li><b>Dos por ciclo como mucho</b>: si dos empresas se mueven igual, son una sola apuesta; entran las más baratas.</li>
              <li><b>Dos por tema como mucho</b>: dos del mismo tipo de negocio (por ejemplo, software) caen juntas cuando el mercado castiga al sector entero, como en 2024-26. Entran las de mejor nota.</li>
              <li><b>En Mi cartera</b>, el techo es el doble de su peso normal (una completa si no es Prioridad): por encima, recorta hasta el techo. Observar no se amplía.</li>
            </ul>
            <div className="mt-3"><OpenLink to="/position-sizing" /></div>
          </Card>

          <SectionHeader id="comparar" icon={Shuffle} title="Comparar tickers"
            subtitle="Tabla side-by-side de métricas clave." />
          <Card>
            <p className="mb-3">
              Añade hasta 4 tickers y compara ROE, márgenes, FCF, growth, múltiplos y scores del sistema. Útil para decidir entre opciones similares.
            </p>
            <OpenLink to="/compare" />
          </Card>

          <SectionHeader id="datos" icon={Database} title="Exportar datos"
            subtitle="Descarga los CSVs crudos." />
          <Card>
            <p className="mb-3">
              Puedes descargar cualquier dataset (value_opportunities, fundamental_scores, insiders, etc.) en formato CSV.
              Útil para análisis propio en Excel / Python.
            </p>
            <OpenLink to="/datos" />
          </Card>

          <SectionHeader id="en-pausa" icon={PauseCircle} title="En pausa"
            subtitle="Lo que ya no se calcula, y por qué." />
          <Card>
            <ul className="list-disc pl-5 space-y-1.5 text-cuerpo mb-3">
              <li><b>Desde el 3-dic-2026, módulos de trader:</b> LEAPS nuevas, rebotes técnicos, entry setups (VCP y momentum) y opciones inusuales. Medidos, no ganaban (LEAPS: 27 % de aciertos y −17 % de media a 90 días; rebotes: 31 % y −1,5 %), o no son tu forma de invertir. Las LEAPS que ya tienes se siguen vigilando.</li>
              <li><b>Desde el 4-dic-2026, lo que no decide:</b> Macro, Sectores, Bonos, Materias primas, Dividendos en riesgo, Backtest, Cerebro, «¿Entro hoy?», señales técnicas y el predictor ML. Medido, nada de eso cambia qué comprar ni cuándo vender.</li>
              <li><b>Europa, Global y Tokio</b> están apagados desde el 8 y 9 de noviembre: compras casi solo en EE. UU.</li>
            </ul>
            <p className="text-cuerpo text-muted-foreground">El código sigue ahí y se puede encender. Sus rutas enseñan una página que dice que están en pausa.</p>
          </Card>

          {/* ──────────────── Agents ──────────────── */}

          <h2 className="text-seccion font-bold uppercase tracking-widest text-muted-foreground mt-10 mb-4 pb-1 border-b border-border/30">
            Agentes del pipeline
          </h2>

          <SectionHeader id="agentes-overview" icon={Bot} title="Visión general"
            subtitle="Qué agentes corren cada día y en qué orden." />
          <Card>
            <p className="mb-3">
              Cada noche (y varias veces al día) GitHub Actions ejecuta el pipeline en este orden:
            </p>
            <ol className="list-decimal pl-5 space-y-1.5 text-cuerpo mb-3 font-mono text-apoyo">
              <li>sector_rotation</li>
              <li>mean_reversion</li>
              <li>super_score_integrator</li>
              <li>ai_quality_filter</li>
              <li>entry_exit</li>
              <li>thesis_generator</li>
              <li>super_dashboard_generator</li>
              <li>portfolio_tracker</li>
              <li>ticker_data_cache</li>
            </ol>
            <p className="text-cuerpo text-muted-foreground">
              Cada agente produce un CSV que el siguiente lee. Si un agente falla, los siguientes usan el dato del día anterior.
            </p>
          </Card>

          <SectionHeader id="agente-fundamental" icon={Bot} title="Fundamental scorer" />
          <Card>
            <p className="mb-2"><b>Qué hace:</b> descarga datos de yfinance (balance, cuenta de resultados, cash flow) y calcula scores fundamentales.</p>
            <p className="mb-2"><b>Output:</b> <code className="bg-muted/30 px-1 rounded">docs/fundamental_scores.csv</code></p>
            <p className="text-cuerpo text-muted-foreground">
              Calcula ROE, debt/equity, operating margin, FCF yield, payout ratio, Piotroski, Greenblatt ROIC, etc.
              Si un dato falta, el campo queda vacío — <u>nunca inventa un valor</u>.
            </p>
          </Card>

          <SectionHeader id="agente-super-score" icon={Bot} title="Super Score Integrator" />
          <Card>
            <p className="mb-2"><b>Qué hace:</b> combina fundamentales + insiders + opciones + sector + mean reversion + ML en un <code className="bg-muted/30 px-1 rounded">value_score</code> final (0–100).</p>
            <p className="mb-3"><b>Output:</b> <code className="bg-muted/30 px-1 rounded">docs/value_opportunities.csv</code> + <code className="bg-muted/30 px-1 rounded">momentum_opportunities.csv</code></p>
            <p className="font-semibold mb-1 text-cuerpo">Cómo se calcula la nota de Value US:</p>
            <ul className="list-disc pl-5 space-y-0.5 text-cuerpo mb-3">
              <li>Puerta: barata según nuestra valoración (mediana de analistas, DCF y P/E con BPA normalizado de TIKR, al menos +10 %) y ventas que no caen, ni en el trimestre ni en el último año.</li>
              <li>PRIORIDAD (base 80): ventas del último año ≥10 % y PER a más de 1σ bajo su media de 10 años, o de los que tenga si tiene entre dos y diez. Para entrar, el objetivo de los analistas al menos un 5 % sobre el precio; para quedarse, que no baje de él.</li>
              <li>OBSERVAR (base 40): el resto de la puerta.</li>
              <li>Hasta 20 puntos más según lo barata que esté: su PER contra su historia y su FCF yield.</li>
              <li>Insiders, opciones, Cerebro, Piotroski y analistas son datos de la ficha y no puntúan: medidos, no predecían.</li>
            </ul>
            <p className="text-cuerpo mb-2"><b>Hard rejects (value_score = 0):</b></p>
            <ul className="list-disc pl-5 space-y-0.5 text-cuerpo">
              <li>ROE negativo.</li>
              <li>Upside analista negativo (sobrevalorado).</li>
              <li>Ya no hay descarte por upside alto del analista: con ≥ 30% solo se penaliza si la valoración propia (DCF / P-E) no lo respalda.</li>
            </ul>
          </Card>

          <SectionHeader id="agente-ai-filter" icon={Bot} title="AI Quality Filter" />
          <Card>
            <p className="mb-2"><b>Qué hace:</b> un LLM (Groq + Llama) lee cada oportunidad y descarta las que tienen red flags cualitativos no capturables con números (fraude histórico, regulación pendiente, tesis contradictoria).</p>
            <p className="mb-2"><b>Output:</b> <code className="bg-muted/30 px-1 rounded">docs/value_opportunities_filtered.csv</code></p>
            <p className="mb-2 text-cuerpo">
              <b>Después</b>, Claude audita la plausibilidad de los datos de cada pick que sobrevive (precio/target/upside/ROE coherentes entre sí para esa empresa concreta).
              Este paso es un filtro de verdad, no un aviso: solo se publica lo que Claude confirma explícitamente — si no puede verificarlo (sin saldo, fallo de API, respuesta rara), el pick se queda fuera hasta la siguiente ejecución, igual que si lo hubiera rechazado.
            </p>
            <p className="text-cuerpo text-muted-foreground">La app solo enseña los verificados; no hay forma de ver el listado sin filtrar, a propósito.</p>
          </Card>

          <SectionHeader id="agente-thesis" icon={Bot} title="Thesis Generator" />
          <Card>
            <p className="mb-2"><b>Qué hace:</b> genera la tesis de inversión en lenguaje natural (2–4 párrafos) para cada ticker con grade A/B.</p>
            <p className="text-cuerpo text-muted-foreground">Aparece al expandir una fila en VALUE o en la ficha del ticker. Combina: qué hace la empresa, por qué está barata, catalizadores, riesgos.</p>
          </Card>

          <SectionHeader id="agente-entry-exit" icon={Bot} title="Entry/Exit Calculator" />
          <Card>
            <p className="mb-2"><b>Qué hace:</b> calcula <b>entry price</b>, <b>stop loss</b> (típicamente 8%) y <b>target price</b> para cada oportunidad basado en soporte técnico, volatilidad y upside analista.</p>
            <p className="text-cuerpo text-muted-foreground">Verás estos 3 precios en la conviction panel de VALUE.</p>
          </Card>

          <SectionHeader id="agente-insiders" icon={Bot} title="Insider Scanners (US + EU)" />
          <Card>
            <p className="mb-2"><b>Qué hace:</b> dos scrapers — uno para SEC Form 4 (US) y otro para regulatory filings europeos (nl.ts para Holanda, etc.).</p>
            <p className="text-cuerpo text-muted-foreground">
              Normaliza importe, rol (CEO &gt; CFO &gt; director), cluster buys. Calcula <code className="bg-muted/30 px-1 rounded">confidence_score</code> que ves en la app.
            </p>
          </Card>

          <SectionHeader id="agente-catalyst" icon={Bot} title="Catalyst Scanner" />
          <Card>
            <p className="mb-2"><b>Qué hace:</b> extrae fechas de eventos conocidos — earnings, FDA / PDUFA (farma), spin-offs, M&amp;A pendientes.</p>
            <p className="text-cuerpo text-muted-foreground">Salidas en la pestaña Catalysts del Calendario.</p>
          </Card>

          <SectionHeader id="agente-portfolio" icon={Bot} title="Portfolio Tracker" />
          <Card>
            <p className="mb-2"><b>Qué hace:</b> guarda cada recomendación hecha por el sistema con su fecha y score, y calcula su resultado a 90 y 180 días.</p>
            <p className="mb-2"><b>Output:</b> <code className="bg-muted/30 px-1 rounded">docs/portfolio_tracker/recommendations.csv</code> + <code className="bg-muted/30 px-1 rounded">summary.json</code></p>
            <p className="text-cuerpo text-muted-foreground">Alimenta el acierto del sistema del Centro de mando y la pestaña Historial de señales.</p>
          </Card>

          <SectionHeader id="agente-leaps" icon={Bot} title="LEAPS Analyzer" />
          <Card>
            <p className="mb-2"><b>Qué hace:</b> busca, solo entre las empresas que Value ya verificó, la call deep-ITM (delta 0,70–0,92, vencimiento &gt;13 meses) que mejor sustituye a la acción, y publica una o dos como mucho (ver <a href="#leaps" className="text-primary hover:underline">LEAPS</a>).</p>
            <p className="mb-2"><b>Output:</b> <code className="bg-muted/30 px-1 rounded">docs/leaps_opportunities.json</code></p>
            <p className="text-cuerpo text-muted-foreground">
              Claude revisa las candidatas de mejor a peor hasta aprobar dos (como mucho cinco revisiones al día). Lo que no aprueba no se muestra, igual que en <a href="#agente-ai-filter" className="text-primary hover:underline">AI Quality Filter</a>.
            </p>
          </Card>

          <SectionHeader id="agente-why-cheap" icon={Bot} title="Why Cheap" />
          <Card>
            <p className="mb-2"><b>Qué hace:</b> responde la pregunta que decide una compra value — ¿por qué está barata esta empresa? Busca en fuentes reales (resultados, guidance, noticias) y clasifica la caída en una de cuatro categorías.</p>
            <ul className="list-disc pl-5 space-y-0.5 text-cuerpo mb-2">
              <li><b>Deterioro:</b> el negocio está peor de verdad (guidance retirada, márgenes cayendo, pérdida de cuota). Único veredicto que descarta el pick.</li>
              <li><b>Cíclico:</b> el sector está en la parte baja de su ciclo, el negocio aguanta.</li>
              <li><b>Evento:</b> shock puntual y acotado, ya conocido y cuantificable.</li>
              <li><b>Sentimiento:</b> rotación, múltiplos o macro — nada específico de la empresa.</li>
            </ul>
            <p className="text-cuerpo text-muted-foreground">
              Sin búsquedas reales detrás del veredicto, sale "sin datos". La investigación recibe además las cifras de las propias cuentas: si dice «sentimiento» con el resultado operativo cayendo un 10% o más, no se da por buena. Solo se gasta en candidatos que ya tendrían sentido comprar.
            </p>
          </Card>

          {/* ──────────────── Glossary + FAQ ──────────────── */}

          <h2 className="text-seccion font-bold uppercase tracking-widest text-muted-foreground mt-10 mb-4 pb-1 border-b border-border/30">
            Glosario y ayuda
          </h2>

          <SectionHeader id="glosario" icon={Shield} title="Glosario" />
          <Card>
            <dl className="text-cuerpo space-y-3">
              <div><dt className="font-bold">FCF (Free Cash Flow)</dt><dd className="text-muted-foreground">Caja que genera el negocio después de capex. El flujo que Buffett mira: si es positivo y creciente, la empresa gana dinero de verdad.</dd></div>
              <div><dt className="font-bold">FCF yield</dt><dd className="text-muted-foreground">FCF / market cap. &gt; 5% es sólido, &gt; 8% excelente, negativo = red flag.</dd></div>
              <div><dt className="font-bold">ROE (Return on Equity)</dt><dd className="text-muted-foreground">Beneficio / patrimonio. Mide rentabilidad sobre el capital. Negativo = el sistema descarta automáticamente.</dd></div>
              <div><dt className="font-bold">ROIC (Greenblatt)</dt><dd className="text-muted-foreground">EBIT / capital empleado. Mejor que ROE porque no depende de cómo se financie la empresa.</dd></div>
              <div><dt className="font-bold">PEG ratio</dt><dd className="text-muted-foreground">P/E dividido por crecimiento esperado. &lt; 1 = GARP (growth a precio razonable).</dd></div>
              <div><dt className="font-bold">Piotroski F-Score (0–9)</dt><dd className="text-muted-foreground">9 criterios binarios de calidad financiera (rentabilidad, solvencia, eficiencia). ≥ 7 es fuerte.</dd></div>
              <div><dt className="font-bold">VCP (Volatility Contraction Pattern)</dt><dd className="text-muted-foreground">Patrón técnico Minervini — tres contracciones de volatilidad cada vez más pequeñas antes de breakout.</dd></div>
              <div><dt className="font-bold">Trend Template (0–8)</dt><dd className="text-muted-foreground">8 criterios Minervini de tendencia alcista sostenida (precio &gt; MA50 &gt; MA150 &gt; MA200, etc.).</dd></div>
              <div><dt className="font-bold">R:R (Risk/Reward)</dt><dd className="text-muted-foreground">Upside al target / downside al stop. En rebotes técnicos, el sistema exige mínimo 1:1 para publicar el setup — arriesgar más de lo que se puede ganar no se muestra. En VALUE, un R:R muy alto no es señal de calidad por sí solo: mira la <b>zona de upside</b>, no este ratio suelto.</dd></div>
              <div><dt className="font-bold">Zona dorada de upside</dt><dd className="text-muted-foreground">[10%, 30%) de distancia al precio objetivo del consenso: la banda que el sistema premia. Por debajo, poco margen; por encima del 30%, decide la valoración propia — ver <a href="#filosofia" className="text-primary hover:underline">Filosofía</a>.</dd></div>
              <div><dt className="font-bold">Why cheap (deterioro / cíclico / evento / sentimiento)</dt><dd className="text-muted-foreground">Clasificación de por qué cayó el precio, verificada con búsquedas reales. Solo "deterioro" descarta — las otras tres son caídas que no vienen de que el negocio se rompa.</dd></div>
              <div><dt className="font-bold">Stage 2 (Weinstein)</dt><dd className="text-muted-foreground">Fase de tendencia alcista confirmada — la única fase donde se compran momentum setups.</dd></div>
              <div><dt className="font-bold">Cluster buy (insiders)</dt><dd className="text-muted-foreground">Varios directivos comprando en días cercanos. Señal mucho más fuerte que compra aislada.</dd></div>
              <div><dt className="font-bold">Value trap</dt><dd className="text-muted-foreground">Empresa "barata" por una razón estructural: industria en declive, fraude, deuda excesiva. Evitar.</dd></div>
              <div><dt className="font-bold">Grade A / B / C / D</dt><dd className="text-muted-foreground">Conviction grade del filtro IA. A = alta convicción, D = evitar.</dd></div>
              <div><dt className="font-bold">Kelly criterion</dt><dd className="text-muted-foreground">Fórmula óptima de sizing dado edge y odds. La app usa 25% del Kelly completo (más conservador).</dd></div>
            </dl>
          </Card>

          <SectionHeader id="faq" icon={HelpCircle} title="Preguntas frecuentes" />
          <Card>
            <div className="space-y-4 text-cuerpo">
              <div>
                <p className="font-bold mb-1">¿Por qué hoy no hay ninguna idea para entrar, o ningún LEAPS?</p>
                <p className="text-muted-foreground">Porque nada pasa todos los filtros: o sigue cayendo, o presenta resultados en unos días, o la IA no lo aprueba. Es el comportamiento correcto: cero señales &gt; señales falsas.</p>
              </div>
              <div>
                <p className="font-bold mb-1">Un ticker tiene ROE −12% pero aparece en VALUE. ¿Por qué?</p>
                <p className="text-muted-foreground">No debería — si lo ves, es un bug. Reporta el ticker. La regla es: ROE negativo = descarte automático (value_score = 0).</p>
              </div>
              <div>
                <p className="font-bold mb-1">¿Qué pasa si un dato falla (rate limit de yfinance, por ejemplo)?</p>
                <p className="text-muted-foreground">El sistema <u>no penaliza ni inventa</u>. Deja el campo vacío y no puntúa esa dimensión. Por eso verás a veces empresas con score bajo pero "Datos en vivo" — significa que hubo datos faltantes en la última corrida.</p>
              </div>
              <div>
                <p className="font-bold mb-1">¿Puedo confiar ciegamente en las recomendaciones?</p>
                <p className="text-muted-foreground">No. El sistema es una ayuda de decisión, no un sustituto. Siempre lee la tesis, revisa los red flags de la conviction panel, y comprueba que encaja con tu horizonte y tolerancia al riesgo.</p>
              </div>
              <div>
                <p className="font-bold mb-1">¿Cada cuánto se actualizan los datos?</p>
                <p className="text-muted-foreground">El pipeline completo corre cada madrugada (UTC). Algunos subsistemas (portfolio news) se refrescan cada 6h. Si el banner "Datos en vivo" no aparece hoy, el pipeline ha fallado.</p>
              </div>
              <div>
                <p className="font-bold mb-1">¿Dónde se guarda mi cartera?</p>
                <p className="text-muted-foreground">En tu cuenta (Supabase), y se rellena sola desde Interactive Brokers con un informe de solo lectura. Las preferencias locales (modo, filtros) viven en el navegador y no se sincronizan entre dispositivos.</p>
              </div>
              <div>
                <p className="font-bold mb-1">¿Qué hago si encuentro un error?</p>
                <p className="text-muted-foreground">Anota el ticker, la sección y la hora. Escríbeme y miramos el log del pipeline — casi todo tiene causa identificable.</p>
              </div>
            </div>
          </Card>

          <div className="mt-12 mb-8 text-center text-mini text-muted-foreground">
            Stock Analyzer — Value/GARP investing, estilo Lynch. Consistencia &gt; héroes.
          </div>
        </article>
      </div>
    </div>
  )
}
