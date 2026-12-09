// Babel's documents editor (ONLYOFFICE Docs behind the notebook's host — Babel-platform apps/notebook-host/src/office.ts).
// These calls go to the host itself, on this same origin, not to Open Notebook's API: they don't use apiClient. Outside
// Babel (no host) `/__office/status` doesn't answer and the editor stays hidden.

/** The extensions the editor opens (docx/xlsx/pptx to edit; the others read-only). */
export const OFFICE_EXTENSIONS = ['docx', 'xlsx', 'pptx', 'doc', 'xls', 'ppt', 'odt', 'ods', 'odp', 'rtf']

export function isOfficeFile(path: string | null | undefined): boolean {
  const ext = /\.([a-z0-9]{1,8})$/i.exec(path ?? '')?.[1]?.toLowerCase()
  return !!ext && OFFICE_EXTENSIONS.includes(ext)
}

export async function officeEnabled(): Promise<boolean> {
  try {
    const r = await fetch('/__office/status', { credentials: 'same-origin', cache: 'no-store' })
    if (!r.ok) return false
    const body = (await r.json()) as { enabled?: unknown }
    return body.enabled === true
  } catch {
    return false
  }
}

/**
 * Where to open one of the person's own sources: the editor lives on its own address (office.<Babel's host>), never on
 * this one — the notebook's host answers a one-time link `https://office.<host>/__office/editor#<ticket>`.
 */
export async function officeOpenUrl(sourceId: string): Promise<string> {
  const r = await fetch(`/__office/open?source=${encodeURIComponent(sourceId)}`, {
    credentials: 'same-origin',
    cache: 'no-store',
  })
  const body = (await r.json().catch(() => ({}))) as { url?: unknown; detail?: string }
  if (!r.ok || typeof body.url !== 'string') throw new Error(body.detail || `HTTP ${r.status}`)
  let url: URL
  try {
    url = new URL(body.url)
  } catch {
    throw new Error('invalid editor address')
  }
  // only an https page of the editor's own sign-in, on another address than this one
  if (url.protocol !== 'https:' && !(url.protocol === 'http:' && url.hostname === 'localhost'))
    throw new Error('invalid editor address')
  if (url.pathname !== '/__office/editor' || !url.hash || url.origin === window.location.origin) {
    throw new Error('invalid editor address')
  }
  return url.toString()
}
