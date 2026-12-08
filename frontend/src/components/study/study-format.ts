import type { CourseStatus, StudyCourse, TopicStatus } from '@/lib/types/study'

/** 95 → "1,6 h" (in the UI language); under an hour → "45 min". */
export function formatMinutes(minutes: number, language: string): string {
  if (!minutes) return '0 h'
  if (minutes < 60) return `${minutes} min`
  const hours = minutes / 60
  return `${new Intl.NumberFormat(language, { maximumFractionDigits: 1 }).format(hours)} h`
}

/** An estimate in hours: "20–30 h", "12 h", "" when unknown. */
export function formatHoursRange(
  low: number | null | undefined,
  high: number | null | undefined,
  language: string
): string {
  const fmt = new Intl.NumberFormat(language, { maximumFractionDigits: 0 })
  if (low == null && high == null) return ''
  const a = Math.round(low ?? high ?? 0)
  const b = Math.round(high ?? low ?? 0)
  return a === b ? `${fmt.format(a)} h` : `${fmt.format(a)}–${fmt.format(b)} h`
}

export function percent(done: number, total: number): number {
  return total ? Math.round((done / total) * 100) : 0
}

/** A day as YYYY-MM-DD in the browser's own calendar (not UTC). */
export function localDay(date: Date = new Date()): string {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

export const COURSE_STATUS_CLASS: Record<CourseStatus, string> = {
  planned: 'bg-popover text-muted-foreground',
  next: 'border-transparent bg-gold-tint text-gold-deep',
  in_progress: 'border-transparent bg-sage-tint text-sage-deep',
  completed: 'border-transparent bg-fern-tint text-primary dark:text-fern',
  paused: 'border-transparent bg-slate-hue-tint text-slate-hue-deep',
}

export const TOPIC_STATUS_CLASS: Record<TopicStatus, string> = {
  todo: 'bg-popover text-muted-foreground',
  in_progress: 'border-transparent bg-sage-tint text-sage-deep',
  done: 'border-transparent bg-fern-tint text-primary dark:text-fern',
  review: 'border-transparent bg-gold-tint text-gold-deep',
}

/**
 * The course to work on now: the one marked next, else the course in progress
 * worked on last (`active_at`), else the first in progress.
 */
export function focusCourse(courses: StudyCourse[]): StudyCourse | undefined {
  const marked = courses.find((c) => c.status === 'next')
  if (marked) return marked
  const started = courses.filter((c) => c.status === 'in_progress')
  const touched = started.filter((c) => c.active_at)
  if (touched.length) {
    return touched.reduce((a, b) => ((b.active_at as string) > (a.active_at as string) ? b : a))
  }
  return started[0]
}

/** First paragraph of a Markdown text, without markup, for one-line previews. */
export function plainPreview(markdown: string | null | undefined, max = 220): string {
  if (!markdown) return ''
  const text = markdown
    .split(/\n\s*\n/)
    .map((p) =>
      p
        .replace(/[#*_`>|]/g, '')
        .replace(/\s+/g, ' ')
        .trim()
    )
    .filter(Boolean)
    .join(' · ')
  return text.length > max ? `${text.slice(0, max - 1).trimEnd()}…` : text
}

// i18n keys written out (the unused-key check reads the source for them)
export const COURSE_STATUS_LABEL: Record<CourseStatus, string> = {
  planned: 'study.courseStatus.planned',
  next: 'study.courseStatus.next',
  in_progress: 'study.courseStatus.in_progress',
  completed: 'study.courseStatus.completed',
  paused: 'study.courseStatus.paused',
}

export const TOPIC_STATUS_LABEL: Record<TopicStatus, string> = {
  todo: 'study.topicStatus.todo',
  in_progress: 'study.topicStatus.in_progress',
  done: 'study.topicStatus.done',
  review: 'study.topicStatus.review',
}
