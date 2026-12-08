import { describe, expect, it } from 'vitest'
import type { StudyCourse } from '@/lib/types/study'
import { focusCourse, formatHoursRange, formatMinutes, localDay, percent, plainPreview } from './study-format'

describe('study-format', () => {
  it('formats study time', () => {
    expect(formatMinutes(0, 'en-US')).toBe('0 h')
    expect(formatMinutes(45, 'en-US')).toBe('45 min')
    expect(formatMinutes(90, 'en-US')).toBe('1.5 h')
    expect(formatMinutes(90, 'pt-BR')).toBe('1,5 h')
  })

  it('formats hour estimates', () => {
    expect(formatHoursRange(20, 30, 'en-US')).toBe('20–30 h')
    expect(formatHoursRange(12, 12, 'en-US')).toBe('12 h')
    expect(formatHoursRange(null, null, 'en-US')).toBe('')
  })

  it('computes percentages without dividing by zero', () => {
    expect(percent(13, 135)).toBe(10)
    expect(percent(0, 0)).toBe(0)
  })

  it('uses the local calendar day', () => {
    expect(localDay(new Date(2026, 11, 8, 23, 30))).toBe('2026-12-08')
  })

  it('picks the next course, else the first in progress', () => {
    const c = (id: string, status: StudyCourse['status']) => ({ id, status }) as StudyCourse
    expect(focusCourse([c('a', 'in_progress'), c('b', 'next')])?.id).toBe('b')
    expect(focusCourse([c('a', 'planned'), c('b', 'in_progress')])?.id).toBe('b')
    expect(focusCourse([c('a', 'planned')])).toBeUndefined()
    const touched = (id: string, at: string) => ({ id, status: 'in_progress', active_at: at }) as StudyCourse
    expect(
      focusCourse([
        c('a', 'in_progress'),
        touched('b', '2026-12-08T10:00:00+00:00'),
        touched('c', '2026-12-08T11:00:00+00:00'),
      ])?.id
    ).toBe('c')
  })

  it('previews Markdown as plain text', () => {
    expect(plainPreview('## Title\n\n**Bold** text')).toBe('Title · Bold text')
    expect(plainPreview('x'.repeat(300), 10)).toHaveLength(10)
  })
})
