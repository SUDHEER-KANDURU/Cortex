'use client';
// =============================================================================
// ArchitectureDiagramPanel — Self-contained panel that fetches + renders
// the layered architecture diagram for a given job.
//
// Drop-in replacement for the Mermaid diagram on the job detail page
// when artifact_type === 'architecture_diagram'.
// =============================================================================

import React from 'react';
import { useDiagram } from '../hooks/useDiagram';
import ArchitectureDiagram from './ArchitectureDiagram';
import { describeTruncation } from '../truncation';

interface ArchitectureDiagramPanelProps {
  jobId: string;
}

export default function ArchitectureDiagramPanel({ jobId }: ArchitectureDiagramPanelProps) {
  const {
    data,
    isLoading,
    error,
    drillToModule,
    drillToClass,
    goToSystem,
    goToModule,
  } = useDiagram(jobId);

  if (isLoading && !data) {
    return (
      <div style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        height: 400,
        color: 'var(--text-muted)',
        fontSize: 14,
        fontFamily: 'Inter, system-ui, sans-serif',
      }}>
        <div style={{ textAlign: 'center' }}>
          <div style={{
            width: 32,
            height: 32,
            border: '3px solid rgba(255,255,255,0.14)',
            borderTopColor: 'var(--primary)',
            borderRadius: '50%',
            animation: 'spin 0.8s linear infinite',
            margin: '0 auto 12px',
          }} />
          Loading architecture diagram...
        </div>
        <style>{`@keyframes spin { to { transform: rotate(360deg); } }`}</style>
      </div>
    );
  }

  if (error) {
    return (
      <div style={{
        padding: 24,
        color: '#991B1B',
        background: 'rgba(248,113,113,0.14)',
        borderRadius: 8,
        fontSize: 13,
        fontFamily: 'Inter, system-ui, sans-serif',
      }}>
        <strong>Failed to load diagram:</strong> {error}
      </div>
    );
  }

  if (!data || data.nodes.length === 0) {
    return (
      <div style={{
        padding: 24,
        color: 'var(--text-muted)',
        fontSize: 13,
        fontFamily: 'Inter, system-ui, sans-serif',
        textAlign: 'center',
      }}>
        No architecture data available for this job yet.
      </div>
    );
  }

  return (
    <>
    {(() => {
      const notice = describeTruncation(data);
      return notice && (notice.text || notice.excluded) ? (
        <p data-testid="diagram-truncation" role="status">
          {notice.text} {notice.excluded}
        </p>
      ) : null;
    })()}
    {data.level === 'system' && (
      <div>
        <p>Layer labels and color cues are inferred from repository structure; hover a module to see the rule that placed it.</p>
        <label>
          Browse modules{' '}
          <select value="" onChange={event => drillToModule(event.target.value)}>
            <option value="" disabled>Choose a module</option>
            {data.drilldownTargets.filter(target => target.type === 'module').map(target => (
              <option key={target.id} value={target.label}>{target.label}</option>
            ))}
          </select>
        </label>
      </div>
    )}
    <div style={{
      width: '100%',
      height: 'clamp(400px, 65vh, 600px)',
      border: '1px solid rgba(255,255,255,0.13)',
      borderRadius: 12,
      overflow: 'hidden',
      background: 'rgba(255,255,255,0.04)',
      backdropFilter: 'blur(24px) saturate(150%)',
      WebkitBackdropFilter: 'blur(24px) saturate(150%)',
    }}>
      <ArchitectureDiagram
        data={data}
        onDrillModule={drillToModule}
        onDrillClass={drillToClass}
        onGoSystem={goToSystem}
        onGoModule={goToModule}
      />
    </div>
    </>
  );
}
