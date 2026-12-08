'use client'

import { useState } from 'react'
import { Clock, MoreHorizontal, NotebookPen, Trash2 } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Textarea } from '@/components/ui/textarea'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { useDeleteTopic, useUpdateTopic } from '@/lib/hooks/use-study'
import { useTranslation } from '@/lib/hooks/use-translation'
import { cn } from '@/lib/utils'
import { TOPIC_STATUSES, type StudyTopic } from '@/lib/types/study'
import { formatMinutes, TOPIC_STATUS_CLASS, TOPIC_STATUS_LABEL } from './study-format'

interface TopicRowProps {
  topic: StudyTopic
  index: number
  onLogSession: (topicId: string) => void
}

export function TopicRow({ topic, index, onLogSession }: TopicRowProps) {
  const { t, language } = useTranslation()
  const updateTopic = useUpdateTopic()
  const deleteTopic = useDeleteTopic()
  const [showNotes, setShowNotes] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const done = topic.status === 'done'

  const saveNotes = (value: string) => {
    const next = value.trim() ? value : null
    if ((topic.notes ?? null) !== next) {
      updateTopic.mutate({ id: topic.id, data: { notes: next } })
    }
  }

  return (
    <li className="group rounded-md px-2 py-2 hover:bg-accent/40">
      <div className="flex items-start gap-3">
        <Checkbox
          className="mt-0.5"
          checked={done}
          disabled={updateTopic.isPending}
          aria-label={t('study.topics.markDone')}
          onCheckedChange={(checked) =>
            updateTopic.mutate({ id: topic.id, data: { status: checked ? 'done' : 'todo' } })
          }
        />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              className={cn('text-left text-sm font-medium', done && 'text-muted-foreground')}
              onClick={() => setExpanded((v) => !v)}
            >
              <span className="text-muted-foreground mr-1.5 tabular-nums">{index + 1}.</span>
              {topic.title}
            </button>
            {topic.status !== 'todo' && topic.status !== 'done' && (
              <Badge variant="outline" className={TOPIC_STATUS_CLASS[topic.status]}>
                {t(TOPIC_STATUS_LABEL[topic.status])}
              </Badge>
            )}
            {topic.minutes_logged > 0 && (
              <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
                <Clock className="h-3 w-3" />
                {formatMinutes(topic.minutes_logged, language)}
              </span>
            )}
            {topic.notes && !showNotes && (
              <NotebookPen
                className="h-3.5 w-3.5 text-muted-foreground"
                aria-label={t('study.topics.hasNotes')}
              />
            )}
          </div>
          {topic.description && (
            <p
              className={cn('mt-0.5 text-sm text-muted-foreground', !expanded && 'line-clamp-2')}
              onClick={() => setExpanded((v) => !v)}
            >
              {topic.description}
            </p>
          )}
          {showNotes && (
            <Textarea
              className="mt-2 text-sm"
              rows={4}
              defaultValue={topic.notes ?? ''}
              placeholder={t('study.topics.notesPlaceholder')}
              maxLength={50000}
              autoFocus
              onBlur={(e) => saveNotes(e.target.value)}
            />
          )}
        </div>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              variant="ghost"
              size="sm"
              className="h-7 w-7 p-0 opacity-60 group-hover:opacity-100"
              aria-label={t('study.topics.actions')}
            >
              <MoreHorizontal className="h-4 w-4" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            {TOPIC_STATUSES.filter((s) => s !== topic.status).map((s) => (
              <DropdownMenuItem
                key={s}
                onClick={() => updateTopic.mutate({ id: topic.id, data: { status: s } })}
              >
                {t(TOPIC_STATUS_LABEL[s])}
              </DropdownMenuItem>
            ))}
            <DropdownMenuSeparator />
            <DropdownMenuItem onClick={() => setShowNotes((v) => !v)}>
              {t('study.topics.notes')}
            </DropdownMenuItem>
            <DropdownMenuItem onClick={() => onLogSession(topic.id)}>
              {t('study.sessions.log')}
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem className="text-destructive" onClick={() => setConfirmDelete(true)}>
              <Trash2 className="h-4 w-4 mr-2" />
              {t('common.delete')}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title={t('study.topics.deleteTitle')}
        description={t('study.topics.deleteDesc', { name: topic.title })}
        confirmText={t('common.delete')}
        confirmVariant="destructive"
        isLoading={deleteTopic.isPending}
        onConfirm={() => deleteTopic.mutate(topic.id, { onSuccess: () => setConfirmDelete(false) })}
      />
    </li>
  )
}
