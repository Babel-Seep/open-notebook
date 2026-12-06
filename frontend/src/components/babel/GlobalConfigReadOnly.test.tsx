import { render, screen } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { GlobalConfigReadOnly } from './GlobalConfigReadOnly'

// useTranslation is mocked globally in setup.ts (t returns the key string)

const mockReadOnly = vi.fn()
vi.mock('@/lib/hooks/use-babel-session', () => ({
  useGlobalConfigReadOnly: () => mockReadOnly(),
}))

function renderGuard() {
  return render(
    <GlobalConfigReadOnly>
      <button type="button">Save</button>
      <input aria-label="Model" />
    </GlobalConfigReadOnly>
  )
}

describe('GlobalConfigReadOnly', () => {
  beforeEach(() => {
    mockReadOnly.mockReset()
  })

  it('leaves the controls editable outside Babel multi-user mode', () => {
    mockReadOnly.mockReturnValue(false)
    renderGuard()
    expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled()
    expect(screen.getByLabelText('Model')).toBeEnabled()
    expect(screen.queryByText('babel.globalConfigReadOnlyTitle')).not.toBeInTheDocument()
  })

  it('disables every control and explains why for Babel users', () => {
    mockReadOnly.mockReturnValue(true)
    renderGuard()
    expect(screen.getByText('babel.globalConfigReadOnlyTitle')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled()
    expect(screen.getByLabelText('Model')).toBeDisabled()
  })
})
