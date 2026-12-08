import apiClient from './client'
import {
  CourseFields,
  CourseUpdate,
  PlanUpdate,
  SessionCreate,
  StudyPlan,
  StudyPlanSummary,
  StudySession,
  TopicFields,
} from '@/lib/types/study'

const enc = encodeURIComponent

export const studyApi = {
  listPlans: async () => (await apiClient.get<StudyPlanSummary[]>('/study/plans')).data,

  getPlan: async (id: string) => (await apiClient.get<StudyPlan>(`/study/plans/${enc(id)}`)).data,

  createPlan: async (data: { title: string; description?: string | null }) =>
    (await apiClient.post<StudyPlan>('/study/plans', data)).data,

  importPlan: async (data: { markdown: string; title?: string | null }) =>
    (await apiClient.post<StudyPlan>('/study/plans/import', data)).data,

  updatePlan: async (id: string, data: PlanUpdate) =>
    (await apiClient.patch<StudyPlan>(`/study/plans/${enc(id)}`, data)).data,

  deletePlan: async (id: string) => {
    await apiClient.delete(`/study/plans/${enc(id)}`)
  },

  createCourse: async (planId: string, data: CourseFields) =>
    (await apiClient.post<StudyPlan>(`/study/plans/${enc(planId)}/courses`, data)).data,

  updateCourse: async (id: string, data: CourseUpdate) =>
    (await apiClient.patch<StudyPlan>(`/study/courses/${enc(id)}`, data)).data,

  deleteCourse: async (id: string) => (await apiClient.delete<StudyPlan>(`/study/courses/${enc(id)}`)).data,

  createCourseNotebook: async (id: string) =>
    (await apiClient.post<StudyPlan>(`/study/courses/${enc(id)}/notebook`)).data,

  createTopic: async (courseId: string, data: TopicFields) =>
    (await apiClient.post<StudyPlan>(`/study/courses/${enc(courseId)}/topics`, data)).data,

  updateTopic: async (id: string, data: TopicFields) =>
    (await apiClient.patch<StudyPlan>(`/study/topics/${enc(id)}`, data)).data,

  deleteTopic: async (id: string) => (await apiClient.delete<StudyPlan>(`/study/topics/${enc(id)}`)).data,

  listSessions: async (planId: string) =>
    (await apiClient.get<StudySession[]>(`/study/plans/${enc(planId)}/sessions`)).data,

  createSession: async (planId: string, data: SessionCreate) =>
    (await apiClient.post<StudySession>(`/study/plans/${enc(planId)}/sessions`, data)).data,

  deleteSession: async (id: string) => {
    await apiClient.delete(`/study/sessions/${enc(id)}`)
  },
}
