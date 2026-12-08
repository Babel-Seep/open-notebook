'use client'

import { useState } from 'react'
import { FileText, Pencil } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { MarkdownRenderer } from '@/components/ui/markdown-renderer'
import { EmptyState } from '@/components/common/EmptyState'
import { useUpdateStudyPlan } from '@/lib/hooks/use-study'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { StudyPlan } from '@/lib/types/study'

export function ProgramPanel({ plan }: { plan: StudyPlan }) {
  const { t } = useTranslation()
  const updatePlan = useUpdateStudyPlan()
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState('')

  const startEditing = () => {
    setDraft(plan.program_markdown ?? '')
    setEditing(true)
  }

  const save = async () => {
    await updatePlan.mutateAsync({
      id: plan.id,
      data: { program_markdown: draft.trim() ? draft : null },
    })
    setEditing(false)
  }

  if (editing) {
    return (
      <div className="space-y-3">
        <p className="text-sm text-muted-foreground">{t('study.program.editHint')}</p>
        <Textarea
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          rows={24}
          maxLength={500000}
          className="font-mono text-xs"
        />
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={() => setEditing(false)}>
            {t('common.cancel')}
          </Button>
          <Button onClick={() => void save()} disabled={updatePlan.isPending}>
            {t('common.save')}
          </Button>
        </div>
      </div>
    )
  }

  if (!plan.program_markdown) {
    return (
      <EmptyState
        icon={FileText}
        title={t('study.program.emptyTitle')}
        description={t('study.program.emptyDesc')}
        action={<Button onClick={startEditing}>{t('study.program.write')}</Button>}
      />
    )
  }

  return (
    <div className="space-y-3">
      <div className="flex justify-end">
        <Button variant="outline" size="sm" onClick={startEditing}>
          <Pencil className="h-4 w-4 mr-2" />
          {t('common.edit')}
        </Button>
      </div>
      <article className="rounded-lg border bg-card px-6 py-4">
        <MarkdownRenderer>{plan.program_markdown}</MarkdownRenderer>
      </article>
    </div>
  )
}
