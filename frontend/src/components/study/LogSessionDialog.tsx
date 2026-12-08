'use client'

import { useMemo, useState } from 'react'

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { useCreateSession } from '@/lib/hooks/use-study'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { StudyPlan } from '@/lib/types/study'
import { localDay } from './study-format'

const NONE = '__none__'
const QUICK_MINUTES = [25, 45, 60, 90, 120]

interface LogSessionDialogProps {
  plan: StudyPlan
  open: boolean
  onOpenChange: (open: boolean) => void
  courseId?: string
  topicId?: string
}

export function LogSessionDialog({ plan, open, onOpenChange, courseId, topicId }: LogSessionDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[520px]">
        {open && (
          <LogSessionForm
            plan={plan}
            courseId={courseId}
            topicId={topicId}
            onClose={() => onOpenChange(false)}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}

interface LogSessionFormProps {
  plan: StudyPlan
  courseId?: string
  topicId?: string
  onClose: () => void
}

function LogSessionForm({ plan, courseId, topicId, onClose }: LogSessionFormProps) {
  const { t } = useTranslation()
  const createSession = useCreateSession(plan.id)
  const [day, setDay] = useState(localDay())
  const [minutes, setMinutes] = useState('60')
  const [course, setCourse] = useState(courseId ?? NONE)
  const [topic, setTopic] = useState(topicId ?? NONE)
  const [note, setNote] = useState('')

  const topics = useMemo(
    () => plan.courses.find((c) => c.id === course)?.topics ?? [],
    [plan.courses, course]
  )

  const value = Number(minutes)
  const valid = Number.isInteger(value) && value >= 1 && value <= 1440 && /^\d{4}-\d{2}-\d{2}$/.test(day)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    await createSession.mutateAsync({
      minutes: value,
      studied_on: day,
      note: note.trim() || null,
      course_id: course === NONE ? null : course,
      topic_id: course === NONE || topic === NONE ? null : topic,
    })
    onClose()
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t('study.sessions.log')}</DialogTitle>
        <DialogDescription>{t('study.sessions.logDesc')}</DialogDescription>
      </DialogHeader>
      <form onSubmit={(e) => void submit(e)} className="space-y-4">
        <div className="grid grid-cols-2 gap-3">
          <div className="space-y-2">
            <Label htmlFor="study-session-day">{t('study.sessions.date')}</Label>
            <Input
              id="study-session-day"
              type="date"
              value={day}
              max={localDay()}
              onChange={(e) => setDay(e.target.value)}
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="study-session-minutes">{t('study.sessions.minutes')}</Label>
            <Input
              id="study-session-minutes"
              type="number"
              inputMode="numeric"
              min={1}
              max={1440}
              value={minutes}
              onChange={(e) => setMinutes(e.target.value)}
            />
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          {QUICK_MINUTES.map((m) => (
            <Button
              key={m}
              type="button"
              size="sm"
              variant={value === m ? 'secondary' : 'outline'}
              onClick={() => setMinutes(String(m))}
            >
              {m} min
            </Button>
          ))}
        </div>

        <div className="space-y-2">
          <Label>{t('study.sessions.course')}</Label>
          <Select
            value={course}
            onValueChange={(v) => {
              setCourse(v)
              setTopic(NONE)
            }}
          >
            <SelectTrigger className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={NONE}>{t('study.sessions.noCourse')}</SelectItem>
              {plan.courses.map((c) => (
                <SelectItem key={c.id} value={c.id}>
                  {[c.code, c.title].filter(Boolean).join(' — ')}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        {course !== NONE && topics.length > 0 && (
          <div className="space-y-2">
            <Label>{t('study.sessions.topic')}</Label>
            <Select value={topic} onValueChange={setTopic}>
              <SelectTrigger className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={NONE}>{t('study.sessions.noTopic')}</SelectItem>
                {topics.map((tp, i) => (
                  <SelectItem key={tp.id} value={tp.id}>
                    {`${i + 1}. ${tp.title}`}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        )}

        <div className="space-y-2">
          <Label htmlFor="study-session-note">{t('study.sessions.note')}</Label>
          <Textarea
            id="study-session-note"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            maxLength={2000}
            rows={3}
          />
        </div>

        <DialogFooter className="gap-2 sm:gap-0">
          <Button type="button" variant="outline" onClick={onClose}>
            {t('common.cancel')}
          </Button>
          <Button type="submit" disabled={!valid || createSession.isPending}>
            {t('study.sessions.save')}
          </Button>
        </DialogFooter>
      </form>
    </>
  )
}
