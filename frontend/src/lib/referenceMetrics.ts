// =============================================================================
// Reference metrics formatting — pure helpers (no React).
//
// The internal resolution rate only covers references INTO the repository.
// External references (stdlib, third-party, builtins) are shown separately and
// never inflate it. When there are no internal references the rate is "n/a",
// never "100%".
// =============================================================================

import type { ReferenceMetrics } from '@/lib/api/graph.api';

export interface ReferenceSplitView {
  /** e.g. "Internal 87% (412/474)" or "Internal n/a (no internal references)". */
  headline: string;
  /** e.g. ["External 133", "Unresolved 31", "Ambiguous 12", "Not analyzed (cap) 4"]. */
  parts: string[];
}

export function formatReferenceSplit(m: ReferenceMetrics | null | undefined): ReferenceSplitView | null {
  if (!m || !m.available) return null;
  const headline =
    m.internal_resolution_rate === null || m.internal_total <= 0
      ? 'Internal n/a (no internal references)'
      : `Internal ${Math.round(m.internal_resolution_rate * 100)}% (${m.internal_resolved.toLocaleString()}/${m.internal_total.toLocaleString()})`;
  const parts = [
    `External ${m.external_references.toLocaleString()}`,
    `Unresolved ${m.internal_unresolved.toLocaleString()}`,
    `Ambiguous ${m.internal_ambiguous.toLocaleString()}`,
  ];
  if (m.references_not_analyzed_cap > 0) {
    parts.push(`Not analyzed (cap) ${m.references_not_analyzed_cap.toLocaleString()}`);
  }
  const coverageGaps = m.coverage_gaps ?? 0;
  if (coverageGaps > 0) {
    parts.push(`Warning: ${coverageGaps.toLocaleString()} coverage gaps may hide internal targets`);
  }
  return { headline, parts };
}

export const REFERENCE_SPLIT_EXPLANATION =
  'Internal: references to code inside this repository, resolved to exactly one target. ' +
  'External: standard library, third-party or builtin references (not counted in the internal rate). ' +
  'Unresolved: looks internal but no target was found. ' +
  'Ambiguous: several internal candidates, none chosen. ' +
  'Not analyzed (cap): skipped by a per-function limit. ' +
  'Coverage gaps can cause otherwise external-looking calls to be classified as possibly missing internal definitions.';
