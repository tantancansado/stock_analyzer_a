import { describe, it, expect, vi } from 'vitest'
import { aniosDeHistoria, esListo, getValueDecision, hayFrenoDeEntrada } from '@/lib/valueDecision'

// The module under test has no external dependencies — no axios or supabase mocks needed.
vi.mock('axios', () => ({ default: { create: vi.fn(() => ({ get: vi.fn(), post: vi.fn(), interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } } })) } }))
vi.mock('@/lib/supabase', () => ({ supabase: { auth: { onAuthStateChange: vi.fn(() => ({ data: { subscription: { unsubscribe: vi.fn() } } })), refreshSession: vi.fn() } } }))

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/** Minimal valid ValueOpportunity row — passes all quality gates. */
function makeRow(overrides: Partial<Parameters<typeof getValueDecision>[0]['row']> = {}) {
  return {
    ticker: 'TEST',
    company_name: 'Test Inc',
    current_price: 100,
    value_score: 70,
    conviction_grade: 'A',
    analyst_upside_pct: 20,
    risk_reward_ratio: 2.0,
    days_to_earnings: 30,
    ...overrides,
  }
}

// ---------------------------------------------------------------------------
// AVOID — EXIT signal
// ---------------------------------------------------------------------------

describe('getValueDecision — EXIT signal', () => {
  it('returns avoid when hasExit flag is true', () => {
    const result = getValueDecision({ row: makeRow(), hasExit: true })
    expect(result.kind).toBe('avoid')
    expect(result.label).toBe('Evitar')
    expect(result.headline).toContain('señal de salida')
  })

  it('returns avoid when row.cerebro_signal is EXIT', () => {
    const result = getValueDecision({ row: makeRow({ cerebro_signal: 'EXIT' }) })
    expect(result.kind).toBe('avoid')
    expect(result.headline).toContain('señal de salida')
  })

  it('EXIT takes priority over TRAP when both are set', () => {
    const result = getValueDecision({ row: makeRow({ cerebro_signal: 'TRAP' }), hasExit: true })
    expect(result.headline).toContain('señal de salida')
  })

  it('EXIT takes priority over nearEarnings', () => {
    const result = getValueDecision({ row: makeRow({ days_to_earnings: 1 }), hasExit: true })
    expect(result.kind).toBe('avoid')
    expect(result.headline).toContain('señal de salida')
  })

  it('EXIT takes priority over bad upside', () => {
    const result = getValueDecision({ row: makeRow({ analyst_upside_pct: -5 }), hasExit: true })
    expect(result.kind).toBe('avoid')
    expect(result.headline).toContain('señal de salida')
  })

  it('EXIT badge and panel classes are red', () => {
    const result = getValueDecision({ row: makeRow(), hasExit: true })
    expect(result.badgeClass).toContain('red')
    expect(result.panelClass).toContain('red')
  })
})

// ---------------------------------------------------------------------------
// AVOID — TRAP signal
// ---------------------------------------------------------------------------

describe('getValueDecision — TRAP signal', () => {
  it('returns avoid when hasTrap flag is true', () => {
    const result = getValueDecision({ row: makeRow(), hasTrap: true })
    expect(result.kind).toBe('avoid')
    expect(result.label).toBe('Evitar')
    expect(result.headline).toContain('trampa')
  })

  it('returns avoid when row.cerebro_signal is TRAP', () => {
    const result = getValueDecision({ row: makeRow({ cerebro_signal: 'TRAP' }) })
    expect(result.kind).toBe('avoid')
    expect(result.headline).toContain('trampa')
  })

  it('TRAP takes priority over bad upside', () => {
    const result = getValueDecision({ row: makeRow({ analyst_upside_pct: -10 }), hasTrap: true })
    expect(result.headline).toContain('trampa')
  })

  it('TRAP takes priority over nearEarnings', () => {
    const result = getValueDecision({ row: makeRow({ days_to_earnings: 0 }), hasTrap: true })
    expect(result.headline).toContain('trampa')
  })

  it('TRAP badge and panel classes are red', () => {
    const result = getValueDecision({ row: makeRow(), hasTrap: true })
    expect(result.badgeClass).toContain('red')
    expect(result.panelClass).toContain('red')
  })
})

// ---------------------------------------------------------------------------
// AVOID — bad upside (analyst_upside_pct < 0)
// ---------------------------------------------------------------------------

describe('getValueDecision — bad upside', () => {
  it('returns avoid when analyst_upside_pct is negative', () => {
    const result = getValueDecision({ row: makeRow({ analyst_upside_pct: -1 }) })
    expect(result.kind).toBe('avoid')
    expect(result.headline).toContain('potencial')
  })

  it('returns avoid for upside exactly 0 — boundary: 0 is not negative', () => {
    // regression: 0 is NOT < 0 so hasBadUpside is false — should NOT be avoid
    const result = getValueDecision({ row: makeRow({ analyst_upside_pct: 0 }) })
    // upside=0 → hasBadUpside=false, hasGoodUpside=false (0 < 10) → isReady=false → watch/wait
    expect(result.kind).not.toBe('avoid')
  })

  it('bad upside takes priority over nearEarnings', () => {
    const result = getValueDecision({ row: makeRow({ analyst_upside_pct: -5, days_to_earnings: 3 }) })
    expect(result.kind).toBe('avoid')
    expect(result.headline).toContain('potencial')
  })

  it('avoid: bad upside badge and panel classes are red', () => {
    const result = getValueDecision({ row: makeRow({ analyst_upside_pct: -0.01 }) })
    expect(result.badgeClass).toContain('red')
    expect(result.panelClass).toContain('red')
  })
})

// ---------------------------------------------------------------------------
// WAIT — near earnings
// ---------------------------------------------------------------------------

describe('getValueDecision — near earnings', () => {
  it('returns wait when days_to_earnings is exactly 7', () => {
    const result = getValueDecision({ row: makeRow({ days_to_earnings: 7 }) })
    expect(result.kind).toBe('wait')
    expect(result.label).toBe('Esperar')
    expect(result.headline).toContain('Resultados')
  })

  it('returns wait when days_to_earnings is 0', () => {
    const result = getValueDecision({ row: makeRow({ days_to_earnings: 0 }) })
    expect(result.kind).toBe('wait')
  })

  it('returns wait when days_to_earnings is 1', () => {
    const result = getValueDecision({ row: makeRow({ days_to_earnings: 1 }) })
    expect(result.kind).toBe('wait')
    expect(result.headline).toContain('Resultados')
  })

  it('does NOT trigger nearEarnings when days_to_earnings is 8', () => {
    // regression: 8 > 7 should not be "near earnings"
    const result = getValueDecision({ row: makeRow({ days_to_earnings: 8 }) })
    expect(result.kind).not.toBe('wait')
  })

  it('does NOT trigger nearEarnings when days_to_earnings is null', () => {
    const result = getValueDecision({ row: makeRow({ days_to_earnings: undefined }) })
    // No nearEarnings — should evaluate normally (ready with our good defaults)
    expect(result.kind).toBe('ready')
  })

  it('near earnings badge and panel classes are amber', () => {
    const result = getValueDecision({ row: makeRow({ days_to_earnings: 5 }) })
    expect(result.badgeClass).toContain('amber')
    expect(result.panelClass).toContain('amber')
  })
})

// ---------------------------------------------------------------------------
// READY — isReady path
// ---------------------------------------------------------------------------

describe('getValueDecision — ready (isReady path)', () => {
  it('returns ready for a fully qualifying row', () => {
    const result = getValueDecision({ row: makeRow() })
    expect(result.kind).toBe('ready')
    expect(result.label).toBe('Listo para revisar')
  })

  it('returns ready with grade B', () => {
    const result = getValueDecision({ row: makeRow({ conviction_grade: 'B' }) })
    expect(result.kind).toBe('ready')
  })

  it('returns ready with grade EXCELLENT', () => {
    const result = getValueDecision({ row: makeRow({ conviction_grade: 'EXCELLENT' }) })
    expect(result.kind).toBe('ready')
  })

  it('returns ready with grade STRONG', () => {
    const result = getValueDecision({ row: makeRow({ conviction_grade: 'STRONG' }) })
    expect(result.kind).toBe('ready')
  })

  it('grade matching is case-insensitive', () => {
    const result = getValueDecision({ row: makeRow({ conviction_grade: 'a' }) })
    expect(result.kind).toBe('ready')
  })

  it('score exactly 65 qualifies as ready', () => {
    const result = getValueDecision({ row: makeRow({ value_score: 65 }) })
    expect(result.kind).toBe('ready')
  })

  it('score 64 does NOT qualify as isReady', () => {
    // regression: 64 < 65 boundary — falls through to watch since grade A
    const result = getValueDecision({ row: makeRow({ value_score: 64 }) })
    expect(result.kind).not.toBe('ready')
  })

  it('returns ready when upside is null (no analyst coverage)', () => {
    // upside null → hasGoodUpside=true (null treated as unknown/ok)
    const result = getValueDecision({ row: makeRow({ analyst_upside_pct: undefined }) })
    expect(result.kind).toBe('ready')
  })

  it('returns ready when upside is exactly 10 (boundary)', () => {
    const result = getValueDecision({ row: makeRow({ analyst_upside_pct: 10 }) })
    expect(result.kind).toBe('ready')
  })

  it('upside 9 blocks isReady (< 10 threshold)', () => {
    // regression: upside 9 → hasGoodUpside=false → isReady=false → falls to watch (grade A)
    const result = getValueDecision({ row: makeRow({ analyst_upside_pct: 9 }) })
    expect(result.kind).not.toBe('ready')
  })

  // `risk_reward_ratio` ya no decide nada aquí. Es `analyst_upside_pct / 8`,
  // así que el `rr >= 1.5` que había era un segundo suelo de upside —en 12%,
  // más estricto que el 10% de al lado— escrito en unidades de otra cosa. Y
  // ninguno de los dos tenía techo: un 27% salía "listo para entrar" estando
  // fuera de la banda dorada, en la franja pegada al HARD REJECT.
  it('el R:R ya no decide: lo que manda es la banda de upside', () => {
    expect(getValueDecision({ row: makeRow({ risk_reward_ratio: 1.4 }) }).kind).toBe('ready')
    expect(getValueDecision({ row: makeRow({ risk_reward_ratio: undefined }) }).kind).toBe('ready')
  })

  it('un upside fuera de la banda dorada no está listo', () => {
    // El techo pasó de 25 a 30 el 17-sep-2026: [25,30) acierta el 62% contra
    // el 61% de [10,25) sobre las señales con 90 días cerrados, así que un 27
    // SÍ está listo. Lo que este test protege es que siga habiendo techo.
    expect(getValueDecision({ row: makeRow({ analyst_upside_pct: 27 }) }).kind).toBe('ready')
    expect(getValueDecision({ row: makeRow({ analyst_upside_pct: 31 }) }).kind).not.toBe('ready')
    expect(getValueDecision({ row: makeRow({ analyst_upside_pct: 5 }) }).kind).not.toBe('ready')
    expect(getValueDecision({ row: makeRow({ analyst_upside_pct: 24.9 }) }).kind).toBe('ready')
  })

  it('ready badge class contains emerald', () => {
    const result = getValueDecision({ row: makeRow() })
    expect(result.badgeClass).toContain('emerald')
    expect(result.panelClass).toContain('emerald')
  })

  it('grade C (not in GOOD_GRADES) blocks isReady even with high score', () => {
    const result = getValueDecision({ row: makeRow({ conviction_grade: 'C', value_score: 90 }) })
    // Not ready; with score 90 ≥ 60 → watch
    expect(result.kind).toBe('watch')
  })

  it('missing grade blocks isReady', () => {
    const result = getValueDecision({ row: makeRow({ conviction_grade: undefined, value_score: 90 }) })
    // Empty string after toUpperCase — not in GOOD_GRADES → not isReady → watch (score ≥ 60)
    expect(result.kind).toBe('watch')
  })

  it('null value_score defaults to 0 and fails isReady', () => {
    const result = getValueDecision({
      row: makeRow({ value_score: undefined as unknown as number, conviction_grade: 'A' }),
    })
    // score defaults to 0 → not ≥ 65 → not isReady; grade A → watch
    expect(result.kind).toBe('watch')
  })
})

// ---------------------------------------------------------------------------
// READY — hasEntry secondary path
// ---------------------------------------------------------------------------

describe('getValueDecision — ready via hasEntry', () => {
  it('returns ready when hasEntry=true, score≥60, good upside', () => {
    const result = getValueDecision({
      row: makeRow({ value_score: 60, conviction_grade: 'C', analyst_upside_pct: 15 }),
      hasEntry: true,
    })
    expect(result.kind).toBe('ready')
  })

  it('hasEntry with score exactly 60 qualifies (boundary)', () => {
    const result = getValueDecision({
      row: makeRow({ value_score: 60, conviction_grade: 'D' }),
      hasEntry: true,
    })
    expect(result.kind).toBe('ready')
  })

  it('hasEntry with score 59 does NOT qualify for ready (falls to watch)', () => {
    // regression: 59 < 60 → not ready via hasEntry path; but hasEntry=true → watch
    const result = getValueDecision({
      row: makeRow({ value_score: 59, conviction_grade: 'D' }),
      hasEntry: true,
    })
    expect(result.kind).toBe('watch')
  })

  it('hasEntry + score≥60 + bad upside does NOT qualify for ready', () => {
    // regression: upside 5 → hasGoodUpside=false → entry path blocked
    const result = getValueDecision({
      row: makeRow({ value_score: 65, conviction_grade: 'C', analyst_upside_pct: 5 }),
      hasEntry: true,
    })
    // Not ready (hasGoodUpside=false); grade C, score 65 ≥ 60, hasEntry → watch
    expect(result.kind).toBe('watch')
  })

  it('hasEntry with upside null (good upside) qualifies for ready', () => {
    const result = getValueDecision({
      row: makeRow({ value_score: 62, conviction_grade: 'D', analyst_upside_pct: undefined }),
      hasEntry: true,
    })
    expect(result.kind).toBe('ready')
  })
})

// ---------------------------------------------------------------------------
// WATCH
// ---------------------------------------------------------------------------

describe('getValueDecision — watch', () => {
  it('returns watch when score is exactly 60 with bad grade and no flags', () => {
    const result = getValueDecision({
      row: makeRow({ value_score: 60, conviction_grade: 'C', risk_reward_ratio: 1.4 }),
    })
    // isReady blocked by rr < 1.5; score ≥ 60 → watch
    expect(result.kind).toBe('watch')
  })

  it('returns watch when grade is A but score < 65 (fails isReady)', () => {
    const result = getValueDecision({ row: makeRow({ value_score: 50, conviction_grade: 'A' }) })
    expect(result.kind).toBe('watch')
  })

  it('returns watch when hasSmartMoney is true and score < 60 and bad grade', () => {
    const result = getValueDecision({
      row: makeRow({ value_score: 30, conviction_grade: 'D' }),
      hasSmartMoney: true,
    })
    expect(result.kind).toBe('watch')
  })

  it('returns watch when hasSqueeze is true and score < 60 and bad grade', () => {
    const result = getValueDecision({
      row: makeRow({ value_score: 20, conviction_grade: 'F' }),
      hasSqueeze: true,
    })
    expect(result.kind).toBe('watch')
  })

  it('returns watch when hasEntry is true (score < 60)', () => {
    const result = getValueDecision({
      row: makeRow({ value_score: 45, conviction_grade: 'D' }),
      hasEntry: true,
    })
    expect(result.kind).toBe('watch')
  })

  it('watch badge class contains sky', () => {
    const result = getValueDecision({
      row: makeRow({ value_score: 60, conviction_grade: 'C', risk_reward_ratio: 1.0 }),
    })
    expect(result.badgeClass).toContain('sky')
    expect(result.panelClass).toContain('sky')
  })

  it('watch label is Vigilar', () => {
    const result = getValueDecision({
      row: makeRow({ value_score: 60, conviction_grade: 'C', risk_reward_ratio: 1.0 }),
    })
    expect(result.label).toBe('Vigilar')
  })
})

// ---------------------------------------------------------------------------
// WAIT (default — no signal)
// ---------------------------------------------------------------------------

describe('getValueDecision — wait (default)', () => {
  it('returns wait when score is low, grade is bad, and no flags are set', () => {
    const result = getValueDecision({
      row: makeRow({ value_score: 30, conviction_grade: 'D' }),
    })
    expect(result.kind).toBe('wait')
    expect(result.label).toBe('Esperar')
    expect(result.headline).toContain('señal')
  })

  it('wait badge class does NOT contain red/amber/sky/emerald', () => {
    const result = getValueDecision({
      row: makeRow({ value_score: 10, conviction_grade: 'F' }),
    })
    expect(result.badgeClass).not.toMatch(/red|amber|sky|emerald/)
  })

  it('score 59 and no grade and no flags defaults to wait', () => {
    const result = getValueDecision({
      row: makeRow({ value_score: 59, conviction_grade: undefined }),
    })
    expect(result.kind).toBe('wait')
  })
})

// ---------------------------------------------------------------------------
// Priority ordering — compound scenarios
// ---------------------------------------------------------------------------

describe('getValueDecision — priority ordering', () => {
  it('EXIT > TRAP > bad upside > nearEarnings > isReady', () => {
    // A "perfect" row except it has all warning flags set
    const result = getValueDecision({
      row: makeRow({ analyst_upside_pct: -5, days_to_earnings: 3, cerebro_signal: 'TRAP' }),
      hasExit: true,
    })
    expect(result.kind).toBe('avoid')
    expect(result.headline).toContain('señal de salida')
  })

  it('TRAP wins over bad upside', () => {
    const result = getValueDecision({
      row: makeRow({ analyst_upside_pct: -5, cerebro_signal: 'TRAP' }),
    })
    expect(result.headline).toContain('trampa')
  })

  it('bad upside wins over nearEarnings', () => {
    const result = getValueDecision({
      row: makeRow({ analyst_upside_pct: -10, days_to_earnings: 2 }),
    })
    expect(result.headline).toContain('potencial')
  })

  it('nearEarnings wins over isReady', () => {
    // Even a score=80 A-grade stock should wait if earnings in 5 days
    const result = getValueDecision({
      row: makeRow({ value_score: 80, conviction_grade: 'A', days_to_earnings: 5 }),
    })
    expect(result.kind).toBe('wait')
    expect(result.headline).toContain('Resultados')
  })
})

// ---------------------------------------------------------------------------
// Edge cases — boundary values and null-safety
// ---------------------------------------------------------------------------

describe('getValueDecision — edge cases', () => {
  it('upside between 0 and 10 (exclusive) is NOT bad but IS not good', () => {
    // regression: upside=5 → hasBadUpside=false (not < 0), hasGoodUpside=false (not ≥ 10)
    // → isReady=false; grade A, score 70 ≥ 60 → watch
    const result = getValueDecision({ row: makeRow({ analyst_upside_pct: 5 }) })
    expect(result.kind).toBe('watch')
  })

  it('upside exactly 10 is "good" (boundary inclusive)', () => {
    const result = getValueDecision({ row: makeRow({ analyst_upside_pct: 10 }) })
    expect(result.kind).toBe('ready')
  })

  it('upside -0.001 is considered bad (just below zero)', () => {
    const result = getValueDecision({ row: makeRow({ analyst_upside_pct: -0.001 }) })
    expect(result.kind).toBe('avoid')
  })

  it('days_to_earnings exactly 7 triggers nearEarnings (boundary inclusive)', () => {
    const result = getValueDecision({ row: makeRow({ days_to_earnings: 7 }) })
    expect(result.kind).toBe('wait')
  })

  it('days_to_earnings 8 does NOT trigger nearEarnings', () => {
    const result = getValueDecision({ row: makeRow({ days_to_earnings: 8 }) })
    expect(result.kind).toBe('ready')
  })

  it('el borde de la banda dorada es inclusivo por abajo y exclusivo por arriba', () => {
    expect(getValueDecision({ row: makeRow({ analyst_upside_pct: 10 }) }).kind).toBe('ready')
    expect(getValueDecision({ row: makeRow({ analyst_upside_pct: 29.9 }) }).kind).toBe('ready')
    expect(getValueDecision({ row: makeRow({ analyst_upside_pct: 30 }) }).kind).toBe('watch')
  })

  it('value_score defaults to 0 when undefined/null', () => {
    const result = getValueDecision({
      row: makeRow({ value_score: null as unknown as number }),
    })
    // score 0 → not ≥ 60 for watch either; grade A is in GOOD_GRADES → watch
    expect(result.kind).toBe('watch')
  })

  it('all optional flags default to false (no extra watch/ready boost)', () => {
    const result = getValueDecision({ row: makeRow({ value_score: 30, conviction_grade: 'D' }) })
    // Explicitly no flags passed → should be wait
    expect(result.kind).toBe('wait')
  })

  it('cerebro_signal value other than EXIT/TRAP has no special effect', () => {
    const result = getValueDecision({ row: makeRow({ cerebro_signal: 'BUY' }) })
    // Normal evaluation — good row → ready
    expect(result.kind).toBe('ready')
  })

  it('returns a complete ValueDecision shape for every kind', () => {
    const cases: Array<Parameters<typeof getValueDecision>[0]> = [
      { row: makeRow(), hasExit: true },                           // avoid
      { row: makeRow(), hasTrap: true },                           // avoid
      { row: makeRow({ analyst_upside_pct: -1 }) },                // avoid
      { row: makeRow({ days_to_earnings: 3 }) },                   // wait
      { row: makeRow() },                                          // ready
      { row: makeRow({ value_score: 60, conviction_grade: 'C', risk_reward_ratio: 1.4 }) }, // watch
      { row: makeRow({ value_score: 20, conviction_grade: 'F' }) }, // wait (default)
    ]

    for (const input of cases) {
      const result = getValueDecision(input)
      expect(result).toHaveProperty('kind')
      expect(result).toHaveProperty('label')
      expect(result).toHaveProperty('headline')
      expect(result).toHaveProperty('detail')
      expect(result).toHaveProperty('badgeClass')
      expect(result).toHaveProperty('panelClass')
      expect(['ready', 'watch', 'wait', 'avoid']).toContain(result.kind)
    }
  })
})

// ---------------------------------------------------------------------------
// LISTO no puede contradecir a ESPERA
// ---------------------------------------------------------------------------
// SAP.DE y MSFT salían con «LISTO» y «ESPERA» a la vez: la etiqueta LISTO era
// una regla copiada en cinco sitios que no miraba el veredicto de entrada, y
// ESPERA es ese veredicto.

describe('LISTO frente al veredicto de entrada', () => {
  it('un veredicto ESPERA (WAIT) impide LISTO aunque la empresa sea buena y barata', () => {
    expect(esListo(makeRow(), 'WAIT')).toBe(false)
    expect(getValueDecision({ row: makeRow(), veredicto: 'WAIT' }).kind).toBe('watch')
  })

  it('un veredicto EVITA (AVOID) tampoco es LISTO', () => {
    expect(esListo(makeRow(), 'AVOID')).toBe(false)
  })

  it('con veredicto ENTRA sigue siendo LISTO', () => {
    expect(esListo(makeRow(), 'ENTRY')).toBe(true)
    expect(getValueDecision({ row: makeRow(), veredicto: 'ENTRY' }).kind).toBe('ready')
  })

  it('sin veredicto conocido decide el resto de la regla', () => {
    expect(esListo(makeRow())).toBe(true)
    expect(esListo(makeRow(), null)).toBe(true)
  })

  it('el timing ESPERAR o VIGILAR frena la entrada; ENTRADA no', () => {
    expect(esListo(makeRow({ entry_readiness: 'ESPERAR' }))).toBe(false)
    expect(esListo(makeRow({ entry_readiness: 'VIGILAR' }))).toBe(false)
    expect(esListo(makeRow({ entry_readiness: 'ENTRADA' }))).toBe(true)
  })

  it('una divergencia ALTA entre modelos frena la entrada', () => {
    expect(esListo(makeRow({ upside_divergence: 'ALTA' }))).toBe(false)
    expect(esListo(makeRow({ upside_divergence: 'MEDIA' }))).toBe(true)
  })

  it('la vía de la señal de entrada del cerebro tampoco salta el freno', () => {
    const row = makeRow({ value_score: 62, conviction_grade: 'C' })
    expect(getValueDecision({ row, hasEntry: true }).kind).toBe('ready')
    expect(getValueDecision({ row, hasEntry: true, veredicto: 'WAIT' }).kind).toBe('watch')
  })

  it('los frenos de siempre siguen valiendo con veredicto ENTRA', () => {
    expect(esListo(makeRow({ cerebro_signal: 'TRAP' }), 'ENTRY')).toBe(false)
    expect(esListo(makeRow({ cerebro_signal: 'EXIT' }), 'ENTRY')).toBe(false)
    expect(esListo(makeRow({ days_to_earnings: 5 }), 'ENTRY')).toBe(false)
    expect(esListo(makeRow({ earnings_warning: true }), 'ENTRY')).toBe(false)
    expect(esListo(makeRow({ conviction_grade: 'C' }), 'ENTRY')).toBe(false)
  })

  it('la etiqueta y el veredicto de la fila dicen siempre lo mismo', () => {
    const veredictos = [undefined, null, 'ENTRY', 'WAIT', 'AVOID', 'NEUTRAL'] as const
    const filas = [
      makeRow(),
      makeRow({ entry_readiness: 'VIGILAR' }),
      makeRow({ entry_readiness: 'ENTRADA' }),
      makeRow({ upside_divergence: 'ALTA' }),
      makeRow({ analyst_upside_pct: 40 }),
    ]
    for (const row of filas) {
      for (const v of veredictos) {
        const etiqueta = esListo(row, v)
        const decision = getValueDecision({ row, veredicto: v }).kind === 'ready'
        expect(decision).toBe(etiqueta)
      }
    }
  })

  it('hayFrenoDeEntrada no mira nada más que veredicto, timing y divergencia', () => {
    expect(hayFrenoDeEntrada({}, undefined)).toBe(false)
    expect(hayFrenoDeEntrada({}, 'NEUTRAL')).toBe(false)
    expect(hayFrenoDeEntrada({}, 'WAIT')).toBe(true)
  })
})

describe('getValueDecision — grupos de Value US', () => {
  const prioridad = { value_grupo: 'PRIORIDAD', per_z: -2.8, ventas_anual_pct: 13.9, value_score: 90 } as const

  it('PRIORIDAD dice su dato, no un texto fijo', () => {
    const r = getValueDecision({ row: makeRow(prioridad) })
    expect(r.kind).toBe('ready')
    expect(r.label).toBe('Prioridad')
    expect(r.headline).toContain('-2,8σ')
    expect(r.headline).toContain('+14\u00A0%')
  })

  it('OBSERVAR dice qué le falta', () => {
    const r = getValueDecision({ row: makeRow({ value_grupo: 'OBSERVAR', value_falta: 'ventas anuales +7 %, le falta crecer al 10 %', value_score: 50 }) })
    expect(r.kind).toBe('watch')
    expect(r.headline).toBe('Ventas anuales +7\u00A0%, le falta crecer al 10\u00A0%.')
  })

  it('caer bajo su media descendente no le quita la prioridad', () => {
    expect(esListo(makeRow({ ...prioridad, entry_readiness: 'ESPERAR', analyst_upside_pct: 60 }))).toBe(true)
  })


  it('OBSERVAR nunca está lista, aunque tenga buena nota y grado', () => {
    expect(esListo(makeRow({ value_grupo: 'OBSERVAR', value_score: 59, conviction_grade: 'A' }))).toBe(false)
  })

  it('la salida de Cerebro es un aviso, no cambia la decisión', () => {
    expect(getValueDecision({ row: makeRow({ ...prioridad, cerebro_signal: 'EXIT' }) }).kind).toBe('ready')
    expect(getValueDecision({ row: makeRow(prioridad), hasExit: true }).kind).toBe('ready')
  })

  it('sin grupo sigue la regla de siempre (Europa)', () => {
    expect(getValueDecision({ row: makeRow({ cerebro_signal: 'EXIT' }) }).kind).toBe('avoid')
  })
})

describe('Value US: el aviso no cambia el grupo', () => {
  const prioridad = { value_grupo: 'PRIORIDAD', per_z: -2.8, ventas_anual_pct: 13.9, value_score: 90 } as const
  const observar = { value_grupo: 'OBSERVAR', value_falta: 'sin historia de PER', value_score: 50 } as const

  it('con resultados cerca sigue en su grupo y lo avisa en el texto', () => {
    for (const [fila, etiqueta] of [[prioridad, 'Prioridad'], [observar, 'Observar']] as const) {
      const r = getValueDecision({ row: makeRow({ ...fila, days_to_earnings: 3 }) })
      expect(r.label).toBe(etiqueta)
      expect(r.headline).toContain('Resultados en 3 días')
    }
  })

  it('una posible trampa de Cerebro tampoco lo cambia, y no se dice: medida, no separa', () => {
    const r = getValueDecision({ row: makeRow({ ...prioridad }), hasTrap: true })
    expect(r.label).toBe('Prioridad')
    expect(r.headline).not.toContain('trampa')
  })

  it('con el PER y su historia lo dice en números, sin sigmas', () => {
    const r = getValueDecision({ row: makeRow({ ...prioridad, per_norm: 14.4, per_mediana_10a: 39.87 }) })
    expect(r.headline).toContain('PER 14 frente a 40 de mediana en 10 años y ventas anuales +14\u00A0%.')
    expect(r.headline).not.toContain('σ')
  })

  it('con una historia más corta dice cuántos años, no diez', () => {
    // UBER, 1-dic-2026: 46 meses de PER. «De media en 10 años» habría sido mentira.
    const r = getValueDecision({ row: makeRow({ ...prioridad, per_norm: 14.4, per_mediana_10a: 39.87, per_meses: 46 }) })
    expect(r.headline).toContain('PER 14 frente a 40 de mediana en 4 años')
    expect(aniosDeHistoria(120)).toBe('10 años')
    expect(aniosDeHistoria(null)).toBe('10 años')
    expect(aniosDeHistoria(24)).toBe('2 años')
  })

  it('la que se mantiene dice por qué sigue siendo Prioridad', () => {
    // ADSK, 1-dic-2026: entró y salió cuatro veces con el PER entre -0,91 y -1,06σ.
    const r = getValueDecision({ row: makeRow({ ...prioridad, per_z: -0.91, value_mantiene: true }) })
    expect(r.label).toBe('Prioridad')
    expect(r.detail).toContain('Ya era Prioridad')
    expect(r.detail).toContain('-0,75σ')
  })

  it('la que está en revisión lo dice, y sigue siendo Prioridad', () => {
    const r = getValueDecision({ row: makeRow({ ...prioridad, en_revision: 'el P/E no cuadra' }) })
    expect(r.label).toBe('Prioridad')
    expect(r.headline).toContain('En revisión')
    expect(getValueDecision({ row: makeRow({ ...prioridad }) }).headline).not.toContain('En revisión')
  })

  it('una de Prioridad nunca dice esperar, evitar ni revisar, pase lo que pase', () => {
    // 12-nov: INTU, ADBE y BRO eran Prioridad y su fila decía ESPERA, EXIT y TRAP.
    const contrarias = /esper|evit|revís|trampa|salida|mejor ver/i
    for (const days_to_earnings of [null, 0, 1, 7, 30]) {
      for (const entry_readiness of ['ENTRADA', 'VIGILAR', 'ESPERAR', undefined]) {
        for (const cerebro_signal of [undefined, 'EXIT', 'TRAP']) {
          for (const flags of [{}, { hasTrap: true }, { hasExit: true }, { veredicto: 'AVOID' as const }]) {
            const fila = makeRow({ ...prioridad, days_to_earnings, entry_readiness, cerebro_signal } as never)
            const r = getValueDecision({ row: fila, ...flags })
            expect(r.label).toBe('Prioridad')
            expect(esListo(fila, flags.veredicto)).toBe(true)
            expect(`${r.headline} ${r.detail}`).not.toMatch(contrarias)
          }
        }
      }
    }
  })

  it('una fecha de resultados ya pasada no es «resultados cerca»', () => {
    expect(getValueDecision({ row: makeRow({ ...prioridad, days_to_earnings: -12 }) }).headline).not.toContain('Resultados')
    expect(getValueDecision({ row: makeRow({ value_score: 70, days_to_earnings: -12 }) }).headline).not.toContain('Resultados demasiado cerca')
  })

  it('los avisos de la nota salen en la tarjeta de prioridad', () => {
    const r = getValueDecision({ row: makeRow({ ...prioridad, value_avisos: 'se frena: último trimestre +1 %' }) })
    expect(r.label).toBe('Prioridad')
    expect(r.headline).toContain('Se frena: último trimestre +1\u00A0%.')
  })

  it('fuera de Value US, resultados cerca sigue siendo esperar', () => {
    expect(getValueDecision({ row: makeRow({ value_score: 70, days_to_earnings: 3 }) }).label).toBe('Esperar')
  })
})

describe('PRIORIDAD por recorrido (puede doblar)', () => {
  it('dice el recorrido cuando entra solo por eso', () => {
    const d = getValueDecision({ row: makeRow({ value_grupo: 'PRIORIDAD', per_z: -0.3, ventas_anual_pct: 4, value_dobla: true, recorrido_propio_pct: 115.4 }) } as never)
    expect(d.label).toBe('Prioridad')
    expect(d.headline).toContain('+115\u00A0%')
    expect(d.headline).not.toContain('PER a')
    expect(d.detail).toContain('podía doblar')
  })
  it('si cumple las dos, dice las dos', () => {
    const d = getValueDecision({ row: makeRow({ value_grupo: 'PRIORIDAD', per_z: -3.1, ventas_anual_pct: 13.9, value_dobla: true, recorrido_propio_pct: 141.9 }) } as never)
    expect(d.headline).toContain('PER a -3,1σ')
    expect(d.headline).toContain('+142\u00A0%')
    expect(d.detail).toContain('creciendo')
  })
})
