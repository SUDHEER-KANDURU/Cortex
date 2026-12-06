import { act, renderHook, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { getDiagramSystem, type DiagramData } from '@/lib/api/diagrams.api';
import { useDiagram } from './useDiagram';

vi.mock('@/lib/api/diagrams.api', () => ({
  getDiagramSystem: vi.fn(),
  getDiagramModule: vi.fn(),
  getDiagramClass: vi.fn(),
}));

function diagram(title: string): DiagramData {
  return {
    level: 'system', title, nodes: [], edges: [], cycles: [],
    breadcrumb: [], drilldownTargets: [],
  };
}

it('ignores a stale response after switching jobs', async () => {
  let finishOld!: (value: DiagramData) => void;
  vi.mocked(getDiagramSystem)
    .mockReturnValueOnce(new Promise(resolve => { finishOld = resolve; }))
    .mockResolvedValueOnce(diagram('new job'));
  const { result, rerender } = renderHook(({ jobId }) => useDiagram(jobId), {
    initialProps: { jobId: 'old' },
  });
  rerender({ jobId: 'new' });
  await waitFor(() => expect(result.current.data?.title).toBe('new job'));
  await act(async () => finishOld(diagram('old job')));
  expect(result.current.data?.title).toBe('new job');
});
