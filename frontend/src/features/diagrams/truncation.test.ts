import { describe, it, expect } from 'vitest';
import type { DiagramData } from '@/lib/api/diagrams.api';
import { describeEdgeEvidence, describeTruncation } from './truncation';

const base: DiagramData = {
  level: 'system', title: 't', nodes: [], edges: [], cycles: [], breadcrumb: [], drilldownTargets: [],
};

describe('describeTruncation', () => {
  it('returns null when nothing was cut or excluded', () => {
    expect(describeTruncation(base)).toBeNull();
    expect(describeTruncation({ ...base, truncated: false, omittedNodes: 0, omittedEdges: 0 })).toBeNull();
    expect(describeTruncation(null)).toBeNull();
  });

  it('says "Showing X of Y" for modules and dependencies', () => {
    const notice = describeTruncation({
      ...base, truncated: true, omittedNodes: 47, omittedEdges: 22,
      shownNodes: 14, totalNodes: 61, shownEdges: 30, totalEdges: 52,
    });
    expect(notice?.text).toBe('Showing 14 of 61 modules and 30 of 52 dependencies.');
    expect(notice?.excluded).toBeNull();
  });

  it('falls back to omitted counts for older responses', () => {
    const notice = describeTruncation({ ...base, omittedNodes: 3 });
    expect(notice?.text).toBe('Showing 0 of 3 modules.');
  });

  it('reports excluded vendor/build files even when nothing was truncated', () => {
    const notice = describeTruncation({ ...base, truncated: false, excludedFiles: 12 });
    expect(notice?.text).toBe('');
    expect(notice?.excluded).toBe('12 files in vendor/build directories were excluded on purpose.');
    expect(describeTruncation({ ...base, excludedFiles: 1 })?.excluded).toContain('1 file in vendor/build directories was excluded');
  });
});

describe('describeEdgeEvidence', () => {
  it('lists file:line references and how many more exist', () => {
    const text = describeEdgeEvidence(
      [{ file: 'a/x.py', line: 3, target: 'b/y.py' }, { file: 'a/z.py', line: null, target: 'b/y.py' }],
      5,
    );
    expect(text).toBe('a/x.py:3 → b/y.py\na/z.py → b/y.py\n+3 more');
  });

  it('is undefined for legacy edges without evidence', () => {
    expect(describeEdgeEvidence(undefined, 4)).toBeUndefined();
    expect(describeEdgeEvidence([], 4)).toBeUndefined();
  });
});
