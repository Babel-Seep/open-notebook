import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createInstance } from 'i18next'
import { I18nextProvider, initReactI18next } from 'react-i18next'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { resources } from '@/lib/locales'
import { studyApi } from '@/lib/api/study'
import type { StudyPlan, StudyTopic } from '@/lib/types/study'
import { TopicRow } from './TopicRow'

vi.unmock('@/lib/hooks/use-translation')

vi.mock('@/lib/api/study', () => ({
  studyApi: {
    updateTopic: vi.fn(),
    deleteTopic: vi.fn(),
  },
}))

const topic: StudyTopic = {
  id: 'study_topic:t1',
  plan: 'study_plan:p1',
  course: 'study_course:c1',
  title: 'CAPM',
  description: 'Beta, alpha and the security market line.',
  status: 'todo',
  position: 0,
  minutes_logged: 0,
}

let queryClient: QueryClient

beforeEach(() => {
  queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  vi.mocked(studyApi.updateTopic).mockResolvedValue({ id: 'study_plan:p1' } as StudyPlan)
})

afterEach(() => {
  queryClient.clear()
  vi.clearAllMocks()
})

async function renderRow(language = 'pt-BR') {
  const i18n = createInstance()
  await i18n.use(initReactI18next).init({
    resources,
    lng: language,
    fallbackLng: false,
    interpolation: { escapeValue: false },
    react: { useSuspense: false },
  })
  render(
    <QueryClientProvider client={queryClient}>
      <I18nextProvider i18n={i18n}>
        <ul>
          <TopicRow topic={topic} index={2} onLogSession={() => {}} />
        </ul>
      </I18nextProvider>
    </QueryClientProvider>
  )
}

describe('TopicRow', () => {
  it('shows the topic numbered, with its description', async () => {
    await renderRow()
    expect(screen.getByText('3.')).toBeInTheDocument()
    expect(screen.getByText('CAPM')).toBeInTheDocument()
    expect(screen.getByText('Beta, alpha and the security market line.')).toBeInTheDocument()
  })

  it('marks the topic as learned from the checkbox', async () => {
    await renderRow()
    fireEvent.click(screen.getByRole('checkbox', { name: 'Marcar como aprendido' }))
    await waitFor(() =>
      expect(studyApi.updateTopic).toHaveBeenCalledWith('study_topic:t1', { status: 'done' })
    )
  })
})
