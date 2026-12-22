import { ReactNode } from 'react';
import { ApiError } from '../types';

export function Badge({ children, tone = 'neutral' }: { children: ReactNode; tone?: 'neutral' | 'success' | 'warning' | 'danger' | 'info' }) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}

export function Spinner({ label = 'Loading…' }: { label?: string }) {
  return (
    <div className="state-box" role="status" aria-live="polite">
      <div className="spinner" aria-hidden="true" />
      <span>{label}</span>
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const message = error instanceof ApiError ? error.message : error instanceof Error ? error.message : 'Something went wrong.';
  const code = error instanceof ApiError ? error.code : '';
  return (
    <div className="state-box state-error" role="alert">
      <strong>We could not complete that request.</strong>
      <p>{message}</p>
      {code && <small>Error code: {code}</small>}
      {onRetry && (
        <button type="button" className="button secondary" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="state-box state-empty">
      <strong>{title}</strong>
      {children && <p>{children}</p>}
    </div>
  );
}

export function MerchantDescription({ text, compact = false }: { text: string; compact?: boolean }) {
  if (!text.trim()) return null;
  return (
    <div className={`merchant-description${compact ? ' compact' : ''}`}>
      <span className="merchant-label">Merchant description · untrusted data</span>
      <p>{text}</p>
    </div>
  );
}
