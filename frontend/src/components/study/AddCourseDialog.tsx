'use client'

import { useState } from 'react'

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
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { useCreateCourse } from '@/lib/hooks/use-study'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { StudyTrack } from '@/lib/types/study'

interface AddCourseDialogProps {
  planId: string
  open: boolean
  onOpenChange: (open: boolean) => void
}

function hours(value: string): number | null {
  const n = Number(value.replace(',', '.'))
  return value.trim() && Number.isFinite(n) && n >= 0 ? n : null
}

export function AddCourseDialog({ planId, open, onOpenChange }: AddCourseDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[480px]">
        {open && <AddCourseForm planId={planId} onClose={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  )
}

function AddCourseForm({ planId, onClose }: { planId: string; onClose: () => void }) {
  const { t } = useTranslation()
  const createCourse = useCreateCourse()
  const [code, setCode] = useState('')
  const [title, setTitle] = useState('')
  const [low, setLow] = useState('')
  const [high, setHigh] = useState('')
  const [track, setTrack] = useState<StudyTrack>('core')

  const lowH = hours(low)
  const highH = hours(high)
  const valid = !!title.trim() && (lowH == null || highH == null || lowH <= highH)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    await createCourse.mutateAsync({
      planId,
      data: {
        code: code.trim() || null,
        title: title.trim(),
        hours_min: lowH,
        hours_max: highH ?? lowH,
        track,
      },
    })
    onClose()
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t('study.courses.add')}</DialogTitle>
        <DialogDescription>{t('study.courses.addDesc')}</DialogDescription>
      </DialogHeader>
      <form onSubmit={(e) => void submit(e)} className="space-y-4">
        <div className="grid grid-cols-[6rem_1fr] gap-3">
          <div className="space-y-2">
            <Label htmlFor="study-course-code">{t('study.courses.code')}</Label>
            <Input
              id="study-course-code"
              value={code}
              onChange={(e) => setCode(e.target.value)}
              maxLength={32}
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="study-course-title">{t('study.courses.name')} *</Label>
            <Input
              id="study-course-title"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              maxLength={300}
              autoComplete="off"
            />
          </div>
        </div>
        <div className="grid grid-cols-3 gap-3">
          <div className="space-y-2">
            <Label htmlFor="study-course-low">{t('study.courses.hoursMin')}</Label>
            <Input
              id="study-course-low"
              inputMode="decimal"
              value={low}
              onChange={(e) => setLow(e.target.value)}
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="study-course-high">{t('study.courses.hoursMax')}</Label>
            <Input
              id="study-course-high"
              inputMode="decimal"
              value={high}
              onChange={(e) => setHigh(e.target.value)}
            />
          </div>
          <div className="space-y-2">
            <Label>{t('study.courses.track')}</Label>
            <Select value={track} onValueChange={(v) => setTrack(v as StudyTrack)}>
              <SelectTrigger className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="core">{t('study.track.core')}</SelectItem>
                <SelectItem value="optional">{t('study.track.optional')}</SelectItem>
              </SelectContent>
            </Select>
          </div>
        </div>
        <DialogFooter className="gap-2 sm:gap-0">
          <Button type="button" variant="outline" onClick={onClose}>
            {t('common.cancel')}
          </Button>
          <Button type="submit" disabled={!valid || createCourse.isPending}>
            {t('study.courses.add')}
          </Button>
        </DialogFooter>
      </form>
    </>
  )
}
