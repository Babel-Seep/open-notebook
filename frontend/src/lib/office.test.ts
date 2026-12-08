import { afterEach, describe, expect, it, vi } from 'vitest'
import { isOfficeFile, officeEnabled, officeOpenUrl } from './office'

afterEach(() => vi.unstubAllGlobals())

describe('office', () => {
  it('knows the files the editor opens', () => {
    expect(isOfficeFile('data/users/x/uploads/Sebenta.DOCX')).toBe(true)
    expect(isOfficeFile('a.xlsx')).toBe(true)
    expect(isOfficeFile('a.pdf')).toBe(false)
    expect(isOfficeFile('a.md')).toBe(false)
    expect(isOfficeFile(null)).toBe(false)
  })

  it('is off when the host does not answer', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('down')))
    expect(await officeEnabled()).toBe(false)
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{"enabled":true}', { status: 200 })))
    expect(await officeEnabled()).toBe(true)
  })

  it("opens only the editor's own sign-in page on another https address", async () => {
    const answer = (url: string) =>
      vi.stubGlobal(
        'fetch',
        vi.fn().mockResolvedValue(new Response(JSON.stringify({ url }), { status: 200 }))
      )
    answer('https://office.example.com/__office/editor#tkt')
    expect(await officeOpenUrl('source:a')).toBe('https://office.example.com/__office/editor#tkt')
    for (const bad of [
      'javascript:alert(1)',
      'https://office.example.com/other#tkt',
      'https://office.example.com/__office/editor',
      `${window.location.origin}/__office/editor#tkt`,
      'http://office.example.com/__office/editor#tkt',
    ]) {
      answer(bad)
      await expect(officeOpenUrl('source:a'), bad).rejects.toThrow()
    }
  })
})
