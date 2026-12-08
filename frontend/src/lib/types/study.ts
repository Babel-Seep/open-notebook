export type CourseStatus = 'planned' | 'next' | 'in_progress' | 'completed' | 'paused'
export type TopicStatus = 'todo' | 'in_progress' | 'done' | 'review'
export type StudyTrack = 'core' | 'optional'

export const COURSE_STATUSES: CourseStatus[] = ['planned', 'next', 'in_progress', 'completed', 'paused']
export const TOPIC_STATUSES: TopicStatus[] = ['todo', 'in_progress', 'done', 'review']

export interface TrackStats {
  courses_total: number
  courses_completed: number
  topics_total: number
  topics_done: number
  hours_remaining_min: number
  hours_remaining_max: number
  minutes_logged: number
}

export interface StudyTopic {
  id: string
  plan: string
  course: string
  title: string
  description?: string | null
  notes?: string | null
  status: TopicStatus
  completed_at?: string | null
  position: number
  minutes_logged: number
}

export interface StudyCourse {
  id: string
  plan: string
  code?: string | null
  title: string
  description?: string | null
  notes?: string | null
  difficulty?: number | null
  hours_min?: number | null
  hours_max?: number | null
  priority?: string | null
  status: CourseStatus
  status_note?: string | null
  track: StudyTrack
  prerequisites?: string | null
  position: number
  active_at?: string | null
  notebook_id?: string | null
  notebook_name?: string | null
  notebook_missing: boolean
  topics: StudyTopic[]
  topics_total: number
  topics_done: number
  minutes_logged: number
}

export interface StudyPlanSummary {
  id: string
  title: string
  description?: string | null
  weekly_hours?: number | null
  archived: boolean
  created: string
  updated: string
  core: TrackStats
  optional: TrackStats
  minutes_logged: number
  focus_course: { id: string; code?: string | null; title: string } | null
}

export interface StudyPlan extends Omit<StudyPlanSummary, 'focus_course'> {
  program_markdown?: string | null
  courses: StudyCourse[]
  minutes_last_7_days: number
}

export interface StudySession {
  id: string
  course?: string | null
  topic?: string | null
  studied_on: string
  minutes: number
  note?: string | null
  created: string
  course_code?: string | null
  course_title?: string | null
  topic_title?: string | null
}

export interface PlanUpdate {
  title?: string
  description?: string | null
  program_markdown?: string | null
  weekly_hours?: number | null
  archived?: boolean
}

export interface CourseFields {
  code?: string | null
  title?: string
  description?: string | null
  notes?: string | null
  difficulty?: number | null
  hours_min?: number | null
  hours_max?: number | null
  priority?: string | null
  status?: CourseStatus
  status_note?: string | null
  track?: StudyTrack
  prerequisites?: string | null
  position?: number
}

export interface CourseUpdate extends CourseFields {
  notebook_id?: string | null
}

export interface TopicFields {
  title?: string
  description?: string | null
  notes?: string | null
  status?: TopicStatus
  position?: number
}

export interface SessionCreate {
  minutes: number
  studied_on?: string
  note?: string | null
  course_id?: string | null
  topic_id?: string | null
}
