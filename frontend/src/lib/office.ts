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

export interface OfficeEditorSettings {
  config: Record<string, unknown>
  api: string
}

export async function officeSettings(sourceId: string): Promise<OfficeEditorSettings> {
  const r = await fetch(`/__office/config?source=${encodeURIComponent(sourceId)}`, {
    credentials: 'same-origin',
    cache: 'no-store',
  })
  const body = (await r.json().catch(() => ({}))) as Partial<OfficeEditorSettings> & { detail?: string }
  if (!r.ok || !body.config || typeof body.api !== 'string' || !body.api.startsWith('/office/')) {
    throw new Error(body.detail || `HTTP ${r.status}`)
  }
  return { config: body.config, api: body.api }
}

interface DocsApi {
  DocEditor: new (placeholder: string, config: Record<string, unknown>) => { destroyEditor?: () => void }
}

/** The editor's API script, loaded once (same origin, under /office/). */
export function loadOfficeApi(src: string): Promise<DocsApi> {
  const w = window as unknown as { DocsAPI?: DocsApi }
  if (w.DocsAPI) return Promise.resolve(w.DocsAPI)
  return new Promise((resolve, reject) => {
    const script = document.createElement('script')
    script.src = src
    script.async = true
    script.onload = () => (w.DocsAPI ? resolve(w.DocsAPI) : reject(new Error('editor API missing')))
    script.onerror = () => reject(new Error('editor API failed to load'))
    document.head.appendChild(script)
  })
}
