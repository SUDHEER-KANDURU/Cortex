import { describe, it, expect } from 'vitest';
import type { ReferenceMetrics } from '@/lib/api/graph.api';
import { formatReferenceSplit } from './referenceMetrics';

const m = (over: Partial<ReferenceMetrics> = {}): ReferenceMetrics => ({
  available: true, internal_resolved: 412, internal_ambiguous: 12, internal_unresolved: 50,
  internal_total: 474, external_references: 133, references_not_analyzed_cap: 0,
  internal_resolution_rate: 412 / 474, ...over,
});

describe('formatReferenceSplit', () => {
  it('shows the internal rate and the external/unresolved/ambiguous split', () => {
    const view = formatReferenceSplit(m());
    expect(view?.headline).toBe('Internal 87% (412/474)');
    expect(view?.parts).toEqual(['External 133', 'Unresolved 50', 'Ambiguous 12']);
  });

  it('never shows 100% when there are no internal references', () => {
    const view = formatReferenceSplit(m({
      internal_resolved: 0, internal_ambiguous: 0, internal_unresolved: 0,
      internal_total: 0, internal_resolution_rate: null,
    }));
    expect(view?.headline).toBe('Internal n/a (no internal references)');
    expect(view?.headline).not.toContain('100');
  });

  it('adds the cap count only when something was skipped', () => {
    expect(formatReferenceSplit(m({ references_not_analyzed_cap: 4 }))?.parts).toContain('Not analyzed (cap) 4');
  });

  it('is null for unavailable (older) analyses', () => {
    expect(formatReferenceSplit(m({ available: false }))).toBeNull();
    expect(formatReferenceSplit(null)).toBeNull();
  });
});
