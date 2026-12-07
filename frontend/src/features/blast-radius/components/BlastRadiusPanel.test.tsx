import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import type { BlastRadiusData } from '@/lib/api/blast-radius.api';
import type { GraphNode } from '@/types';

const mockGetBlastRadius = vi.fn();
vi.mock('@/lib/api/blast-radius.api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/api/blast-radius.api')>('@/lib/api/blast-radius.api');
  return { ...actual, getBlastRadius: (...args: unknown[]) => mockGetBlastRadius(...args) };
});

import BlastRadiusPanel from './BlastRadiusPanel';

const result: BlastRadiusData = {
  target_id: 'target', target_label: 'Target', target_type: 'Function', target_file: 'src/core.py',
  direct_dependents: [{ id: 'caller', label: 'caller', node_type: 'Function', file_path: 'src/caller.py', distance: 1, relationship: 'CALLS', source_file: 'src/caller.py', source_line: 21 }],
  transitive_dependents: [], affected_modules: [], affected_tests: [], risk_level: 'low', risk_score: 10,
  risk_factors: ['1 direct dependent'], impact_paths: [],
  possible_additional_dependents: [{ source_node_id: 'maybe', source_label: 'maybe', source_file: 'src/possible.py', source_line: 42, target_name: 'target', candidates: ['src/core.py::Target.run', 'src/other.py::Other.run'] }],
  max_depth: 4, shown_dependents: 1, total_dependents: 4, omitted_by_depth: 3, omitted_by_cap: 0, dependents_cap: 500,
};

beforeEach(() => mockGetBlastRadius.mockReset());

describe('BlastRadiusPanel evidence', () => {
  it('shows source evidence, possible dependents, and truncation disclosure', async () => {
    mockGetBlastRadius.mockResolvedValue(result);
    const target = {
      id: 'target', label: 'Target', node_type: 'Function', job_id: 'job-1', created_at: new Date().toISOString(),
      properties: { file: 'src/core.py' },
    } as GraphNode;
    render(<BlastRadiusPanel jobId="job-1" nodes={[target]} />);
    fireEvent.click(screen.getByText('Target'));
    expect(await screen.findByText(/src\/caller\.py:21/)).toBeInTheDocument();
    expect(screen.getByText(/Possible additional dependents \(unresolved\)/)).toBeInTheDocument();
    expect(screen.getByText(/src\/possible\.py:42/)).toBeInTheDocument();
    expect(screen.getByText(/Showing 1 of 4 confirmed dependents/)).toBeInTheDocument();
  });
});
