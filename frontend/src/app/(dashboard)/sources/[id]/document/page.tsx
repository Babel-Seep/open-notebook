'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { useParams } from 'next/navigation'
import { ArrowLeft } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { useSource } from '@/lib/hooks/use-sources'
import { useTranslation } from '@/lib/hooks/use-translation'
import { officeOpenUrl } from '@/lib/office'

// The editor's own address may not navigate this page, nor run anything outside its frame (no top navigation).
const SANDBOX =
  'allow-scripts allow-same-origin allow-forms allow-popups allow-popups-to-escape-sandbox allow-downloads allow-modals'

export default function SourceDocumentPage() {
  const { t } = useTranslation()
  const params = useParams()
  const sourceId = params?.id ? decodeURIComponent(params.id as string) : ''
  const { data: source } = useSource(sourceId)
  const [url, setUrl] = useState<string | null>(null)
  const [failed, setFailed] = useState<string | null>(null)

  useEffect(() => {
    if (!sourceId) return
    let cancelled = false
    officeOpenUrl(sourceId)
      .then((u) => {
        if (!cancelled) setUrl(u)
      })
      .catch((e: unknown) => {
        if (!cancelled) setFailed(e instanceof Error ? e.message : '')
      })
    return () => {
      cancelled = true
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
        {!url && failed === null && (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 text-sm text-muted-foreground">
            <LoadingSpinner />
            {t('sources.editorLoading')}
          </div>
        )}
        {failed !== null && (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 p-6 text-center text-sm">
            <p className="font-medium">{t('sources.editorFailed')}</p>
            {failed && <p className="text-muted-foreground">{failed}</p>}
          </div>
        )}
        {url && (
          <iframe
            src={url}
            title={source?.title ?? t('sources.openInEditor')}
            className="h-full w-full border-0"
            sandbox={SANDBOX}
            allow="clipboard-read; clipboard-write; fullscreen"
            referrerPolicy="no-referrer"
          />
        )}
      </div>
    </div>
  )
}
