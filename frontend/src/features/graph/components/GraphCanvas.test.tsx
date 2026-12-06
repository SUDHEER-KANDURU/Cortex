import { describe, expect, it } from 'vitest';
import { layoutGraph } from './GraphCanvas';
import type { GraphEdge, GraphNode } from '@/types';

function node(id: string): GraphNode {
  return { id, label: id, node_type: 'File', properties: {}, job_id: 'job', created_at: '' };
}

describe('knowledge graph layout', () => {
  it('ranks connected nodes and produces the same layout when inputs are reordered', () => {
    const source = node('source');
    const target = node('target');
    const edge = {
      id: 'link', source_id: source.id, target_id: target.id, relationship: 'IMPORTS',
      job_id: 'job', properties: {}, created_at: '',
    } satisfies GraphEdge;
    const forward = layoutGraph([source, target], [edge]);
    expect(layoutGraph([target, source], [edge])).toEqual(forward);
    expect(forward.nodes[0].position.x).toBeLessThan(forward.nodes[1].position.x);
    expect(forward.nodes[0].sourcePosition).toBe('right');
    expect(forward.nodes[1].targetPosition).toBe('left');
    expect(layoutGraph([target], [edge]).edges).toEqual([]);
  });
});
