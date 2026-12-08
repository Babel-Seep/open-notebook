import { useQuery } from '@tanstack/react-query'
import { officeEnabled } from '@/lib/office'

/** Whether Babel's documents editor is there (asked once per page load). */
export function useOfficeEnabled() {
  return useQuery({
    queryKey: ['office', 'status'],
    queryFn: officeEnabled,
    staleTime: Infinity,
    retry: false,
  })
}
