import { act, renderHook } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { getJob } from '@/lib/api/jobs.api';
import type { Job } from '@/types';
import { useJobPolling } from './useJobPolling';

vi.mock('@/lib/api/jobs.api', () => ({ getJob: vi.fn() }));

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

it('waits for the current poll and stops after a terminal result', async () => {
  vi.useFakeTimers();
  vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible');
  let finish!: (job: Job) => void;
  vi.mocked(getJob).mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
  const { result } = renderHook(() => useJobPolling('job-1'));

  await act(async () => vi.advanceTimersByTimeAsync(9_000));
  expect(getJob).toHaveBeenCalledTimes(1);
  await act(async () => finish({ id: 'job-1', status: 'completed' } as Job));
  await act(async () => vi.advanceTimersByTimeAsync(9_000));

  expect(result.current.job?.status).toBe('completed');
  expect(getJob).toHaveBeenCalledTimes(1);
});
