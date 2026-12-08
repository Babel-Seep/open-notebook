'use client'

import { useState } from 'react'
import Link from 'next/link'
import { FileUp, GraduationCap, Plus } from 'lucide-react'

import { AppShell } from '@/components/layout/AppShell'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Progress } from '@/components/ui/progress'
import { EmptyState } from '@/components/common/EmptyState'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { CreatePlanDialog } from '@/components/study/CreatePlanDialog'
import { ImportPlanDialog } from '@/components/study/ImportPlanDialog'
import { formatMinutes, percent, plainPreview } from '@/components/study/study-format'
import { useStudyPlans } from '@/lib/hooks/use-study'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { StudyPlanSummary } from '@/lib/types/study'

function PlanCard({ plan }: { plan: StudyPlanSummary }) {
  const { t, language } = useTranslation()
  const core = plan.core
  return (
    <Link href={`/study/${encodeURIComponent(plan.id)}`} className="block">
      <Card className="h-full gap-3 p-5 transition-colors hover:border-primary/50">
        <h2 className="font-display text-lg font-semibold leading-tight">{plan.title}</h2>
        {plan.description && (
          <p className="line-clamp-2 text-sm text-muted-foreground">{plainPreview(plan.description)}</p>
        )}
        <div className="space-y-1">
          <Progress value={percent(core.topics_done, core.topics_total)} className="h-2" />
          <p className="text-xs text-muted-foreground tabular-nums">
            {t('study.progressLine', {
              courses: core.courses_completed,
              coursesTotal: core.courses_total,
              topics: core.topics_done,
              topicsTotal: core.topics_total,
            })}
          </p>
        </div>
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
          {plan.focus_course && (
            <span>
              <span className="text-muted-foreground">{t('study.focus')}: </span>
              {[plan.focus_course.code, plan.focus_course.title].filter(Boolean).join(' — ')}
            </span>
          )}
          <span className="text-muted-foreground">
            {t('study.loggedTotal', { time: formatMinutes(plan.minutes_logged, language) })}
          </span>
        </div>
      </Card>
    </Link>
  )
}

export default function StudyPage() {
  const { t } = useTranslation()
  const { data: plans, isLoading } = useStudyPlans()
  const [importOpen, setImportOpen] = useState(false)
  const [createOpen, setCreateOpen] = useState(false)

  const active = (plans ?? []).filter((p) => !p.archived)
  const archived = (plans ?? []).filter((p) => p.archived)

  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto">
        <div className="p-6 space-y-6">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h1 className="font-display text-2xl font-bold tracking-tight">{t('study.title')}</h1>
              <p className="text-sm text-muted-foreground">{t('study.subtitle')}</p>
            </div>
            <div className="flex gap-2">
              <Button variant="outline" onClick={() => setImportOpen(true)}>
                <FileUp className="h-4 w-4 mr-2" />
                {t('study.import.button')}
              </Button>
              <Button onClick={() => setCreateOpen(true)}>
                <Plus className="h-4 w-4 mr-2" />
                {t('study.newPlan')}
              </Button>
            </div>
          </div>

          {isLoading ? (
            <LoadingSpinner />
          ) : active.length === 0 && archived.length === 0 ? (
            <EmptyState
              icon={GraduationCap}
              title={t('study.emptyTitle')}
              description={t('study.emptyDesc')}
              action={<Button onClick={() => setImportOpen(true)}>{t('study.import.button')}</Button>}
            />
          ) : (
            <div className="space-y-8">
              <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
                {active.map((plan) => (
                  <PlanCard key={plan.id} plan={plan} />
                ))}
              </div>
              {archived.length > 0 && (
                <section className="space-y-3">
                  <h2 className="text-sm font-semibold text-muted-foreground">{t('study.archived')}</h2>
                  <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3 opacity-80">
                    {archived.map((plan) => (
                      <PlanCard key={plan.id} plan={plan} />
                    ))}
                  </div>
                </section>
              )}
            </div>
          )}
        </div>
      </div>
      <ImportPlanDialog open={importOpen} onOpenChange={setImportOpen} />
      <CreatePlanDialog open={createOpen} onOpenChange={setCreateOpen} />
    </AppShell>
  )
}
