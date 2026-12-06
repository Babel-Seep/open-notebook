'use client'

import type { ReactNode } from 'react'
import { Lock } from 'lucide-react'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { useGlobalConfigReadOnly } from '@/lib/hooks/use-babel-session'
import { useTranslation } from '@/lib/hooks/use-translation'
import { cn } from '@/lib/utils'

/**
 * Babel multi-user mode: shows global configuration read-only to Babel
 * users. A disabled fieldset disables every control inside it; the API
 * refuses these writes anyway. Renders its children unchanged otherwise.
 */
export function GlobalConfigReadOnly({
  children,
  className,
}: {
  children: ReactNode
  /** Layout classes for the wrapped controls (e.g. the parent's spacing). */
  className?: string
}) {
  const { t } = useTranslation()
  const readOnly = useGlobalConfigReadOnly()

  if (!readOnly) {
    return <>{children}</>
  }

  return (
    <div className="space-y-4">
      <Alert>
        <Lock className="h-4 w-4" />
        <AlertTitle>{t('babel.globalConfigReadOnlyTitle')}</AlertTitle>
        <AlertDescription>{t('babel.globalConfigReadOnlyDescription')}</AlertDescription>
      </Alert>
      <fieldset
        disabled
        aria-disabled="true"
        className={cn('m-0 min-w-0 border-0 p-0', className)}
      >
        {children}
      </fieldset>
    </div>
  )
}
