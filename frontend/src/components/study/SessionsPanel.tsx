'use client'

import { useMemo } from 'react'
import { Timer, Trash2 } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/common/EmptyState'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { useDeleteSession, useStudySessions } from '@/lib/hooks/use-study'
import { useTranslation } from '@/lib/hooks/use-translation'
import { formatDate } from '@/lib/utils/date-locale'
import { formatMinutes } from './study-format'

interface SessionsPanelProps {
  planId: string
  onLogSession: () => void
}

export function SessionsPanel({ planId, onLogSession }: SessionsPanelProps) {
  const { t, language } = useTranslation()
  const { data: sessions, isLoading } = useStudySessions(planId)
  const deleteSession = useDeleteSession(planId)

  const byDay = useMemo(() => {
    const groups: { day: string; minutes: number; items: NonNullable<typeof sessions> }[] = []
    for (const s of sessions ?? []) {
      const last = groups[groups.length - 1]
      if (last && last.day === s.studied_on) {
        last.items.push(s)
        last.minutes += s.minutes
      } else {
        groups.push({ day: s.studied_on, minutes: s.minutes, items: [s] })
      }
    }
    return groups
  }, [sessions])

  if (isLoading) return <LoadingSpinner />

  if (!sessions || sessions.length === 0) {
    return (
      <EmptyState
        icon={Timer}
        title={t('study.sessions.emptyTitle')}
        description={t('study.sessions.emptyDesc')}
        action={<Button onClick={onLogSession}>{t('study.sessions.log')}</Button>}
      />
    )
  }

  return (
    <div className="space-y-4">
      <div className="flex justify-end">
        <Button onClick={onLogSession}>
          <Timer className="h-4 w-4 mr-2" />
          {t('study.sessions.log')}
        </Button>
      </div>
      {byDay.map((group) => (
        <section key={group.day} className="space-y-1">
          <h4 className="flex items-baseline justify-between text-sm font-semibold">
            {/* noon: a bare date would be read as UTC midnight and show the day before west of UTC */}
            <span>{formatDate(`${group.day}T12:00:00`, language)}</span>
            <span className="text-muted-foreground tabular-nums">
              {formatMinutes(group.minutes, language)}
            </span>
          </h4>
          <ul className="divide-y rounded-md border">
            {group.items.map((s) => (
              <li key={s.id} className="flex items-start gap-3 px-3 py-2 text-sm">
                <span className="w-16 shrink-0 tabular-nums text-muted-foreground">
                  {formatMinutes(s.minutes, language)}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="truncate">
                    {s.course_title
                      ? [s.course_code, s.course_title].filter(Boolean).join(' — ')
                      : t('study.sessions.noCourse')}
                    {s.topic_title && <span className="text-muted-foreground"> · {s.topic_title}</span>}
                  </div>
                  {s.note && <p className="text-muted-foreground whitespace-pre-wrap">{s.note}</p>}
                </div>
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-7 w-7 p-0"
                  aria-label={t('common.delete')}
                  disabled={deleteSession.isPending}
                  onClick={() => deleteSession.mutate(s.id)}
                >
                  <Trash2 className="h-4 w-4" />
                </Button>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  )
}
