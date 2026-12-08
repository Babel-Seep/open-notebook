'use client'

import { useMemo, useState } from 'react'
import Link from 'next/link'
import { useParams, useRouter } from 'next/navigation'
import { ArrowLeft, GraduationCap, MoreHorizontal, Plus, Timer, Trash2 } from 'lucide-react'

import { AppShell } from '@/components/layout/AppShell'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Progress } from '@/components/ui/progress'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { MarkdownRenderer } from '@/components/ui/markdown-renderer'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { EmptyState } from '@/components/common/EmptyState'
import { InlineEdit } from '@/components/common/InlineEdit'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { AddCourseDialog } from '@/components/study/AddCourseDialog'
import { CourseCard } from '@/components/study/CourseCard'
import { LogSessionDialog } from '@/components/study/LogSessionDialog'
import { ProgramPanel } from '@/components/study/ProgramPanel'
import { SessionsPanel } from '@/components/study/SessionsPanel'
import { focusCourse, formatHoursRange, formatMinutes, percent } from '@/components/study/study-format'
import { useDeleteStudyPlan, useStudyPlan, useUpdateStudyPlan } from '@/lib/hooks/use-study'
import { useTranslation } from '@/lib/hooks/use-translation'

type Filter = 'all' | 'core' | 'optional'

function Stat({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <Card className="gap-2 p-4">
      <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{label}</span>
      {children}
    </Card>
  )
}

export default function StudyPlanPage() {
  const { t, language } = useTranslation()
  const router = useRouter()
  const params = useParams()
  const planId = params?.id ? decodeURIComponent(params.id as string) : ''
  const { data: plan, isLoading, error } = useStudyPlan(planId)
  const updatePlan = useUpdateStudyPlan()
  const deletePlan = useDeleteStudyPlan()

  const [filter, setFilter] = useState<Filter>('all')
  const [hideCompleted, setHideCompleted] = useState(false)
  const [search, setSearch] = useState('')
  const [addCourseOpen, setAddCourseOpen] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [showDescription, setShowDescription] = useState(false)
  const [logFor, setLogFor] = useState<{ open: boolean; courseId?: string; topicId?: string }>({
    open: false,
  })

  const courses = useMemo(() => {
    const q = search.trim().toLowerCase()
    return (plan?.courses ?? []).filter((c) => {
      if (filter !== 'all' && c.track !== filter) return false
      if (hideCompleted && c.status === 'completed') return false
      if (!q) return true
      return (
        c.title.toLowerCase().includes(q) ||
        (c.code ?? '').toLowerCase().includes(q) ||
        c.topics.some((tp) => tp.title.toLowerCase().includes(q))
      )
    })
  }, [plan?.courses, filter, hideCompleted, search])

  if (isLoading) {
    return (
      <AppShell>
        <div className="flex-1 p-6">
          <LoadingSpinner />
        </div>
      </AppShell>
    )
  }

  if (!plan) {
    return (
      <AppShell>
        <div className="flex-1 p-6">
          <EmptyState
            icon={GraduationCap}
            title={t('study.notFound')}
            description={error ? t('study.errors.load') : ''}
            action={
              <Button asChild variant="outline">
                <Link href="/study">{t('study.backToPlans')}</Link>
              </Button>
            }
          />
        </div>
      </AppShell>
    )
  }

  const core = plan.core
  const focus = focusCourse(plan.courses)
  const weeklyTarget = plan.weekly_hours ?? null
  const weekMinutes = plan.minutes_last_7_days

  const saveWeekly = (value: string) => {
    const n = Number(value.replace(',', '.'))
    const next = value.trim() === '' ? null : Number.isFinite(n) && n >= 0 && n <= 168 ? n : undefined
    if (next !== undefined && next !== weeklyTarget) {
      updatePlan.mutate({ id: plan.id, data: { weekly_hours: next } })
    }
  }

  const goToCourse = (id: string) => {
    setFilter('all')
    setHideCompleted(false)
    setSearch('')
    requestAnimationFrame(() =>
      document.getElementById(`course-${id}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    )
  }

  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-6xl space-y-6 p-6">
          <div className="space-y-2">
            <Link
              href="/study"
              className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
            >
              <ArrowLeft className="h-4 w-4" />
              {t('study.backToPlans')}
            </Link>
            <div className="flex items-start justify-between gap-4">
              <InlineEdit
                value={plan.title}
                onSave={(title) => {
                  if (title.trim() && title !== plan.title) {
                    updatePlan.mutate({ id: plan.id, data: { title: title.trim() } })
                  }
                }}
                className="font-display text-2xl font-bold tracking-tight"
              />
              <div className="flex shrink-0 gap-2">
                <Button onClick={() => setLogFor({ open: true })}>
                  <Timer className="h-4 w-4 mr-2" />
                  {t('study.sessions.log')}
                </Button>
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button variant="outline" size="icon" aria-label={t('study.planActions')}>
                      <MoreHorizontal className="h-4 w-4" />
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end">
                    <DropdownMenuItem
                      onClick={() => updatePlan.mutate({ id: plan.id, data: { archived: !plan.archived } })}
                    >
                      {plan.archived ? t('study.unarchive') : t('study.archive')}
                    </DropdownMenuItem>
                    <DropdownMenuSeparator />
                    <DropdownMenuItem className="text-destructive" onClick={() => setConfirmDelete(true)}>
                      <Trash2 className="h-4 w-4 mr-2" />
                      {t('study.deletePlan')}
                    </DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              </div>
            </div>
            {plan.description && (
              <div className="text-sm text-muted-foreground">
                <div className={showDescription ? '' : 'line-clamp-3'}>
                  <MarkdownRenderer>{plan.description}</MarkdownRenderer>
                </div>
                <button
                  type="button"
                  className="mt-1 text-xs underline-offset-2 hover:underline"
                  onClick={() => setShowDescription((v) => !v)}
                >
                  {showDescription ? t('study.showLess') : t('study.showMore')}
                </button>
              </div>
            )}
          </div>

          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Stat label={t('study.stats.core')}>
              <span className="text-2xl font-semibold tabular-nums">
                {percent(core.topics_done, core.topics_total)}%
              </span>
              <Progress value={percent(core.topics_done, core.topics_total)} className="h-2" />
              <span className="text-xs text-muted-foreground tabular-nums">
                {t('study.progressLine', {
                  courses: core.courses_completed,
                  coursesTotal: core.courses_total,
                  topics: core.topics_done,
                  topicsTotal: core.topics_total,
                })}
              </span>
            </Stat>
            <Stat label={t('study.stats.remaining')}>
              <span className="text-2xl font-semibold tabular-nums">
                {formatHoursRange(core.hours_remaining_min, core.hours_remaining_max, language) || '—'}
              </span>
              <span className="text-xs text-muted-foreground">
                {plan.optional.courses_total > 0
                  ? t('study.stats.remainingOptional', {
                      hours:
                        formatHoursRange(
                          plan.optional.hours_remaining_min,
                          plan.optional.hours_remaining_max,
                          language
                        ) || '—',
                    })
                  : t('study.stats.remainingHint')}
              </span>
            </Stat>
            <Stat label={t('study.stats.thisWeek')}>
              <span className="text-2xl font-semibold tabular-nums">
                {formatMinutes(weekMinutes, language)}
              </span>
              {weeklyTarget ? (
                <Progress value={Math.min(100, percent(weekMinutes, weeklyTarget * 60))} className="h-2" />
              ) : null}
              <label className="flex items-center gap-2 text-xs text-muted-foreground">
                {t('study.stats.weeklyTarget')}
                <Input
                  key={weeklyTarget ?? 'none'}
                  defaultValue={weeklyTarget ?? ''}
                  inputMode="decimal"
                  className="h-7 w-16 text-xs"
                  onBlur={(e) => saveWeekly(e.target.value)}
                />
                h
              </label>
              <span className="text-xs text-muted-foreground">
                {t('study.loggedTotal', { time: formatMinutes(plan.minutes_logged, language) })}
              </span>
            </Stat>
            <Stat label={t('study.focus')}>
              {focus ? (
                <button type="button" className="text-left" onClick={() => goToCourse(focus.id)}>
                  <span className="block font-mono text-xs text-muted-foreground">{focus.code}</span>
                  <span className="font-semibold leading-tight hover:underline">{focus.title}</span>
                  <span className="mt-1 block text-xs text-muted-foreground tabular-nums">
                    {focus.topics_done}/{focus.topics_total}
                  </span>
                </button>
              ) : (
                <span className="text-sm text-muted-foreground">{t('study.noFocus')}</span>
              )}
            </Stat>
          </div>

          <Tabs defaultValue="courses">
            <TabsList>
              <TabsTrigger value="courses">{t('study.tabs.courses')}</TabsTrigger>
              <TabsTrigger value="sessions">{t('study.tabs.sessions')}</TabsTrigger>
              <TabsTrigger value="program">{t('study.tabs.program')}</TabsTrigger>
            </TabsList>

            <TabsContent value="courses" className="mt-4 space-y-4">
              <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
                <div className="flex flex-wrap items-center gap-2">
                  <div className="flex items-center rounded-md border p-0.5">
                    {(
                      [
                        ['all', t('study.filter.all')],
                        ['core', t('study.track.core')],
                        ['optional', t('study.track.optional')],
                      ] as const
                    ).map(([value, label]) => (
                      <Button
                        key={value}
                        size="sm"
                        variant={filter === value ? 'secondary' : 'ghost'}
                        aria-pressed={filter === value}
                        onClick={() => setFilter(value)}
                      >
                        {label}
                      </Button>
                    ))}
                  </div>
                  <Button
                    size="sm"
                    variant={hideCompleted ? 'secondary' : 'outline'}
                    aria-pressed={hideCompleted}
                    onClick={() => setHideCompleted((v) => !v)}
                  >
                    {t('study.filter.hideCompleted')}
                  </Button>
                </div>
                <div className="flex gap-2">
                  <Input
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    placeholder={t('study.filter.search')}
                    aria-label={t('study.filter.search')}
                    className="w-full md:w-64"
                  />
                  <Button variant="outline" onClick={() => setAddCourseOpen(true)}>
                    <Plus className="h-4 w-4 mr-2" />
                    {t('study.courses.add')}
                  </Button>
                </div>
              </div>

              {courses.length === 0 ? (
                <p className="py-8 text-center text-sm text-muted-foreground">{t('study.courses.none')}</p>
              ) : (
                <div className="space-y-3">
                  {courses.map((course) => (
                    <CourseCard
                      key={course.id}
                      course={course}
                      defaultOpen={course.id === focus?.id}
                      onLogSession={(courseId, topicId) => setLogFor({ open: true, courseId, topicId })}
                    />
                  ))}
                </div>
              )}
            </TabsContent>

            <TabsContent value="sessions" className="mt-4">
              <SessionsPanel planId={plan.id} onLogSession={() => setLogFor({ open: true })} />
            </TabsContent>

            <TabsContent value="program" className="mt-4">
              <ProgramPanel plan={plan} />
            </TabsContent>
          </Tabs>
        </div>
      </div>

      <LogSessionDialog
        plan={plan}
        open={logFor.open}
        onOpenChange={(open) => setLogFor((v) => ({ ...v, open }))}
        courseId={logFor.courseId}
        topicId={logFor.topicId}
      />
      <AddCourseDialog planId={plan.id} open={addCourseOpen} onOpenChange={setAddCourseOpen} />
      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title={t('study.deletePlan')}
        description={t('study.deletePlanDesc', { name: plan.title })}
        confirmText={t('common.delete')}
        confirmVariant="destructive"
        isLoading={deletePlan.isPending}
        onConfirm={() =>
          deletePlan.mutate(plan.id, {
            onSuccess: () => {
              setConfirmDelete(false)
              router.push('/study')
            },
          })
        }
      />
    </AppShell>
  )
}
