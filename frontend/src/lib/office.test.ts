import { afterEach, describe, expect, it, vi } from 'vitest'
import { isOfficeFile, officeEnabled, officeSettings } from './office'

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

  it('accepts an editor script only from /office/', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(new Response(JSON.stringify({ config: {}, api: 'https://evil.example/api.js' }), { status: 200 }))
    )
    await expect(officeSettings('source:a')).rejects.toThrow()
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(new Response(JSON.stringify({ config: { a: 1 }, api: '/office/web-apps/api.js' }), { status: 200 }))
    )
    expect(await officeSettings('source:a')).toEqual({ config: { a: 1 }, api: '/office/web-apps/api.js' })
  })
})
