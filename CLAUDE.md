# Stock Analyzer — Instrucciones para Claude Code

## Arquitectura general

Sistema dual VALUE + MOMENTUM:
- `super_score_integrator.py` → `docs/value_opportunities.csv` + `docs/momentum_opportunities.csv`
- `fundamental_scorer.py` → `docs/fundamental_scores.csv`
- `ticker_api.py` → API Flask en Railway
- `portfolio_tracker.py` → seguimiento de recomendaciones (7d/14d/30d)
- Frontend: React + Vite + shadcn/ui + Tailwind v4, desplegado en `docs/app/` (GitHub Pages)

**Europa y Global, apagados (8-nov-2026)**: el usuario compra casi solo en EE. UU. («ya que las ignoro, ahorramos tiempo y dinero»). No se borra el código: dos interruptores, `MERCADOS_FUERA_DE_EEUU` en `daily-analysis.yml` y `EUROPA_Y_GLOBAL` en `frontend/src/lib/mercados.ts`. Sus datos de entonces están en `data/apagado_fuera_de_eeuu/`; al encender, los escáneres los recalculan. Lo que lee esos ficheros ya comprueba que existen: no volver a dejar ficheros congelados en `docs/` como sustituto de apagar. Medido antes de apagarlo, EU_VALUE no tenía ventaja (16 % de aciertos, -6,6 contra VGK en 738 señales). Tokio, el 9-nov, con `curated_tickers.BOLSAS_APAGADAS`: Hoya, Obic y Daifuku siguen en su tier, pero no se puntúan

**La portada es «Qué hacer hoy» (`/hoy`, `pages/Hoy.tsx`, 3-dic-2026)**: comprar (Prioridad con peso), vender si la tienes (ideas cerradas por la regla en 7 días), mantener si la tienes (Prioridad sin dinero nuevo y abiertas sin motivo de venta) y la cartera frente al S&P en compacto. Sale solo de lo publicado; lo de cada posición, en Mi cartera. El Centro de mando y Cerebro se borraron el 4-dic (`/dashboard` lleva a `/hoy`)

**Módulos de trader, en pausa (3-dic-2026)**, con el mismo patrón que Europa: interruptor `MODULOS_DE_TRADER` en `daily-analysis.yml` (VCP, reversión a la media, rebotes, vigía de resultados, flujo de opciones) y `NUEVAS_LEAPS` en `leaps-scan.yml` (el monitor de las LEAPS que ya tiene el usuario sigue). Medidos, no ganaban (LEAPS: 27 % de aciertos y -17 % de media a 90 días; rebotes: 31 % y -1,5 %; opciones: eco) o no son su forma de invertir. Sus ficheros de entonces, en `data/pausado_modulos_trader/`; las rutas enseñan `pages/EnPausa.tsx`. El menú quedó en Hoy, Ideas, Consulta y Herramientas. Para encender: 'on' y las rutas en `App.tsx`

**Lo que no decide, en pausa (4-dic-2026)**, mismo patrón: interruptor `LO_QUE_NO_DECIDE` en `daily-analysis.yml` (macro, estrés y países, calendario económico, rotación sectorial, bonos, materias primas con su narrativa y su verificador, Cerebro, «¿Entro hoy?», analizador y patrones técnicos, predictor ML, opciones antes de resultados, trampas de dividendo, contrarian, backtest viejo y post-mortem). Medido, nada de eso cambia qué comprar ni cuándo vender. Sus ficheros, en `data/pausado_lo_que_no_decide/`; sus rutas (`/macro-radar`, `/sectors`, `/bonds`, `/commodities`, `/dividend-traps`, `/backtest`) enseñan `EnPausa`. Se borraron las páginas sin datos vivos (Centro de mando, Cerebro, Calibración, Estadísticas, Corrupción, Contrarian, Strategies). Mi cartera ya no pinta Cerebro (EXIT, TRAP, SMART $), el «Bounce» ni la exposición macro, solo la tesis rota; la ficha, sin «Señales técnicas»; Value US, sin aviso macro. Siguen: el filtro técnico (escribe `entry_readiness`, columna obligatoria y dato de la ficha), los catalizadores (Calendario y ficha) y los insights (la nota de directivos y la fecha que usa el control de salud). Consulta quedó en «¿Y esta?», Calendario, Directivos, Valoración y Comparar

**«¿Y esta?» (`/consulta`, `regla_cualquiera.py`, `/api/regla/<ticker>`, 4-dic-2026)**: la regla de Value US para cualquier empresa de EE. UU. Las del universo enseñan lo publicado (`value_estado.csv`); las de fuera se calculan en Railway con las cuentas de la SEC (`cuentas_sec.py`: BPA diluido publicado a la base de hoy con los splits posteriores a su publicación, solo 10-K, etiqueta del año con quince días de margen) y lo que sería Prioridad se dice «a falta del estudio de las noticias». Mapa de tickers en `data/cik_por_ticker.json` (NYSE y Nasdaq con ventas de 500 M$ algún año). La portada pasa los pesos a acciones y euros en el navegador (`lib/hoyEnAcciones.ts`, `/api/portfolio-prices` con divisa y cambio a euros). **Ampliar el universo, medido el 4-dic sin saber el final** (las 500 mayores de cada enero, 2016-26): cada idea gana algo al S&P (mediana +2-6 puntos), pero la cartera rinde menos que el S&P tras impuestos y cae más (−34 % frente a −24 %). El universo curado se queda y las altas siguen una a una

Orden del pipeline (GitHub Actions):
```
bandas_per → super_score_integrator → ai_quality_filter
→ entry_exit → thesis_generator → super_dashboard_generator → portfolio_tracker → ticker_data_cache
```

**Cálculo diario: cuatro avisos y un `turno` (3-dic-2026)**: GitHub arrancaba el de las 00:17 UTC con 15-21 h de retraso o no lo arrancaba. Hay tres avisos de repuesto (03:41, 07:23 y 11:53 UTC, todos antes de que abra Wall Street) y el trabajo `turno` deja calcular solo al primero tras cada cierre (21:00 UTC): hecho = core-scoring con éxito; tras dos fallidos no reintenta solo. `concurrency` impide dos a la vez. A mano corre siempre: no hace falta lanzarlo salvo para aplicar un arreglo el mismo día. Una ejecución saltada sale en verde y dura segundos. **De martes a sábado desde el 6-dic**: el cierre del viernes se calcula el sábado (antes, el lunes de madrugada). El último cierre es el del último día laborable (`turno`, `data_freshness_watchdog.ultimo_cierre_exigible`, `StaleDataBanner.ultimoCierreExigible`): no medir la frescura en horas, que el lunes el dato del sábado es el último que hay. La sincronización con IBKR va igual. El caché de fichas (`docs/ticker_data_cache.json`) solo lleva nombre, sector, industria y precio (una descarga, ~20 s; antes 200 días de precios que nadie leía, 16 MB y 7 minutos), y el integrador ya no escribe copias fechadas en JSON de las listas

**Revisor nocturno (`revisor_nocturno.py`, 11-nov-2026)**: tras el briefing lee lo publicado (lista de Value US, cambios desde ayer, ventas de lo que fue Prioridad, briefing) y abre una incidencia de GitHub con la etiqueta `revisor` por lo que no cuadra: datos que van y vuelven (sin IA) y lo que Claude ve al leerlo, con la cita literal del dato o se descarta. No toca la lista ni manda Telegram. El usuario no quiere intervenir: **al empezar una sesión en este repo, mirar `gh issue list --label revisor` y arreglar lo que haya** sin esperar a que pregunte. Lo que no sea un problema se cierra como «not planned» y no vuelve a abrirse; lo cerrado como arreglado sí, si reaparece. Lee solo `docs/` (repo público): su paso no tiene las claves de Supabase. Desde el 20-nov abre también una por cada control del Coherence Check que falle (los ⏳ no): el rojo del job solo lo veía quien abría el correo

## Reglas críticas de código

### Python (backend)
- **NUNCA dar scores cuando el dato es default/missing**: `fundamental_score == 50.0` y `ml_score == 50.0` significan dato ausente — no puntuar
- `negative_roe == True` → `value_score = 0` (HARD REJECT)
- `analyst_upside_pct < 0` → `value_score = 0` (sobrevalorado)
- `analyst_upside_pct >= 30` (`UPSIDE_ALTO`) NO es un descarte: decide la **valoración propia** (DCF/P-E, `value_bands.respaldo_propio`). Con respaldo propio cuenta como cualquier otro; sin él se penaliza. El usuario (27-oct-2026): «las valoraciones de los analistas están bien, pero nosotros también calculamos precio objetivo y sabemos hacerlo». El antiguo «0% de acierto» eran 14 empresas de software/datos
- **Los topes de cordura de los modelos propios, solo con la divisa distinta** (`value_bands.divisa_distinta`, 17-dic-2026): P/E por encima de +150 % (`UPSIDE_PE_ABSURDO`), cualquier modelo por encima de +200 % (`MODEL_UPSIDE_SANE_MAX`) y los techos de `data_integrity` se aplican solo cuando la cotización y las cuentas van en divisas distintas (ADR: ATLKY +570 %, VCISY +214 %). En las de misma divisa dejaban sin valoración propia a lo más barato frente a su historia: INTU a 11 veces beneficios con 40 de mediana (+252 % por P/E, +205 % por DCF) y otras 19. El usuario: «quita filtros absurdos». Medido antes en la simulación 2021-26: ideas cerradas +6,3 / +5,0 de mediana contra el S&P (antes +5,0 / +4,2), cartera 17,9 / 18,7 % al año (17,2 / 18,3), misma peor caída; peor en las abiertas (10 frente a 8, media -17,7 frente a -13,5). Se mantiene la guarda del P/E con BPA de yfinance (MKC) y el techo del PER histórico (45x, decisión del usuario)
- **Idea VALUE = barata según NUESTRA valoración** (`respaldo_propio`: triangulado ≥10% y sin divergencia ALTA) **y con las ventas sin caer**, ni en el último trimestre ni en el último año cerrado (`rev_growth_yoy ≥ 0`, `ventas_anual_pct ≥ 0`; sin el dato trimestral, fuera). Lo aplica `value_bands.motivo_fuera_de_value` en US y Europa. Una buena empresa a precio justo no es VALUE
- **La nota de Value US no es una suma** (`value_bands.nota_value`, 7-nov-2026). PRIORIDAD (80-100): ventas del último año ≥10% **y** PER a más de 1σ bajo su media de 10 años (o de los que tenga desde 24 meses, `per_meses`: el usuario, 1-dic-2026, con UBER a 46 meses, «compararlo con su PER histórico y ya está»; no cambió el grupo de nadie). OBSERVAR (40-60): el resto de la puerta, con `value_falta` diciendo qué le falta. Dentro de cada grupo ordena lo barata (PER contra su historia y FCF yield). NO añadir puntos a la nota: había más de 25 ajustes (insiders, opciones, Cerebro, Piotroski, analistas, antigüedad...) y medidos no predecían o iban al revés; quedan como datos de la ficha. Medido contra el universo actual en dos periodos: PRIORIDAD +8,8 a 12 meses en 2020-25 (SPY +5,6) y +6,4 / +13,1 a 90 / 180 días en 2026; crecer sin estar barata -7,5 y -4,1; la puerta sola -0,4 / -0,2. Son pocas empresas y 2024 salió -17: es lo mejor medido, no una garantía
- **Una Prioridad se mantiene hasta que tenga motivo de venta** (`nota_value(df, ayer, veredictos)`, `value_mantiene`, 1-dic-2026): se entra con el PER a -1σ y se sale a -0,75σ, en la lista igual que en la cartera; lo de ayer sale de `docs/value_estado.csv` antes de reescribirlo. El usuario: «me preocupa que entren a Prioridad y salgan a los dos días» (ADSK, cuatro veces con el PER entre -0,91 y -1,06σ). El verificador de fichas ya no oculta una Prioridad: la publica con `en_revision` y el revisor abre incidencia (`ai_pick_verifier.bloquear_salvo_prioridad`); lo demás sigue fail-closed. La venta por «analistas bajo el precio» no está medida: no hay objetivos históricos antes de abril de 2026. Por eso, desde el 3-dic, **para entrar se pide el objetivo de los analistas un 5 % sobre el precio** (`MARGEN_ANALISTAS_PARA_ENTRAR`) y se sigue vendiendo bajo 0, decisión del usuario: todo lo que entró con menos salió pronto (PAYX en 7 días, BRO en 17 y luego en 1, con +0,7 %). Sin analistas no se pide
- **Las que pueden doblar (`value_bands.puede_doblar`, 8-nov-2026)**: si DCF y P/E propios (sin el consenso, `recorrido_propio`) le ven +100 % o más, decide la tendencia del beneficio (`bpa_sobre_tendencia_pct`). Con el BPA más de un 50 % sobre su tendencia es beneficio de pico y se VETA (-9,9 y -28,5 a 12 meses en 2020-23 y 2024-26: OXY, NUE, COF, PGR...). Con el beneficio en su tendencia sube a PRIORIDAD aunque no crezca al 10 % (`value_dobla`; +23,5 y +21,6). Sin tendencia, ni una cosa ni otra. Más recorrido NO gana por sí solo (>=100 % en general: -4,9), y con ventas cayendo tampoco (+26 y luego -11): no hay excepción a la puerta. Es lo más fino de lo medido; el tracker lo guarda aparte. **La venta por «ventas bajo el 10 %» también se aplica a las que entraron por doblar** (medido el 3-dic con la simulación: quitársela baja la cartera de 18,3 a 17,3 % al año, de 17,9 a 15,9 en 2024-26; deja correr a UNH, STZ o HRI pero ata a CHTR de 2022 a 2026, -36 % con el S&P en +86)
- **El beneficio de pico se veta en toda la lista** (`value_bands.vetos_value`, 10-nov-2026), no solo en «puede doblar»: PGR entró en PRIORIDAD con el BPA un 98 % sobre su tendencia porque el recorrido era +73 %. En toda la puerta, -6,9 y -11,9 a 12 meses (2020-23 y 2024-26); dentro de PRIORIDAD, -10,2 y -14,1 frente a +17,6 y +8,9 de las que tienen el beneficio en su tendencia. Sin tendencia no se veta. La distancia al máximo, medida a la vez, no separa
- **Avisos de PRIORIDAD (`value_avisos`): se dicen, no puntúan.** Deuda alta (deuda neta > 2 veces el EBITDA, `DEUDA_ALTA`, de TIKR vía `bandas_per.deuda_neta_ebitda`; no en financieras; peor en las dos auditorías pero arrastrado por CHTR y BRO). Frenazo (último trimestre más de 10 puntos bajo el año, +4,1 frente a +7,6 a 90 días en 2026) y recorte de consenso de BPA de más del 5 % en 13 semanas. En noviembre las «ventas del último año» son un ejercicio cerrado hace diez meses (BSX: +19,9 con el trimestre en +1,4). Si aparece medida suficiente para vetar, se veta; hasta entonces, un aviso no cambia ni grupo ni nota. Medido el 10-nov con las cuentas trimestrales de la SEC (2020-26, dentro de PRIORIDAD): el frenazo no separa (+23,7 frente a +9,7 en 2020-23; -2,1 frente a +8,0 en 2024-26), las ventas de los últimos cuatro trimestres en lugar del ejercicio cerrado tampoco, y crecer comprando empresas (BRO) tampoco
- **Las noticias las lee `why_cheap` (Claude con búsqueda), y DETERIORO veta**: es el estudio que el usuario quiere que haga la app, no él. Un «sin datos» NUNCA pisa un veredicto real (`enrich_why_cheap._guardar_cache`): el 9-nov un refresco vacío borró el DETERIORO de BSX y la metió en Prioridad. «Sin datos» se reintenta al día siguiente. Al cambiar el criterio de `why_cheap_analyzer.SYSTEM`, subir `CRITERIO` para que se vuelva a preguntar. El encargo lleva la fecha de hoy (`ventana`, 18-nov): sin ella el modelo citaba resultados de 2024 como de 2026. La pérdida duradera (un regulador o un competidor que le quita precio, cuota o posición) la contesta el modelo como pregunta aparte, `perdida_duradera`, y la categoría la pone el código: con la categoría a su elección, Sonnet llamó EVENTO a FICO escribiendo que le habían congelado el precio (11-nov)
- **Sin estudio no hay PRIORIDAD** (11-nov-2026, `value_bands.sin_estudio_a_observar`): sin causa de la caída estudiada, una PRIORIDAD se publica en OBSERVAR con `value_falta = FALTA_ESTUDIO`, y `coherence_check` lo da por bueno. Fail-closed, como el gate de datos. Las de PRIORIDAD las estudia Sonnet (Haiku si Sonnet vuelve vacío; el usuario aceptó unos 4 $ más al mes), y todo veredicto caduca al pasar la fecha de resultados que tenía al estudiarse. El vigilante avisa por Telegram de una PRIORIDAD sin estudio y de 3 o más búsquedas vacías en un día
- **La tesis no contradice a la lista** (`thesis_generator.tesis_contradice_a_la_casa`): en Value US se rechaza la que dice otro grupo o pone condiciones técnicas o un precio de entrada en la conclusión, y se cae a la plantilla, que tampoco lleva stops ni soportes. Lo mismo el briefing de Telegram (`daily_briefing.contradice_a_la_casa`): una de Prioridad es comprable, sin «mejor esperar» ni «no hay prisa»; los avisos se dicen como hechos. Su línea de acierto es la de Prioridad contra el S&P, y sin medida no se dice (decía «74 %, cifra definitiva» de la regla anterior). Recibe una sola cifra de recorrido, la de la fila (`potencial_pct`), y un mensaje con un porcentaje que no esté en sus hechos no se manda (`cifra_que_no_esta`, 23-nov: «Paychex entre 21 % y 42 %», con la fila en 21,3). Lo que les falta a las de Observar lo agrupa el código (`lo_que_les_falta`): el 24-nov la IA juntó a UBER, que crece un 18 %, con las que no llegan al 10 %
- **Medir contra el universo ACTUAL.** La puerta parecía dar +5 porque se comparaba con el universo de entonces, más amplio y peor (894 empresas en feb-mar). Y separar por ventas ANUALES, no trimestrales: un trimestre engaña (HHH +330% con el año en -16%)
- **Dentro de la puerta, caer no resta**: lo que está bajo su media descendente (ESPERAR) sale mejor a 12 meses en 2020-25 (+3,9 contra -0,7) y a 90 días en 2026 (+2,4 contra -8,0 lo que no ha caído). El timing es dato de la ficha: no ordena ni veta en Value US
- **El objetivo por P/E sale de TIKR** (`bandas_per`: mediana de 10 años × BPA normalizado) y se reescribe en `fundamental_scores.csv` para que todos lean el mismo número; yfinance solo donde TIKR no llega. Rango del múltiplo 8-45x (`value_bands`). El margen operativo es de 12 meses (`operating_margin_base`), no del último trimestre: el de Yahoo engaña en empresas estacionales
- **Para entrar en el universo curado hay que mejorar lo que ya hay** (`curated_tickers.py`, 7-nov-2026). El listón son las medianas de lo curado en 10 años de cuentas de la SEC, sin 2020-21 en las caídas; luego, un negocio que aguante. El usuario: «solo lo mejor de lo mejor». Pasar el listón no basta: ANET lo pasa y se quedó fuera por ser más del mismo ciclo de IA. LRCX entró el 8-nov por petición del usuario: «si una es mejor que otra, la app debería discernir»; entre empresas del mismo ciclo decide el peso en cartera, no el universo
- **Peso en cartera (`position_sizer.py`, 8-nov-2026)**: una posición completa (10 % desde el 11-nov, decisión del usuario; antes 5 %) por idea de PRIORIDAD, escalada por volatilidad contra el 30 % (mediana del universo), y dos como mucho por ciclo (correlación de un año >= 0,7), las de mejor nota; desde el 3-dic, también dos como mucho por tipo de negocio (`industry`, `MAX_POR_TEMA`): en 2024-26 la Prioridad se llenó de software y corredores y cayeron juntos. OBSERVAR, nada nuevo. En Mi cartera el techo es el doble de su peso normal (una completa si no es PRIORIDAD) y por encima se recorta hasta el techo. NO repartir por recorrido ni por calidad: medido, no separa dentro de PRIORIDAD de forma que se repita. El peso lo calcula la casa y la IA lo explica; nunca lo inventa, y no hay stops
- **Cartera modelo en vivo (`cartera_modelo.py`, `docs/cartera_modelo.json`, 3-dic-2026)**: la app seguida al pie de la letra desde el 9-nov-2026, primera pestaña de Resultados y una línea en la portada. Cada idea de Prioridad se compra el primer día de bolsa desde que entra, con el peso que la app le daba ESE día (libro de operaciones que solo crece; las del 9-nov iban sobre el 5 % de entonces), y se vende con la regla; el resto, en la base. Se recalcula entera cada día. **El criterio para fiarse se fijó el 3-dic, antes del resultado**: a los 12 meses (9-nov-2027), por delante del S&P tras impuestos estimados y dentro del rango de 12 meses de la simulación de ese día (−5,3 a +17,8 puntos, en números en `RANGO_FIJADO_PTS`: hasta el 4-dic se recalculaba cada día). El usuario: «compro cosas que no salen en la app; mi idea es que sea así cuando pueda fiarme del todo». No mover la meta
- **Tu cuenta frente a la app (`lib/tuCuentaFrente.ts`, 30-dic-2026)**: en Resultados → En vivo, la cuenta de IBKR del usuario junto a la cartera modelo y el S&P desde el mismo día, todo en la divisa de la cuenta (la modelo va en dólares y sin pasarla a euros la subida del dólar parecería mérito de uno). Sale de las tablas privadas de Supabase, nunca de `docs/`. Lo que hace el usuario no es la app: no mezclar los dos resultados. La rentabilidad (`lib/cuentaIbkr.ts`) cuenta lo ingresado desde por la mañana y lo retirado al cierre
- **El laboratorio (`simulacion_value.laboratorio`, 31-dic-2026)**: las reglas candidatas (`CANDIDATAS`) compiten con la de hoy en vivo desde enero de 2027, dentro de la simulación diaria. Meta fijada antes: 12 meses, 3 puntos por delante tras impuestos y 5 compras distintas; al llegar, el revisor abre incidencia y se repite el examen fuera del universo antes de tocar la regla. Nada se cambia solo. **Lo medido ese día, para no repetirlo**: 25 variantes de la regla (umbrales de entrada y salida, peso, cortes de pérdidas, calidad, recompras, comprar grandes negocios caídos) y casi ninguna mejora en los dos periodos; «no comprar cayendo en 3 meses» sí en las curadas (23,6 frente a 18,2 % al año en 2024-26) pero no en las 736 grandes de fuera (`cuentas_sec` con las 500 mayores de cada enero, 2013-26: mediana por idea de +1,2 a -0,2 y de +4,8 a +0,7), así que está a prueba y no en la regla. Una nota de ventas a tres años, precio a seis meses y recompras, aprendida en 2013-19, tampoco aguantó en 2020-26 (+7,0 puntos entre extremos y luego +1,0). **La regla de hoy fuera de sus empresas perdió con el S&P en 2013-20** (6,4 frente a 14,5 % al año) y ganó en 2021-26 (15,2 frente a 13,5): comprar barato contra su historia va por épocas. No buscar otra combinación hacia atrás sin examen con empresas y años apartados
- **Las ideas del usuario (`ideas_propias.py`, 31-dic-2026)**: salen solas de sus compras de acciones en IBKR («si tengo que rellenarlo yo, no»), con la sección «Trades» de la consulta Flex del historial. Una racha en la misma empresa con menos de 30 días de pausa es una idea; se mide la elección a 90 días contra el S&P aparte de lo que sacó operándola, y por clase de compra. Privado: Supabase, ni `docs/` ni tickers en el log
- **La base de la cartera: 80 % S&P 500 y 20 % oro** (`position_sizer.BASE_ORO_PCT`, 3-dic-2026, aprobado por el usuario). No es predicción: el oro no costó rentabilidad y recortó la peor caída (2005-26: 10,8 % y -40,5 % frente a 10,7 % y -50,8 %). La simulación la usa. **El riesgo geopolítico no mueve ese 20 % ni las compras**: medido con el índice de Caldara e Iacoviello (1985-2026), tras meses de riesgo alto el S&P hace lo mismo (+9,7 frente a +10,7 a 12 meses, signo cambiante por décadas) y el oro también (igual en 2000-09, peor en 2010-19, mejor solo en 2020-26)
- **El tracker registra TODO lo publicado** en Value US, con `value_grupo`. No volver a ponerle filtros propios: medía una cartera que la app no enseñaba
- **Resultados (`/resultados`, 3-dic-2026)**: cada idea de Prioridad con su entrada y su salida. El tracker abre una idea al publicarse en Prioridad (una abierta por empresa; vendida, volver a entrar es idea nueva) y la cierra cuando `position_sizer.motivos_de_venta` da motivo (`cerrar_prioridades`: `exit_reason = VENTA_REGLA`, `exit_motivo`, `exit_date`, al precio del cálculo; sin precio no cierra). Escribe `docs/historial_ideas.json`. Lo registrado con grupo no lleva stop ni objetivo del analista: les ponía «STOP» a INTU y «TARGET» a BRO, PGR y PAYX. La segunda pestaña es `simulacion_value.py` (`docs/simulacion_value.json`, cada día): la regla de hoy hacia atrás desde 2021, con los límites dichos en pantalla (universo de hoy, sin analistas ni noticias, DCF como 21,8x FCF; z y ventas cuadran con producción). Las abiertas van aparte y no entran en las cifras de cerradas, para no esconder pérdidas (ADBE -37 % desde ago-2025). En la auditoría del 3-dic: comprar al entrar y vender con la regla, +4,7 y +3,2 de mediana contra el S&P (75 % y 63 % de las veces) en 2021-23 y 2024-26; mantener 12 meses fijos en 2024-26 fue muy peor. La venta es lo que hace funcionar la regla. La cartera entera siguiendo la app (pesos de la app, el resto en el S&P) va en la misma simulación (`cartera`, `resumen_cartera`): +18,3 % al año frente a +13,5 % del S&P en 2021-26, empatada en 2024-26; el día que en los últimos 12 meses pasa a ir por detrás del S&P, o vuelve a ir por delante, manda un Telegram (`cambio_de_ventaja`), y solo ese día
- **Grandes inversores (`hedge_fund_tracker.py`, 13-nov-2026)**: los 79 que sigue Dataroma, sacados de sus 13F en la SEC por CIK comprobado (de los 8 de antes, 6 eran de otra entidad y la ficha solo veía a Berkshire). Dice quién la tiene y quién entra, amplía, reduce o sale, por trimestre, con los splits confirmados en yfinance. Dato de la ficha y **no puntúa**: medido el 4-dic con sus 13F desde 2013, en todo el universo que compren o vendan no anticipa nada, y dentro de Prioridad las que compraban salieron peor (+3,6 frente a +8,9 a 12 meses en 2021-23; -5,7 frente a -1,5 en 2024-26). La ficha lo enseña sin verde ni rojo. Llega con hasta 45 días de retraso
- **DCF inverso (`bandas_per.crecimiento_descontado`, 20-nov-2026)**: el crecimiento del beneficio que supone el precio de hoy. Año 1, el BPA normalizado a 12 meses de TIKR; 2 a 6, a ese ritmo; 7 a 10, bajando al terminal; descuento y terminal, los del DCF de la casa (`coste_capital_pct`, que escribe el scorer). Al lado, lo que esperan los analistas desde el año que viene (`lo_que_esperan`: años seguidos con 3 o más analistas). Va en la ficha y en `value_estado.csv` y **no puntúa**: no hay previsiones antiguas con que medirlo, y más recorrido no gana por sí solo. Es con el beneficio, no con la caja: donde el capex se come el flujo (GOOG), el precio supone bastante más
- **Huellas antes de lo malo de una empresa (22-nov-2026)**: medido, casi nada. El «BEARISH» de `unusual_flow` (prima de puts contra calls) es el eco de la caída: tras caer, las puts quedan dentro del dinero y valen más (-0,25 con los 5 días previos), y entre las que cayeron más de un 10 % las de muchas puts fueron después mejor. Por volumen no hay nada que se repita, salvo un indicio antes de resultados (con puts sobre lo normal, 21 % de reacciones de -5 % o peor frente a 13 %, en 3 de 3 temporadas de 2026, 281 casos, p ≈ 0,1): se decide con un año más de historial. Cortos fuera de bolsa de FINRA (2018-26, 255 empresas): más de lo normal no avisa ni antes de 7.119 resultados ni en las ya caídas; el nivel da una inclinación pequeña (-2 a -3 puntos a 6 meses entre extremos), no medida en Prioridad. Nada de esto entra en la ficha ni puntúa. Por eso la pantalla no da veredictos de opciones: la página de Opciones no dice alcista ni bajista ni «recogida de puts» (sin verde ni rojo), Mi cartera no pone «Flow alcista» ni «Suelo probable» y no queda la «Calidad IA» de cerebro. `financial_agent --flow-only` y `position_monitor` (alarma por «PUT sweep») están en pausa desde mayo; no reactivarlos con esa alarma
- Zona dorada de upside: **[10, 30)** — ya no puntúa en Value US; la usan Europa y el constructor de cartera. No es una regla de exclusión
- Las bandas de upside viven en `value_bands.py` (UPSIDE_MIN/GOLDEN_MAX/UPSIDE_ALTO) — integrator, tracker y conviction las importan de ahí; NUNCA hardcodear una banda inline
- `dividendYield` en yfinance ya viene en porcentaje (0.38 = 0.38%), NO decimal
- `profit_margin_pct` está en `earnings_details`, NO en `health_details`
- **Las ventas de yfinance, con `financial_cross_check.con_ventas`** (17-dic-2026): desde el 7-dic Yahoo ya no da «Total Revenue», solo «Operating Revenue», en trimestrales y anuales. Diez días con las 172 empresas sin crecimiento trimestral: la puerta de Value US echó a 51 por «sin dato de ventas» y `value_estado.csv` quedó sin grupos. Todo estado de resultados que se descargue pasa por `con_ventas`. **Yahoo alterna las dos versiones** (18-dic): la de «Total Revenue» cuadra con la SEC y la de «Operating Revenue» a veces lleva otro año anterior (Gartner +2,4 % en vez de -1,3 %: entró en Prioridad y salió al día siguiente; 33 de 172 cambiaron ese día). El scorer guarda de cuál sale (`ventas_fuente`, `ventas_trimestre`, `ventas_fecha`) y la operativa no pisa a la total del mismo trimestre en 120 días (`fundamental_scorer.ventas_con_memoria`); un trimestre nuevo sí
- **Las ventas de los bancos, de la SEC** (`cuentas_sec.corregir_ventas_financieras`, 31-dic-2026): en bancos y prestamistas las «ventas totales» de TIKR son solo las comisiones, sin los intereses (COF 10.556 M$ de 53.434), y de ahí salía `ventas_anual_pct`: FCNCA +4,5 % cuando caía un 2,2 %, FHN +17,4 en vez de +7,2. Se corrige al final del enriquecimiento semanal, donde no llegan al 60 % de lo que esperan los analistas; sin la SEC se quitan. Y un «año» corto por cambio de cierre fiscal no es un año (FERG, cinco meses: -56,7 %): `bandas_per.ventas_anuales` no da dato
- **Lo que Yahoo no tiene, de la SEC** (`cuentas_sec.ventas_al_dia` y `flujo_al_dia`, 31-dic-2026): Yahoo deja vacío el último trimestre semanas después de publicarse y la app seguía con el anterior sin decirlo: STZ «ventas cayendo -3,3 %» con agosto en +6,1; AMZN con +7.700 M$ de caja libre (ejercicio 2025) cuando la de doce meses era -46.900; 26 de 144 con la caja libre de hace un trimestre o más. Pasados 110 días del último trimestre se mira la SEC, y solo se usa si en el periodo que tienen los dos coinciden (JKHY capitaliza software que la SEC pone aparte). La fecha va en `ventas_trimestre` y `fcf_hasta`. **Los sábados el revisor contrasta las ventas de todas las de EE. UU. con la SEC** (`contra_la_sec`) y abre incidencia solo si con la cifra oficial la regla contestaría otra cosa: de las 144 auditadas ese día habría señalado FCNCA, FHN y STZ, y ninguna más
- **Los periodos se emparejan por FECHA, nunca por posición** (`financial_cross_check.mismo_periodo_hace`, `ultimos_seguidos`, `tramo_seguido`; 11-nov-2026). yfinance deja a veces vacío un trimestre intermedio y `iloc[4]` pasaba a ser el de hace cinco, y «los cuatro últimos», quince meses: ese día, 16 del universo con el crecimiento de ventas mal (BAC +9,2 en vez de +3,2; AMZN +20,4 en vez de +12,1). Sin el periodo de hace un año no hay dato. Ya se había arreglado en `conviction_filter` y seguía vivo en el scorer; hay un test que lo vigila en todos los módulos. El FCF también (`financial_cross_check.flujo_y_capex`, 18-nov-2026): restaba el capex del último ejercicio al flujo operativo de doce meses, y con la inversión en IA GOOG salía con 88.150 M de FCF cuando eran 19.700
- **El mercado no decide (20-nov-2026)**: la app no anticipa caídas ni frena compras por ellas. Medido con la regla de hoy, punto en el tiempo, en 2021-25: la Prioridad comprada con el S&P un 8 % o más bajo su máximo, +33,9 a 12 meses (+16,2 sobre el S&P en 16 meses, casi todos de 2022; la primavera de 2025 salió -25,5); el resto del tiempo, +13,8 (-3,1). Desde 1993, de 12 correcciones de más del 10 %, solo 4 avisaron el mes antes (VIX ≥ 25 o S&P bajo su media de 200). Lo que sí hace es describir: el briefing dice la caída el día que la del S&P llega a otro tramo del 5 % (`daily_briefing.mercado_hoy`, unas 4 veces al año) y el radar no dice «calma» con el S&P a -8 % o el Nasdaq a -10 % (`macro_radar.con_el_mercado`). `market_regime.json` está en `.gitignore` y no se archiva: no sirve para comparar con ayer, y su «AVOID» es de trader. **Prever el inicio de una caída tampoco** (estudio del 20-nov, 21 correcciones desde 1962, 13 señales con el umbral fijado de antemano y su retraso de publicación): ninguna estaba encendida en el pico en más de 8, y esas (curva, CAPE) lo estaban un tercio de los días; un modelo con todas, entrenado solo con el pasado, AUC 0,66; salir a letras con cada señal ganó menos que quedarse en 10 de 11, y la que ganó (tendencia y paro a la vez) pierde desde 2009. Lo que sí separa, ya en -10 %, es la recesión: comprar ese día, +11,6 a 12 meses sin ella y -7,3 con ella (7 de 21)
- **Nada de Claude desde Railway** (5-dic-2026): `claude_budget` guarda el gasto en `docs/claude_budget.json` y el disco de Railway se pierde en cada despliegue, así que lo que se llama allí ni se cuenta ni lo para el tope. En noviembre el contador marcaba 16,12 $ y Anthropic cobró 32,29 $; el análisis de IA de Mi cartera (Sonnet en cada análisis) y el contrato de opciones sugerido se quitaron ese día (Mi cartera enseña lo de la casa: peso, objetivo, motivo de venta, tesis rota). `/api/leaps/<t>` aún llama a Sonnet, pero su página está en pausa. Las tesis con IA, solo para Prioridad (`thesis_generator._merece_ia`): Observar lleva la plantilla
- MA filter: si falla por rate-limit ("Too Many Requests"), NO penalizar (-20pts se salta)
- Sin fallbacks silenciosos: si el dato falla → no score, no número inventado

### CSS / Frontend
- **NUNCA usar `overflow: hidden` en `.glass`** — usar `overflow: clip`
  - `overflow: hidden` crea un scroll container que rompe `position: sticky` en los thead
  - `overflow: clip` tiene idéntico efecto visual pero NO crea scroll container
- **`.liquid-glass` (desenfoque con brillo y biselado, `index.css`) solo en elementos hero**: modales, tarjeta líder de una página, toolbars/barras siempre visibles. **NUNCA en listas o tablas**: pesa más que `.glass`, que es lo que va en todo lo demás
- **`backdrop-filter` se escribe solo, sin `-webkit-` al lado.** Con las dos líneas el minificador deja únicamente la prefijada y Chrome se queda sin desenfoque; con la estándar sola genera las dos. Y nunca con `url()`: se copia al prefijo y Safari, que no lo entiende, lo perdería entero. Hay test en `css.test.ts`
  - Si un elemento `.liquid-glass` necesita scroll interno (ej. una barra horizontal), el `overflow-x-auto`/`overflow-y-auto` va en un div INTERNO, nunca en el propio `.liquid-glass` — este ya fija `overflow: clip` para sus pseudo-elementos y lo pisaría
  - Tiene piel propia para modo claro (`:root:not(.dark) .liquid-glass`, sección "MODO CLARO — tranquilo"): los highlights blancos del oscuro se lavan sobre fondo claro, así que ahí no imita cristal — es la misma tarjeta blanca elevada un piso más, con sombra en vez de brillo
- Las tablas usan `thead th` con `position: sticky; top: var(--topbar-height, 50px)`
- **Un dato → un único dispositivo de énfasis.** El kit de la app tiene 8 formas de marcar "esto importa" (borde de color, badge bg+border+texto, ring/glow, `.glow-border` rotatorio, text-shadow glow, barra de acento, clases `.grade-A/B/C/D`, punto pulsante). Para un mismo dato (ej. "este pick es bueno"), usar SOLO UNO — nunca apilar borde de Card + badge del mismo color + icono del mismo color + barra de progreso del mismo color encima. Si ya hay un ring/glow o un badge marcando el dato, la tarjeta que lo contiene va neutra (`.glass` sin borde de color)
- **Dos voces, no una con dos brillos.** Oscuro = glassmorphism + Cybertruck
  (cian eléctrico `194 100% 48%`, esquinas de `0.25rem`, orbes, brillos). Claro =
  Apple tranquilo (`#f5f5f7` de fondo, tarjeta blanca, `#1d1d1f` de texto, UN
  acento azul `210 100% 43%`, esquinas de `0.75rem`, elevación por sombra y nada
  de brillo ni animación de fondo). El claro NO es el oscuro con más luz: los
  realces que dan profundidad sobre casi-negro se lavan sobre casi-blanco, y
  compensarlos subiendo saturación es lo que hacía que se leyera como ruido
- **Contraste verificado, no supuesto.** Todo color nuevo del modo claro se mide
  contra fondo (`#f5f5f7`), tarjeta (`#fff`) y relleno (`#e5e5ea`) antes de
  entrar: AA de texto normal es 4.5, y aquí casi todo es texto pequeño. El azul y
  el verde de Apple no llegan tal cual (4.31 y 4.04) — van dos puntos de
  luminosidad más abajo
- **Mobile-first, el usuario usa la app sobre todo en el móvil**:
  - Todo `grid-cols-N` nuevo (N≥2) empieza en `grid-cols-1` salvo que el contenido de cada celda ya sea compacto de forma demostrable (texto ≤0.75rem, ≤2 líneas) — entonces puede ir fijo en 2-3 columnas sin prefijo
  - Toda fila `flex` con 3+ hermanos (badges, filtros, stats) lleva `flex-wrap`
  - Elementos clicables (no decorativos) con texto `text-[0.5rem]` a `text-[0.68rem]` necesitan padding suficiente para un área de toque razonable — ver el bloque `@media (max-width: 640px)` en `index.css` (tap targets, overflow de StatCards, gap de filter bars)
  - El suelo de tamaño de fuente en `index.css:128-142` (`text-[0.5rem]`–`text-[0.68rem]` → mínimo legible en mobile) ya existe — no hace falta repetirlo por página
- **Nada de emoji como icono.** Los pinta el sistema, a todo color y con su
  propio estilo, así que junto a texto en versalitas y a otros iconos se ve que
  están pegados y no diseñados. Todo icono sale de `lucide-react`. Excepciones
  permitidas: banderas de país (no hay equivalente de línea) y símbolos
  tipográficos que se pintan con la fuente y el color del texto (← ↑ ✓ ✗ ⌘ ★).
  Hay un test (`src/test/sinEmoji.test.ts`) que lo comprueba y también vigila
  que no vuelvan `slate/zinc/gray/neutral/stone`, que son tonos fijos y no
  cambian con el tema
- **Señales de ticker → `SignalBadge`** (TRAP, EXIT, SMART MONEY, SQUEEZE,
  EARNINGS, LISTO…): cinco tonos con significado (`favor`, `aviso`, `alarma`,
  `info`, `neutro`) y dos tamaños (`micro` para filas densas, `normal` para
  tarjetas). Cada página las dibujaba por su cuenta y no coincidía ninguna
- **Convención de tamaño de icono** (lucide-react `size={N}`): 3 pasos, no valores sueltos — `12` (micro, inline junto a texto `text-[0.6-0.68rem]`: badges, pills de filtro, stats compactas), `16` (estándar, la mayoría de iconos de UI: botones, filas de lista, `PageHeader`), `20-22` (hero, solo títulos de página o tarjetas líder). No introducir tamaños intermedios (14, 18) en código nuevo
- **Componentes canon a preferir sobre reimplementar a mano**: `PageShell`
  (cabecera + loading + error de una página, ver abajo), `PageHeader`
  (título+subtítulo de página), `EmptyState` (icono+título+subtítulo centrado
  para "sin datos"; con `compact` para huecos dentro de una tabla o tarjeta, que
  es donde el normal —`py-16`, icono `4xl`— no cabe), `.filter-btn`/`.filter-label`
  (pills de filtro con estado activo, variantes `.active`/`.active-red`/`.active-amber`),
  `.table-x-wrap` (scroll horizontal de tablas sin romper sticky thead), `Button`
  (shadcn, solo para CTAs reales — no para pills de filtro/tab, que fuerza
  `h-9`+`[&_svg]:size-4` y agranda controles pensados para ser compactos)
- **La cabecera de página NUNCA va después del early return de loading/error.**
  Era el patrón de 26 páginas (`if (error) return <ErrorState/>` antes de pintar
  nada), y el efecto es que cuando la API no responde la pantalla se queda con un
  mensaje de error y sin decir en qué sección estás. Usar `PageShell`, o extraer
  la cabecera a una constante y devolverla también en esos caminos
- **No añadir padding propio al div raíz de una página**: `<main>` ya aplica
  `p-5 md:p-8`. Cuatro páginas se lo sumaban y acababan con márgenes distintos al
  resto de la app
- **Objetivo táctil**: el mínimo del HIG de Apple es 44×44pt. Los controles de la
  app son más pequeños a propósito (densidad), así que la zona sensible se amplía
  con un pseudo-elemento —`.topbar-action::after` / `.filter-btn::after`— en vez
  de agrandar el control. Al añadir un control compacto nuevo, darle ese
  tratamiento en lugar de subir su tamaño
- **Pestañas dentro de una página**: dos familias y solo dos — `.seg-tab`
  (segmented, con `.active`) y `.underline-tab` (subrayado, para grupos de
  muchas). `PageTabs` añade encima su indicador deslizante (`layoutId`). No
  inventar una tercera: llegó a haber cinco implementaciones distintas
- **Desplegables**: `.select-control`, mismo lenguaje que `.filter-btn`
- **Nada de colores de paleta ajena** (`text-slate-*`, `zinc`, `gray`…): son
  tonos fijos que no cambian con el tema. Usar los tokens (`text-muted-foreground`)
  o `var(--token)` en línea
- **Los tokens de color YA SON colores**, no tripletes sueltos: `--primary: hsl(210 100% 43%)`.
  Se usan `var(--primary)` a secas, y para opacidad
  `color-mix(in oklab, var(--primary) 20%, transparent)` — nunca `hsl(var(--primary))`
  ni `hsl(var(--primary) / .2)`. Con un triplete dentro, cualquier `color-mix` o
  cualquier hoja ajena que consuma el token se cae entera y en silencio: así se
  rompían 46 de los 89 tokens de HeroUI. Hay dos tests en `css.test.ts` que lo vigilan
- **Un `<h1>` por página, y solo uno.** Si la página es pestaña de un
  contenedor, el h1 lo pone la subpágina, no el contenedor. Si el título ya lo
  dice la pestaña activa, usar `tituloOculto` en `PageHeader`: el h1 sigue ahí
  para lectores de pantalla pero no se ve, y así no se dice dos veces lo mismo
  en la misma pantalla (le pasaba a /value y al Centro de mando)
- **La barra superior enseña el título solo cuando la página no lo está
  enseñando ya** (patrón de iOS). Lo detecta sola buscando un encabezado
  visible en `main`: no hay lista que mantener, pero un título que se pinte
  tras cargar necesita que el `MutationObserver` de `TopBar` lo vea
- **Prueba de humo de la web** (`tests/e2e/test_humo_web.py`, workflow `e2e.yml`, 11-nov-2026): cada ruta de `lib/prefetch.ts`, en un móvil de 390px, en los dos temas, con Railway y Supabase cortados y los datos de `docs/` del commit. Falla con una excepción, un «NaN»/«undefined» pintado, más de un `<h1>` o ancho de más. Corre tras cada cálculo diario y cada cambio de `docs/app`, y si falla abre una incidencia del revisor. En local: `~/.cache/sa-tools-venv/bin/python -m pytest tests/e2e`
- **Toda página: vista sencilla por defecto y «Vista avanzada»** (12-nov-2026, `components/MasDatos.tsx`: `useMasDatos(pagina)` + `BotonMasDatos`). El usuario: «dale una vuelta a todas y simplifícalas con opción de vista avanzada, que la aplicación sea más amigable». Por defecto, la respuesta a la pregunta de la página en lenguaje normal (sin σ, R:R, Piotroski, VCP); en la avanzada, los datos, nunca veredictos de reglas anteriores. El hook va antes de cualquier `return` anticipado
- **Una fila de Value US dice su grupo y nada en contra** (12-nov-2026): Prioridad u Observar, por qué en una línea, nuestro potencial (`upside_triangulated_pct`) y el precio. Una sola vista; «Vista avanzada» añade números (nota, caja libre, analistas, dividendo, resultados, sector) para quien los quiera, nunca veredictos. El timing (ESPERA/VIGILA), Cerebro (EXIT/TRAP), el grado A-D y el R:R con stop son de reglas anteriores y no vuelven: el usuario no sabía si eran para entrar («tiene que ser intuitivo para un usuario»). Los textos, en lenguaje normal: PER en números frente a su media, no en σ. Lo vigilan `valueDecision.test.ts` (todas las combinaciones) y la prueba de humo (móvil y escritorio, con y sin vista avanzada). Al cambiar la regla, quitar de la pantalla lo que decía la anterior
- **La app se actualiza sola** (`main.tsx`, `registerSW`): al tomar el control una versión nueva, recarga; busca versión al volver a la app y cada media hora. Los CSV/JSON van «red primero» (la copia guardada, solo sin conexión). El 12-nov el usuario vio la tabla de antes de un arreglo ya publicado
- **Precarga de rutas**: `lib/prefetch.ts` mapea cada ruta del menú a su
  `import()`. Al añadir una ruta nueva hay que añadirla ahí también — hay un
  test que lo comprueba, porque olvidarlo no da ningún síntoma
- **Tipografía en móvil**: el bloque "ESCALA TIPOGRÁFICA EN MÓVIL" de `index.css`
  colapsa los ~32 tamaños arbitrarios a cinco escalones (11/12/13/14/16px) con
  suelo de 11px. Si se usa un `text-[N rem]` nuevo, añadirlo a ese bloque o no
  quedará normalizado

### Frontend (React)
- **Nunca escribir `$` delante de un precio.** Usar `precio()` de `lib/moneda.ts`,
  que deduce la divisa del sufijo de bolsa. La lista principal tiene 13 tickers
  que no cotizan en dólares, y **Londres cotiza en PENIQUES**: Auto Trader a
  489,80 se enseñaba como "$489.80" cuando son 4,90 £. Un `.L → '£'` tampoco
  vale — el símbolo correcto con la magnitud equivocada engaña más
- CSVs en producción vienen de GitHub Pages (`VITE_CSV_BASE`), NO de Railway
- Railway API solo tiene snapshot del momento del deploy
- `getCsvUrl()` / `downloadCsv()` en `frontend/src/api/client.ts`
- Watchlist persiste en localStorage con key `sa-watchlist-v1`

## Archivos clave

| Archivo | Descripción |
|---------|-------------|
| `docs/fundamental_scores.csv` | Datos fundamentales por ticker |
| `docs/value_opportunities.csv` | Output VALUE (sin filtrar) |
| `docs/value_opportunities_filtered.csv` | VALUE filtrado por IA |
| `docs/momentum_opportunities.csv` | Output MOMENTUM |
| `docs/portfolio_tracker/recommendations.csv` | Historial de recomendaciones |
| `docs/portfolio_tracker/summary.json` | Resumen de performance |
| `ticker_api.py` | Flask API — todos los endpoints |
| `frontend/src/pages/` | Páginas React |
| `frontend/src/hooks/useTechnicalData.ts` | Cache compartido de señales técnicas (patrón listener) |

## Perfil del usuario

- Inversor VALUE/GARP estilo Lynch, NO trader momentum Minervini
- **Vende a PRECIO OBJETIVO por valoración, no a un % fijo de ganancia.** No
  existe un "objetivo del 5-10%" — eso figuraba aquí y el usuario lo desmintió
  el 11-ago-2026. Nunca proponer salidas por porcentaje ganado ni por niveles
  técnicos: el objetivo se calcula (múltiplo × BPA limpio, DCF, consenso).
  **Excepción desde el 11-nov-2026, decidida por él: lo que fue PRIORIDAD se vende
  cuando deja de serlo** (`value_bands.motivo_de_venta`), no al objetivo: PER por
  encima de -0,75σ (entra por debajo de -1σ), ventas anuales bajo el 10 %, fuera de
  la puerta, descarte duro o DETERIORO. «No lo sé» no vende. Medido en 2020-26 al
  10 % por idea: misma rentabilidad (+21 % frente a +20 %), mucho más constante
  (gana al S&P a 12 meses el 87-89 % de las veces frente al 75 %). Lo aplican el
  aviso de venta y Mi cartera (`position_sizer.motivos_de_venta`), solo a lo que el
  tracker registró en PRIORIDAD; el estado de todo el universo lo escribe el
  integrador en `docs/value_estado.csv`
- **La calidad del negocio modula la salida**: en una empresa excepcional
  (tipo MCO — margen operativo 49%, ROE 77%) aguanta hasta el objetivo
  completo; en una que no lo es tanto, vende antes de alcanzarlo. Así que un
  veredicto de venta necesita DOS cosas: el precio objetivo y qué tan buena es
  la empresa comparada con las mejores de su cartera.
- **El horizonte mínimo de medición es 90 días** (`horizontes.py`). Nada de
  7/14/30d: el usuario vende a precio objetivo por valoración, no a fecha, y
  medido sobre el tracker el edge del sistema NO EXISTE a corto (29% de
  aciertos a 7d, 55% a 90d, 71% a 180d). Un 29% a una semana no dice que el
  sistema falle, dice que todavía no ha pasado nada. **Excepción**: rebotes
  técnicos y setups de entrada (`MEAN_REVERSION`, `BOUNCE_BROAD`,
  `ENTRY_SETUP`) sí son de corto plazo por diseño y llevan su propio plazo.
  Hay un test que impide bajar el mínimo
- Busca empresas **baratas por algo circunstancial, sin que empeoren el negocio ni los números** (5-nov-2026). Dijo también que no compra cerca de máximos salvo negocio excepcional (tipo MSFT), pero el mismo día pidió que decidieran los datos («la idea es ganar dinero, descubre qué funciona mejor») y medido no restaba: la app filtra por lo que sí separa, las ventas cayendo. **Excepcional**, para modular la venta = margen en el cuartil alto y además ROE alto (MCO) o ventas ≥10% (MSFT) Medido el 7-nov-2026 con la puerta actual: dentro de la lista, lo que no ha caído es lo peor, así que su intuición tenía base aunque la distancia al máximo sola no separe
- Prefiere 0 señales antes que señales falsas
- Evitar sugerir compras sin análisis fundamentales sólidos

## Antes de modificar

1. Leer el archivo antes de editarlo
2. No crear archivos nuevos a menos que sea imprescindible
3. No añadir abstracciones para uso único
4. No añadir comentarios obvios ni docstrings a código no modificado
5. Ante errores de build: diagnosticar causa raíz, no hacer `--no-verify`
