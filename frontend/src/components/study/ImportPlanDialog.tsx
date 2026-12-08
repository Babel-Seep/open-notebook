'use client'

import { useRef, useState } from 'react'
import { useRouter } from 'next/navigation'
import { FileUp } from 'lucide-react'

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
import { useImportStudyPlan } from '@/lib/hooks/use-study'
import { useTranslation } from '@/lib/hooks/use-translation'

// The API refuses longer programmes (open_notebook/study/markdown_import.py)
const MAX_CHARS = 500_000

interface ImportPlanDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
}

export function ImportPlanDialog({ open, onOpenChange }: ImportPlanDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[720px]">
        {/* the form's state lives only while the dialog is open */}
        {open && <ImportPlanForm onClose={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  )
}

function ImportPlanForm({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation()
  const router = useRouter()
  const importPlan = useImportStudyPlan()
  const fileInput = useRef<HTMLInputElement>(null)
  const [markdown, setMarkdown] = useState('')
  const [title, setTitle] = useState('')
  const [fileError, setFileError] = useState<string | null>(null)

  const readFile = async (file: File | undefined) => {
    setFileError(null)
    if (!file) return
    const text = await file.text()
    if (text.length > MAX_CHARS) {
      setFileError(t('study.import.tooLong'))
      return
    }
    setMarkdown(text)
  }

  const submit = async () => {
    const plan = await importPlan.mutateAsync({ markdown, title: title.trim() || null })
    onClose()
    router.push(`/study/${encodeURIComponent(plan.id)}`)
  }

  const tooLong = markdown.length > MAX_CHARS

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t('study.import.title')}</DialogTitle>
        <DialogDescription>{t('study.import.description')}</DialogDescription>
      </DialogHeader>

      <div className="space-y-4">
        <div className="flex items-center gap-3">
          <input
            ref={fileInput}
            type="file"
            accept=".md,.markdown,.txt,text/markdown,text/plain"
            className="hidden"
            onChange={(e) => {
              void readFile(e.target.files?.[0])
              e.target.value = ''
            }}
          />
          <Button type="button" variant="outline" onClick={() => fileInput.current?.click()}>
            <FileUp className="h-4 w-4 mr-2" />
            {t('study.import.chooseFile')}
          </Button>
          <span className="text-sm text-muted-foreground">{t('study.import.orPaste')}</span>
        </div>
        {fileError && <p className="text-sm text-destructive">{fileError}</p>}

        <div className="space-y-2">
          <Label htmlFor="study-import-markdown">{t('study.import.markdown')}</Label>
          <Textarea
            id="study-import-markdown"
            value={markdown}
            onChange={(e) => setMarkdown(e.target.value)}
            placeholder={t('study.import.placeholder')}
            rows={12}
            className="font-mono text-xs"
          />
          {tooLong && <p className="text-sm text-destructive">{t('study.import.tooLong')}</p>}
        </div>

        <div className="space-y-2">
          <Label htmlFor="study-import-title">{t('study.import.titleOverride')}</Label>
          <Input
            id="study-import-title"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            maxLength={300}
            autoComplete="off"
          />
        </div>
      </div>

      <DialogFooter className="gap-2 sm:gap-0">
        <Button type="button" variant="outline" onClick={onClose}>
          {t('common.cancel')}
        </Button>
        <Button
          type="button"
          onClick={() => void submit()}
          disabled={!markdown.trim() || tooLong || importPlan.isPending}
        >
          {importPlan.isPending ? t('study.import.importing') : t('study.import.submit')}
        </Button>
      </DialogFooter>
    </>
  )
}
