// =============================================================================
// Diagram truncation disclosure — pure helper (no React).
// A view that cuts anything must say so: "Showing 14 of 61 modules".
// =============================================================================

import type { DiagramData } from '@/lib/api/diagrams.api';

export interface TruncationNotice {
  /** e.g. "Showing 14 of 61 modules and 30 of 52 dependencies." */
  text: string;
  /** e.g. "12 files in vendor/build directories were excluded on purpose." */
  excluded: string | null;
}

export function describeTruncation(data: DiagramData | null | undefined): TruncationNotice | null {
  if (!data) return null;
  const omittedNodes = data.omittedNodes ?? 0;
  const omittedEdges = data.omittedEdges ?? 0;
  const excludedFiles = data.excludedFiles ?? 0;
  const truncated = data.truncated ?? (omittedNodes > 0 || omittedEdges > 0);
  if (!truncated && excludedFiles <= 0) return null;

  const shownNodes = data.shownNodes ?? data.nodes.length;
  const totalNodes = data.totalNodes ?? shownNodes + omittedNodes;
  const shownEdges = data.shownEdges ?? data.edges.length;
  const totalEdges = data.totalEdges ?? shownEdges + omittedEdges;

  const pieces: string[] = [];
  if (omittedNodes > 0) pieces.push(`${shownNodes} of ${totalNodes} modules`);
  if (omittedEdges > 0) pieces.push(`${shownEdges} of ${totalEdges} dependencies`);

  return {
    text: pieces.length > 0 ? `Showing ${pieces.join(' and ')}.` : '',
    excluded:
      excludedFiles > 0
        ? `${excludedFiles.toLocaleString()} file${excludedFiles === 1 ? '' : 's'} in vendor/build directories ${excludedFiles === 1 ? 'was' : 'were'} excluded on purpose.`
        : null,
  };
}

/** Tooltip text for an aggregated edge: its real source references. */
export function describeEdgeEvidence(
  evidence: { file: string; line: number | null; target: string }[] | undefined,
  weight: number,
): string | undefined {
  if (!evidence || evidence.length === 0) return undefined;
  const lines = evidence.map(ev => `${ev.file}${ev.line ? `:${ev.line}` : ''} → ${ev.target}`);
  const more = weight > evidence.length ? `\n+${weight - evidence.length} more` : '';
  return lines.join('\n') + more;
}
