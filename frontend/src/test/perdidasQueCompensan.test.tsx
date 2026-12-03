import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { PerdidasQueCompensan } from '@/pages/PersonalPortfolio'

// Impuestos (3-dic-2026): en noviembre y diciembre, las pérdidas sin realizar que compensarían
// lo ganado al vender este año, con el ahorro al 21 % y la regla de los dos meses.
const pos = (ticker: string, avg: number, cur: number, shares: number) =>
  ({ ticker, avg_price: avg, current_price: cur, shares, currency: 'USD' }) as never

describe('PerdidasQueCompensan', () => {
  it('en diciembre enseña cada pérdida y el ahorro al 21 %', () => {
    render(<PerdidasQueCompensan positions={[pos('INTU', 341.5, 276.5, 10), pos('ADBE', 200, 222, 5)]} hoy={new Date('2026-12-03')} />)
    expect(screen.getByText('INTU')).toBeInTheDocument()
    expect(screen.queryByText('ADBE')).not.toBeInTheDocument()          // en ganancias: no compensa nada
    expect(screen.getByText(/\$650 en pérdidas, hasta \$137 menos/)).toBeInTheDocument()
    expect(screen.getByText(/dos meses/)).toBeInTheDocument()
  })

  it('el resto del año no sale', () => {
    const { container } = render(<PerdidasQueCompensan positions={[pos('INTU', 341.5, 276.5, 10)]} hoy={new Date('2026-06-15')} />)
    expect(container).toBeEmptyDOMElement()
  })
})
