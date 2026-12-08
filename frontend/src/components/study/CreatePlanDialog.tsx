'use client'

import { useState } from 'react'
import { useRouter } from 'next/navigation'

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
import { useCreateStudyPlan } from '@/lib/hooks/use-study'
import { useTranslation } from '@/lib/hooks/use-translation'

interface CreatePlanDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
}

export function CreatePlanDialog({ open, onOpenChange }: CreatePlanDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[480px]">
        {open && <CreatePlanForm onClose={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  )
}

function CreatePlanForm({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation()
  const router = useRouter()
  const createPlan = useCreateStudyPlan()
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    const plan = await createPlan.mutateAsync({
      title: title.trim(),
      description: description.trim() || null,
    })
    onClose()
    router.push(`/study/${encodeURIComponent(plan.id)}`)
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t('study.newPlan')}</DialogTitle>
        <DialogDescription>{t('study.newPlanDesc')}</DialogDescription>
      </DialogHeader>
      <form onSubmit={(e) => void submit(e)} className="space-y-4">
        <div className="space-y-2">
          <Label htmlFor="study-plan-title">{t('study.planTitle')} *</Label>
          <Input
            id="study-plan-title"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            maxLength={300}
            autoComplete="off"
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="study-plan-description">{t('common.description')}</Label>
          <Textarea
            id="study-plan-description"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            rows={4}
          />
        </div>
        <DialogFooter className="gap-2 sm:gap-0">
          <Button type="button" variant="outline" onClick={onClose}>
            {t('common.cancel')}
          </Button>
          <Button type="submit" disabled={!title.trim() || createPlan.isPending}>
            {createPlan.isPending ? t('common.creating') : t('study.newPlan')}
          </Button>
        </DialogFooter>
      </form>
    </>
  )
}
