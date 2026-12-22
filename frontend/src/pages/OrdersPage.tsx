import { useCallback, useEffect, useState } from 'react';
import { api } from '../api/client';
import { Badge, EmptyState, ErrorState, Spinner } from '../components/ui';
import { useAuth } from '../state/AuthContext';
import { ApiError, OrderResponse, OrderStatus } from '../types';
import { formatDateTime, formatInr } from '../utils';

function statusTone(status: OrderStatus): 'success' | 'info' | 'warning' | 'danger' | 'neutral' {
  if (status === 'delivered') return 'success';
  if (status === 'cancelled') return 'danger';
  if (status === 'out_for_delivery') return 'info';
  if (status === 'preparing') return 'warning';
  return 'neutral';
}

export function OrdersPage() {
  const { token, handleUnauthorized } = useAuth();
  const [orders, setOrders] = useState<OrderResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [cancellingId, setCancellingId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      const response = await api.listOrders(token, 1, 50);
      setOrders(response.items);
    } catch (err) {
      if (err instanceof ApiError && (err.status === 401 || err.code === 'AUTH_REQUIRED' || err.code === 'TOKEN_REVOKED')) {
        handleUnauthorized();
      }
      setError(err);
    } finally {
      setLoading(false);
    }
  }, [token, handleUnauthorized]);

  useEffect(() => {
    void load();
  }, [load]);

  const cancelOrder = async (order: OrderResponse) => {
    if (!token) return;
    setActionError(null);
    try {
      const updated = await api.cancelOrder(token, order.id);
      setOrders((current) => current.map((item) => (item.id === updated.id ? updated : item)));
      setCancellingId(null);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Unable to cancel that order.');
      setCancellingId(null);
    }
  };

  if (loading) return <Spinner label="Loading orders…" />;
  if (error) return <ErrorState error={error} onRetry={() => void load()} />;

  return (
    <div className="page-grid orders-page">
      <section className="results-panel">
        <div className="page-header">
          <div>
            <h1>Order history</h1>
            <p className="muted">Track placement, preparation, delivery, and cancellation status.</p>
          </div>
          <button type="button" className="button secondary" onClick={() => void load()}>Refresh</button>
        </div>
        {actionError && <div className="form-error" role="alert">{actionError}</div>}
        {orders.length === 0 ? (
          <EmptyState title="No orders yet">Place your first order from the cart or assistant.</EmptyState>
        ) : (
          <div className="order-list">
            {orders.map((order) => (
              <article key={order.id} className="order-card">
                <div className="order-card-header">
                  <div>
                    <h2>{order.order_number}</h2>
                    <p className="muted">{order.restaurant_name} · {formatDateTime(order.placed_at)}</p>
                  </div>
                  <div className="order-card-side">
                    <Badge tone={statusTone(order.status)}>{order.status.replace(/_/g, ' ')}</Badge>
                    <strong>{formatInr(order.total_inr)}</strong>
                  </div>
                </div>
                <button type="button" className="text-button" onClick={() => setExpandedId(expandedId === order.id ? null : order.id)}>
                  {expandedId === order.id ? 'Hide details' : 'View details'}
                </button>
                {expandedId === order.id && (
                  <div className="order-details">
                    <p><strong>Delivery address:</strong> {order.delivery_address || 'Not provided'}</p>
                    <p><strong>ETA:</strong> {order.eta.estimated_total_minutes} minutes</p>
                    <div className="confirmation-items">
                      {order.items.map((item) => (
                        <div key={item.dish_id} className="confirmation-item">
                          <span>{item.quantity} × {item.dish_name}</span>
                          <span>{formatInr(item.line_total_inr)}</span>
                        </div>
                      ))}
                    </div>
                    <div className="totals compact">
                      <div><span>Subtotal</span><span>{formatInr(order.subtotal_inr)}</span></div>
                      <div><span>Tax</span><span>{formatInr(order.tax_inr)}</span></div>
                      <div><span>Delivery fee</span><span>{formatInr(order.delivery_fee_inr)}</span></div>
                      <div className="total-row"><span>Total</span><strong>{formatInr(order.total_inr)}</strong></div>
                    </div>
                  </div>
                )}
                {order.status === 'placed' && cancellingId !== order.id && (
                  <button type="button" className="button secondary danger" onClick={() => setCancellingId(order.id)}>
                    Cancel order
                  </button>
                )}
                {order.status === 'placed' && cancellingId === order.id && (
                  <div className="inline-warning">
                    <span>Cancel {order.order_number}? This cannot be undone.</span>
                    <div className="inline-actions">
                      <button type="button" className="button secondary" onClick={() => setCancellingId(null)}>Keep order</button>
                      <button type="button" className="button primary danger" onClick={() => void cancelOrder(order)}>Confirm cancellation</button>
                    </div>
                  </div>
                )}
                {order.status !== 'placed' && <p className="muted small">Cancellation is only available while the order is placed.</p>}
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
