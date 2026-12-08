'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { useParams } from 'next/navigation'
import { ArrowLeft } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { useSource } from '@/lib/hooks/use-sources'
import { useTranslation } from '@/lib/hooks/use-translation'
import { loadOfficeApi, officeSettings } from '@/lib/office'

const EDITOR_ID = 'office-editor'

export default function SourceDocumentPage() {
  const { t } = useTranslation()
  const params = useParams()
  const sourceId = params?.id ? decodeURIComponent(params.id as string) : ''
  const { data: source } = useSource(sourceId)
  const [state, setState] = useState<'loading' | 'ready' | 'failed'>('loading')
  const [detail, setDetail] = useState('')

  useEffect(() => {
    if (!sourceId) return
    let cancelled = false
    let editor: { destroyEditor?: () => void } | null = null
    ;(async () => {
      try {
        const { config, api } = await officeSettings(sourceId)
        const docs = await loadOfficeApi(api)
        if (cancelled) return
        editor = new docs.DocEditor(EDITOR_ID, config)
        setState('ready')
      } catch (e) {
        if (cancelled) return
        setDetail(e instanceof Error ? e.message : '')
        setState('failed')
      }
    })()
    return () => {
      cancelled = true
      editor?.destroyEditor?.()
    }
  }, [sourceId])

  return (
    <div className="flex h-screen flex-col">
      <div className="flex items-center gap-3 border-b px-4 py-2">
        <Button asChild variant="ghost" size="sm">
          <Link href={`/sources/${encodeURIComponent(sourceId)}`}>
            <ArrowLeft className="mr-2 h-4 w-4" />
            {t('common.back')}
          </Link>
        </Button>
        <h1 className="truncate text-sm font-medium">{source?.title ?? ''}</h1>
      </div>
      <div className="relative flex-1">
        {state === 'loading' && (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 text-sm text-muted-foreground">
            <LoadingSpinner />
            {t('sources.editorLoading')}
          </div>
        )}
        {state === 'failed' && (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 p-6 text-center text-sm">
            <p className="font-medium">{t('sources.editorFailed')}</p>
            {detail && <p className="text-muted-foreground">{detail}</p>}
          </div>
        )}
        {/* the editor replaces this element with its own frame */}
        <div className="h-full w-full">
          <div id={EDITOR_ID} />
        </div>
      </div>
    </div>
  )
}
