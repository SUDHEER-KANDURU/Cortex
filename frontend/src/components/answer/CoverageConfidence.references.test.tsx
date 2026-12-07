import React from 'react';
import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import CoverageConfidence from './CoverageConfidence';

const metrics = {
  available: true, internal_resolved: 412, internal_ambiguous: 12, internal_unresolved: 50,
  internal_total: 474, external_references: 133, references_not_analyzed_cap: 0,
  coverage_gaps: 0,
  internal_resolution_rate: 412 / 474,
};

describe('CoverageConfidence reference split', () => {
  it('renders the split with an explanatory tooltip and hides the legacy mixed line', () => {
    render(
      <CoverageConfidence
        confidence={0.8}
        coverage={{ totalFiles: 10, analyzedFiles: 10, resolvedReferences: 480, unresolvedReferences: 20 }}
        referenceMetrics={metrics}
      />,
    );
    expect(screen.getByTestId('reference-internal')).toHaveTextContent('Internal 87% (412/474)');
    const block = screen.getByTestId('coverage-reference-split');
    expect(block).toHaveTextContent('External 133');
    expect(block.getAttribute('title')).toContain('not counted in the internal rate');
    expect(screen.queryByTestId('coverage-references')).toBeNull();
  });

  it('shows n/a instead of 100% with zero internal references', () => {
    render(
      <CoverageConfidence
        confidence={0.8}
        referenceMetrics={{ ...metrics, internal_resolved: 0, internal_ambiguous: 0, internal_unresolved: 0, internal_total: 0, internal_resolution_rate: null }}
      />,
    );
    expect(screen.getByTestId('reference-internal')).toHaveTextContent('Internal n/a');
  });

  it('warns when parse or fetch gaps may hide internal targets', () => {
    render(
      <CoverageConfidence
        confidence={0.8}
        referenceMetrics={{ ...metrics, coverage_gaps: 3 }}
      />,
    );
    expect(screen.getByTestId('coverage-reference-split')).toHaveTextContent(
      'Warning: 3 coverage gaps may hide internal targets',
    );
  });

  it('keeps the legacy line when no split is available', () => {
    render(
      <CoverageConfidence
        confidence={0.8}
        coverage={{ totalFiles: 10, analyzedFiles: 10, resolvedReferences: 480, unresolvedReferences: 20 }}
      />,
    );
    expect(screen.getByTestId('coverage-references')).toBeInTheDocument();
    expect(screen.queryByTestId('coverage-reference-split')).toBeNull();
  });
});
