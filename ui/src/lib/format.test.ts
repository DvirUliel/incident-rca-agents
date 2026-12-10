import { describe, expect, it } from 'vitest'
import { elapsed } from './format'

describe('elapsed', () => {
  it('shows minutes and zero-padded seconds', () => {
    expect(elapsed(7_400)).toBe('0:07')
    expect(elapsed(84_000)).toBe('1:24')
    expect(elapsed(-500)).toBe('0:00') // Clocks can disagree by a little.
  })
})
