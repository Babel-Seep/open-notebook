'use client'

import { useState } from 'react'
import Link from 'next/link'
import {
  BookOpen,
  ChevronDown,
  ChevronRight,
  Clock,
  Link2Off,
  MoreHorizontal,
  Plus,
  Timer,
  Trash2,
} from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Progress } from '@/components/ui/progress'
import { Textarea } from '@/components/ui/textarea'
import { MarkdownRenderer } from '@/components/ui/markdown-renderer'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import {
  useCreateCourseNotebook,
  useCreateTopic,
  useDeleteCourse,
  useUpdateCourse,
} from '@/lib/hooks/use-study'
import { useNotebooks } from '@/lib/hooks/use-notebooks'
import { useTranslation } from '@/lib/hooks/use-translation'
import { cn } from '@/lib/utils'
import { COURSE_STATUSES, type StudyCourse } from '@/lib/types/study'
import { TopicRow } from './TopicRow'
import {
  COURSE_STATUS_CLASS,
  COURSE_STATUS_LABEL,
  formatHoursRange,
  formatMinutes,
  percent,
} from './study-format'

const PICK = '__pick__'

interface CourseCardProps {
  course: StudyCourse
  defaultOpen?: boolean
  onLogSession: (courseId: string, topicId?: string) => void
}

function Difficulty({ value }: { value: number }) {
  return (
    <span className="inline-flex gap-0.5" aria-hidden="true">
      {[1, 2, 3, 4, 5].map((n) => (
        <span
          key={n}
          className={cn('size-1.5 rounded-full', n <= value ? 'bg-foreground/70' : 'bg-foreground/15')}
        />
      ))}
    </span>
  )
}

export function CourseCard({ course, defaultOpen = false, onLogSession }: CourseCardProps) {
  const { t, language } = useTranslation()
  const [open, setOpen] = useState(defaultOpen)
  const [newTopic, setNewTopic] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const updateCourse = useUpdateCourse()
  const deleteCourse = useDeleteCourse()
  const createTopic = useCreateTopic()
  const createNotebook = useCreateCourseNotebook()
  const { data: notebooks } = useNotebooks(false)

  const pct = percent(course.topics_done, course.topics_total)
  const estimate = formatHoursRange(course.hours_min, course.hours_max, language)
  const allDone = course.topics_total > 0 && course.topics_done === course.topics_total
  const hasNotebook = !!course.notebook_id && !course.notebook_missing

  const saveNotes = (value: string) => {
    const next = value.trim() ? value : null
    if ((course.notes ?? null) !== next) {
      updateCourse.mutate({ id: course.id, data: { notes: next } })
    }
  }

  const addTopic = async (e: React.FormEvent) => {
    e.preventDefault()
    const title = newTopic.trim()
    if (!title) return
    await createTopic.mutateAsync({ courseId: course.id, data: { title } })
    setNewTopic('')
  }

  return (
    <Card id={`course-${course.id}`} className="p-0 gap-0 overflow-hidden">
      <Collapsible open={open} onOpenChange={setOpen}>
        <div className="flex items-center gap-3 px-4 py-3">
          <CollapsibleTrigger asChild>
            <button
              type="button"
              className="flex min-w-0 flex-1 items-center gap-3 text-left"
              aria-label={open ? t('study.courses.collapse') : t('study.courses.expand')}
            >
              {open ? (
                <ChevronDown className="h-4 w-4 shrink-0 text-muted-foreground" />
              ) : (
                <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground" />
              )}
              {course.code && (
                <span className="font-mono text-xs font-semibold text-muted-foreground w-12 shrink-0">
                  {course.code}
                </span>
              )}
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium">{course.title}</span>
                <span className="mt-1 flex items-center gap-2">
                  <Progress value={pct} className="h-1.5 max-w-48" />
                  <span className="text-xs text-muted-foreground tabular-nums">
                    {course.topics_done}/{course.topics_total}
                  </span>
                </span>
              </span>
            </button>
          </CollapsibleTrigger>

          <div className="hidden md:flex flex-col items-end gap-0.5 text-xs text-muted-foreground shrink-0">
            {course.difficulty ? <Difficulty value={course.difficulty} /> : null}
            <span className="tabular-nums">
              {course.minutes_logged > 0
                ? t('study.courses.loggedOf', {
                    logged: formatMinutes(course.minutes_logged, language),
                    estimate: estimate || '—',
                  })
                : estimate}
            </span>
          </div>

          {course.track === 'optional' && (
            <Badge variant="secondary" className="hidden sm:inline-flex">
              {t('study.track.optional')}
            </Badge>
          )}

          <Select
            value={course.status}
            onValueChange={(status) =>
              updateCourse.mutate({ id: course.id, data: { status: status as StudyCourse['status'] } })
            }
          >
            <SelectTrigger
              className={cn('h-7 w-auto gap-1 border px-2 text-xs', COURSE_STATUS_CLASS[course.status])}
              aria-label={t('study.courses.status')}
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {COURSE_STATUSES.map((s) => (
                <SelectItem key={s} value={s}>
                  {t(COURSE_STATUS_LABEL[s])}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>

          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant="ghost"
                size="sm"
                className="h-7 w-7 p-0"
                aria-label={t('study.courses.actions')}
              >
                <MoreHorizontal className="h-4 w-4" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem onClick={() => onLogSession(course.id)}>
                <Timer className="h-4 w-4 mr-2" />
                {t('study.sessions.log')}
              </DropdownMenuItem>
              <DropdownMenuItem
                onClick={() =>
                  updateCourse.mutate({
                    id: course.id,
                    data: { track: course.track === 'core' ? 'optional' : 'core' },
                  })
                }
              >
                {course.track === 'core' ? t('study.courses.makeOptional') : t('study.courses.makeCore')}
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem className="text-destructive" onClick={() => setConfirmDelete(true)}>
                <Trash2 className="h-4 w-4 mr-2" />
                {t('common.delete')}
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>

        <CollapsibleContent>
          <div className="space-y-5 border-t px-4 py-4">
            <div className="flex flex-wrap gap-x-6 gap-y-1 text-sm text-muted-foreground">
              {course.difficulty ? (
                <span>
                  {t('study.courses.difficulty')}: {course.difficulty}/5
                </span>
              ) : null}
              {estimate && (
                <span>
                  {t('study.courses.estimate')}: {estimate}
                </span>
              )}
              <span className="inline-flex items-center gap-1">
                <Clock className="h-3.5 w-3.5" />
                {t('study.courses.logged')}: {formatMinutes(course.minutes_logged, language)}
              </span>
              {course.priority && (
                <span>
                  {t('study.courses.priority')}: {course.priority}
                </span>
              )}
              {course.status_note && <span>{course.status_note}</span>}
            </div>

            {course.prerequisites && (
              <p className="text-sm">
                <span className="font-medium">{t('study.courses.prerequisites')}:</span>{' '}
                <span className="text-muted-foreground">{course.prerequisites}</span>
              </p>
            )}

            {course.description && (
              <div className="text-sm text-muted-foreground [&_p]:my-1">
                <MarkdownRenderer>{course.description}</MarkdownRenderer>
              </div>
            )}

            <div className="flex flex-wrap items-center gap-2">
              {hasNotebook ? (
                <>
                  <Button asChild variant="outline" size="sm">
                    <Link href={`/notebooks/${encodeURIComponent(course.notebook_id as string)}`}>
                      <BookOpen className="h-4 w-4 mr-2" />
                      {t('study.courses.openNotebook', { name: course.notebook_name ?? '' })}
                    </Link>
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => updateCourse.mutate({ id: course.id, data: { notebook_id: null } })}
                  >
                    <Link2Off className="h-4 w-4 mr-2" />
                    {t('study.courses.unlinkNotebook')}
                  </Button>
                </>
              ) : (
                <>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={createNotebook.isPending}
                    onClick={() => createNotebook.mutate(course.id)}
                  >
                    <BookOpen className="h-4 w-4 mr-2" />
                    {t('study.courses.createNotebook')}
                  </Button>
                  {notebooks && notebooks.length > 0 && (
                    <Select
                      value={PICK}
                      onValueChange={(id) =>
                        id !== PICK && updateCourse.mutate({ id: course.id, data: { notebook_id: id } })
                      }
                    >
                      <SelectTrigger
                        className="h-8 w-auto text-sm"
                        aria-label={t('study.courses.linkNotebook')}
                      >
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value={PICK} disabled>
                          {t('study.courses.linkNotebook')}
                        </SelectItem>
                        {notebooks.map((nb) => (
                          <SelectItem key={nb.id} value={nb.id}>
                            {nb.name}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  )}
                  {course.notebook_missing && (
                    <span className="text-sm text-muted-foreground">
                      {t('study.courses.notebookMissing')}
                    </span>
                  )}
                </>
              )}
              {allDone && course.status !== 'completed' && (
                <Button
                  size="sm"
                  onClick={() => updateCourse.mutate({ id: course.id, data: { status: 'completed' } })}
                >
                  {t('study.courses.markCompleted')}
                </Button>
              )}
            </div>

            <div>
              <h4 className="mb-1 text-sm font-semibold">{t('study.topics.title')}</h4>
              {course.topics.length === 0 ? (
                <p className="text-sm text-muted-foreground">{t('study.topics.empty')}</p>
              ) : (
                <ul className="-mx-2">
                  {course.topics.map((topic, i) => (
                    <TopicRow
                      key={topic.id}
                      topic={topic}
                      index={i}
                      onLogSession={(topicId) => onLogSession(course.id, topicId)}
                    />
                  ))}
                </ul>
              )}
              <form onSubmit={(e) => void addTopic(e)} className="mt-2 flex gap-2">
                <Input
                  value={newTopic}
                  onChange={(e) => setNewTopic(e.target.value)}
                  placeholder={t('study.topics.addPlaceholder')}
                  maxLength={300}
                  className="h-8 text-sm"
                  aria-label={t('study.topics.add')}
                />
                <Button
                  type="submit"
                  size="sm"
                  variant="outline"
                  disabled={!newTopic.trim() || createTopic.isPending}
                >
                  <Plus className="h-4 w-4 mr-1" />
                  {t('study.topics.add')}
                </Button>
              </form>
            </div>

            <div className="space-y-1">
              <h4 className="text-sm font-semibold">{t('study.courses.notes')}</h4>
              <Textarea
                key={course.notes ?? ''}
                defaultValue={course.notes ?? ''}
                placeholder={t('study.courses.notesPlaceholder')}
                rows={3}
                maxLength={50000}
                onBlur={(e) => saveNotes(e.target.value)}
              />
            </div>
          </div>
        </CollapsibleContent>
      </Collapsible>

      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title={t('study.courses.deleteTitle')}
        description={t('study.courses.deleteDesc', { name: course.title })}
        confirmText={t('common.delete')}
        confirmVariant="destructive"
        isLoading={deleteCourse.isPending}
        onConfirm={() => deleteCourse.mutate(course.id, { onSuccess: () => setConfirmDelete(false) })}
      />
    </Card>
  )
}
