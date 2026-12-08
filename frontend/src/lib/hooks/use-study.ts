import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { studyApi } from '@/lib/api/study'
import { QUERY_KEYS } from '@/lib/api/query-client'
import { useToast } from '@/lib/hooks/use-toast'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorKey } from '@/lib/utils/error-handler'
import {
  CourseFields,
  CourseUpdate,
  PlanUpdate,
  SessionCreate,
  StudyPlan,
  TopicFields,
} from '@/lib/types/study'

export function useStudyPlans() {
  return useQuery({
    queryKey: QUERY_KEYS.studyPlans,
    queryFn: () => studyApi.listPlans(),
  })
}

export function useStudyPlan(id: string) {
  return useQuery({
    queryKey: QUERY_KEYS.studyPlan(id),
    queryFn: () => studyApi.getPlan(id),
    enabled: !!id,
  })
}

export function useStudySessions(planId: string) {
  return useQuery({
    queryKey: QUERY_KEYS.studySessions(planId),
    queryFn: () => studyApi.listSessions(planId),
    enabled: !!planId,
  })
}

function useErrorToast() {
  const { toast } = useToast()
  const { t } = useTranslation()
  return (error: unknown, fallbackKey: string) =>
    toast({
      title: t('common.error'),
      description: t(getApiErrorKey(error, fallbackKey)),
      variant: 'destructive',
    })
}

/** Every study mutation answers with the whole plan: put it in the cache. */
function usePlanMutation<V>(
  mutationFn: (vars: V) => Promise<StudyPlan>,
  fallbackKey: string,
  alsoInvalidate?: readonly unknown[]
) {
  const queryClient = useQueryClient()
  const showError = useErrorToast()
  return useMutation({
    mutationFn,
    onSuccess: (plan) => {
      queryClient.setQueryData(QUERY_KEYS.studyPlan(plan.id), plan)
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.studyPlans })
      if (alsoInvalidate) queryClient.invalidateQueries({ queryKey: alsoInvalidate })
    },
    onError: (error: unknown) => showError(error, fallbackKey),
  })
}

export function useCreateStudyPlan() {
  return usePlanMutation(
    (data: { title: string; description?: string | null }) => studyApi.createPlan(data),
    'study.errors.save'
  )
}

export function useImportStudyPlan() {
  return usePlanMutation(
    (data: { markdown: string; title?: string | null }) => studyApi.importPlan(data),
    'study.errors.import'
  )
}

export function useUpdateStudyPlan() {
  return usePlanMutation(
    ({ id, data }: { id: string; data: PlanUpdate }) => studyApi.updatePlan(id, data),
    'study.errors.save'
  )
}

export function useDeleteStudyPlan() {
  const queryClient = useQueryClient()
  const showError = useErrorToast()
  return useMutation({
    mutationFn: (id: string) => studyApi.deletePlan(id),
    onSuccess: (_, id) => {
      queryClient.removeQueries({ queryKey: QUERY_KEYS.studyPlan(id) })
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.studyPlans })
    },
    onError: (error: unknown) => showError(error, 'study.errors.delete'),
  })
}

export function useCreateCourse() {
  return usePlanMutation(
    ({ planId, data }: { planId: string; data: CourseFields }) => studyApi.createCourse(planId, data),
    'study.errors.save'
  )
}

export function useUpdateCourse() {
  return usePlanMutation(
    ({ id, data }: { id: string; data: CourseUpdate }) => studyApi.updateCourse(id, data),
    'study.errors.save'
  )
}

export function useDeleteCourse() {
  return usePlanMutation((id: string) => studyApi.deleteCourse(id), 'study.errors.delete')
}

export function useCreateCourseNotebook() {
  return usePlanMutation(
    (id: string) => studyApi.createCourseNotebook(id),
    'study.errors.save',
    QUERY_KEYS.notebooks
  )
}

export function useCreateTopic() {
  return usePlanMutation(
    ({ courseId, data }: { courseId: string; data: TopicFields }) => studyApi.createTopic(courseId, data),
    'study.errors.save'
  )
}

export function useUpdateTopic() {
  return usePlanMutation(
    ({ id, data }: { id: string; data: TopicFields }) => studyApi.updateTopic(id, data),
    'study.errors.save'
  )
}

export function useDeleteTopic() {
  return usePlanMutation((id: string) => studyApi.deleteTopic(id), 'study.errors.delete')
}

export function useCreateSession(planId: string) {
  const queryClient = useQueryClient()
  const showError = useErrorToast()
  return useMutation({
    mutationFn: (data: SessionCreate) => studyApi.createSession(planId, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.studySessions(planId) })
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.studyPlan(planId) })
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.studyPlans })
    },
    onError: (error: unknown) => showError(error, 'study.errors.save'),
  })
}

export function useDeleteSession(planId: string) {
  const queryClient = useQueryClient()
  const showError = useErrorToast()
  return useMutation({
    mutationFn: (id: string) => studyApi.deleteSession(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.studySessions(planId) })
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.studyPlan(planId) })
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.studyPlans })
    },
    onError: (error: unknown) => showError(error, 'study.errors.delete'),
  })
}
