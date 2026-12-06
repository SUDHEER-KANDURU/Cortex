// =============================================================================
// useJobPolling — Polls a job's status until it reaches a terminal state.
// Automatically stops polling when status is completed, failed, or cancelled.
// Cleans up the timer on component unmount.
// =============================================================================

'use client';

import { useState, useEffect } from 'react';
import type { Job, JobStatus } from '@/types';
import { getJob } from '@/lib/api/jobs.api';

const POLL_INTERVAL_MS = 3000;

/** Statuses that indicate no further progress will occur */
const TERMINAL_STATUSES: JobStatus[] = ['completed', 'failed', 'cancelled'];

export interface UseJobPollingReturn {
  job: Job | null;
  isLoading: boolean;
  error: string | null;
}

/**
 * Wait 3 seconds between job status requests.
 * Stops automatically when the job reaches a terminal state.
 *
 * @param jobId - UUID of the job to poll, or null to skip polling
 */
export function useJobPolling(jobId: string | null): UseJobPollingReturn {
  const [job, setJob] = useState<Job | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setJob(null);
    setError(null);
    setIsLoading(Boolean(jobId));
    if (!jobId) return;

    let isActive = true;
    let timeout: ReturnType<typeof setTimeout> | undefined;

    const poll = async (): Promise<void> => {
      let terminal = false;
      try {
        const fetched = await getJob(jobId);
        if (!isActive) return;
        terminal = TERMINAL_STATUSES.includes(fetched.status);
        setJob(fetched);
        setError(null);
      } catch (err: unknown) {
        if (!isActive) return;
        setError(err instanceof Error ? err.message : 'Failed to fetch job status.');
      } finally {
        if (isActive) {
          setIsLoading(false);
          if (!terminal) timeout = setTimeout(pollWhenVisible, POLL_INTERVAL_MS);
        }
      }
    };

    function pollWhenVisible() {
      if (document.visibilityState === 'hidden') {
        timeout = setTimeout(pollWhenVisible, POLL_INTERVAL_MS);
        return;
      }
      void poll();
    }

    void poll();
    return () => {
      isActive = false;
      clearTimeout(timeout);
    };
  }, [jobId]);

  return { job, isLoading, error };
}
