import { FormEvent, useMemo, useState } from 'react';
import { ConfirmationResponse } from '../types';
import { formatDateTime, formatInr, toInrNumber } from '../utils';

interface OrderConfirmModalProps {
  confirmation: ConfirmationResponse;
  busy: boolean;
  error: string | null;
  onClose: () => void;
  onPlace: (acknowledgedTotalInr: string | null) => void;
}

export function OrderConfirmModal({ confirmation, busy, error, onClose, onPlace }: OrderConfirmModalProps) {
  const [primaryConfirmed, setPrimaryConfirmed] = useState(false);
  const [highValueConfirmed, setHighValueConfirmed] = useState(false);
  const [acknowledgedTotal, setAcknowledgedTotal] = useState('');

  const exactTotal = useMemo(() => toInrNumber(confirmation.total_inr).toFixed(2), [confirmation.total_inr]);
  const totalMatches = acknowledgedTotal.trim() === exactTotal;
  const canPlace = confirmation.requires_high_value_confirm
    ? primaryConfirmed && highValueConfirmed && totalMatches
    : primaryConfirmed;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!canPlace || busy) return;
    onPlace(confirmation.requires_high_value_confirm ? acknowledgedTotal.trim() : null);
  };

  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && !busy && onClose()}>
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="confirm-order-title">
        <div className="modal-header">
          <div>
            <h2 id="confirm-order-title">Confirm your order</h2>
            <p className="muted">
              {confirmation.restaurant_name} · expires {formatDateTime(confirmation.expires_at)}
            </p>
          </div>
          <button type="button" className="icon-button" onClick={onClose} disabled={busy} aria-label="Close">
            ×
          </button>
        </div>

        <form onSubmit={submit}>
          <div className="confirmation-items">
            {confirmation.items.map((item) => (
              <div key={item.dish_id} className="confirmation-item">
                <span>
                  {item.quantity} × {item.dish_name}
                </span>
                <strong>{formatInr(item.line_total_inr)}</strong>
              </div>
            ))}
          </div>

          <div className="totals">
            <div><span>Subtotal</span><span>{formatInr(confirmation.subtotal_inr)}</span></div>
            <div><span>Tax</span><span>{formatInr(confirmation.tax_inr)}</span></div>
            <div><span>Delivery fee</span><span>{formatInr(confirmation.delivery_fee_inr)}</span></div>
            <div className="total-row"><span>Total</span><strong>{formatInr(confirmation.total_inr)}</strong></div>
          </div>

          {confirmation.requires_high_value_confirm && (
            <div className="high-value-warning" role="note">
              <strong>High-value order confirmation required</strong>
              <p>
                This order is above the ₹2,000 threshold. Please confirm the order and type the exact total{' '}
                <strong>{formatInr(confirmation.total_inr)}</strong> to continue.
              </p>
            </div>
          )}

          <label className="confirm-check">
            <input
              type="checkbox"
              checked={primaryConfirmed}
              onChange={(event) => setPrimaryConfirmed(event.target.checked)}
              disabled={busy}
            />
            <span>I have reviewed the items and authorise Twiggy to place this order.</span>
          </label>

          {confirmation.requires_high_value_confirm && (
            <div className="high-value-fields">
              <label className="field">
                <span>Type the exact total to confirm</span>
                <input
                  value={acknowledgedTotal}
                  onChange={(event) => setAcknowledgedTotal(event.target.value)}
                  placeholder={exactTotal}
                  inputMode="decimal"
                  autoComplete="off"
                  disabled={busy}
                />
                {acknowledgedTotal && !totalMatches && <small>Enter exactly {exactTotal}.</small>}
              </label>
              <label className="confirm-check">
                <input
                  type="checkbox"
                  checked={highValueConfirmed}
                  onChange={(event) => setHighValueConfirmed(event.target.checked)}
                  disabled={busy || !totalMatches}
                />
                <span>I understand this order exceeds ₹2,000 and approve the exact total shown above.</span>
              </label>
            </div>
          )}

          {error && <div className="form-error" role="alert">{error}</div>}

          <div className="modal-actions">
            <button type="button" className="button secondary" onClick={onClose} disabled={busy}>
              Cancel
            </button>
            <button type="submit" className="button primary" disabled={!canPlace || busy}>
              {busy ? 'Placing order…' : 'Place order'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
