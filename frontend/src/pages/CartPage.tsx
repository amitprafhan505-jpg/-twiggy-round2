import { useMemo, useState } from 'react';
import { api } from '../api/client';
import { OrderConfirmModal } from '../components/OrderConfirmModal';
import { EmptyState, ErrorState, Spinner } from '../components/ui';
import { useAuth } from '../state/AuthContext';
import { useCart } from '../state/CartContext';
import { ApiError, ConfirmationResponse, OrderResponse } from '../types';
import { dietLabel, formatDateTime, formatInr } from '../utils';

interface CartPageProps {
  onViewOrders: () => void;
}

export function CartPage({ onViewOrders }: CartPageProps) {
  const { token, user, handleUnauthorized } = useAuth();
  const { cart, loading, error, refreshCart, updateQuantity, removeItem, clearCart } = useCart();
  const [preview, setPreview] = useState<ConfirmationResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [placing, setPlacing] = useState(false);
  const [placeError, setPlaceError] = useState<string | null>(null);
  const [placedOrder, setPlacedOrder] = useState<OrderResponse | null>(null);
  const [deliveryAddress, setDeliveryAddress] = useState(user?.profile.address || '');

  const itemCount = cart?.item_count || 0;
  const canCheckout = Boolean(cart && cart.items.length > 0 && cart.restaurant_is_open !== false);

  const startPreview = async () => {
    if (!token || !canCheckout) return;
    setPreviewLoading(true);
    setPreviewError(null);
    setPlacedOrder(null);
    try {
      setPreview(await api.previewOrder(token));
    } catch (err) {
      if (err instanceof ApiError && (err.status === 401 || err.code === 'AUTH_REQUIRED' || err.code === 'TOKEN_REVOKED')) {
        handleUnauthorized();
      }
      setPreviewError(err instanceof Error ? err.message : 'Unable to preview this order.');
    } finally {
      setPreviewLoading(false);
    }
  };

  const placeOrder = async (acknowledgedTotalInr: string | null) => {
    if (!token || !preview) return;
    setPlacing(true);
    setPlaceError(null);
    try {
      let confirmation = preview;
      if (confirmation.status === 'pending' || confirmation.status === 'primary_confirmed' || confirmation.status === 'ready') {
        if (confirmation.status === 'pending') {
          confirmation = await api.confirmOrder(token, confirmation.confirmation_id, true);
        }
        if (confirmation.requires_high_value_confirm && confirmation.status === 'primary_confirmed') {
          if (!acknowledgedTotalInr) throw new ApiError(422, 'HIGH_VALUE_CONFIRMATION_REQUIRED', 'Exact total acknowledgement is required.');
          confirmation = await api.confirmHighValueOrder(token, confirmation.confirmation_id, acknowledgedTotalInr, true);
        }
      }
      if (confirmation.status !== 'ready') {
        throw new ApiError(409, 'CONFIRMATION_NOT_READY', 'The order confirmation is not ready to be placed.');
      }
      const order = await api.placeOrder(
        token,
        confirmation.confirmation_id,
        `web-${confirmation.confirmation_id}`,
        deliveryAddress || user?.profile.address || null,
      );
      setPlacedOrder(order);
      setPreview(null);
      await refreshCart();
    } catch (err) {
      setPlaceError(err instanceof Error ? err.message : 'Unable to place the order.');
    } finally {
      setPlacing(false);
    }
  };

  const totals = useMemo(() => {
    if (!cart) return null;
    return {
      subtotal: formatInr(cart.subtotal_inr),
      tax: formatInr(cart.tax_inr),
      delivery: formatInr(cart.delivery_fee_inr),
      total: formatInr(cart.total_inr),
    };
  }, [cart]);

  if (loading && !cart) return <Spinner label="Loading cart…" />;
  if (error && !cart) return <ErrorState error={error} onRetry={() => void refreshCart()} />;

  return (
    <div className="page-grid cart-page">
      <section className="results-panel">
        <div className="page-header">
          <div>
            <h1>Your cart</h1>
            <p className="muted">{cart?.restaurant_name ? `From ${cart.restaurant_name}` : 'Add dishes from a restaurant menu to begin.'}</p>
          </div>
          {cart && cart.items.length > 0 && (
            <button type="button" className="button secondary" onClick={() => void clearCart()}>Clear cart</button>
          )}
        </div>

        {placedOrder && (
          <div className="success-banner" role="status">
            <strong>Order placed successfully.</strong>
            <span>
              {placedOrder.order_number} · {formatInr(placedOrder.total_inr)} · placed {formatDateTime(placedOrder.placed_at)}
            </span>
            <button type="button" className="button primary" onClick={onViewOrders}>View orders</button>
          </div>
        )}

        {!cart || cart.items.length === 0 ? (
          <EmptyState title="Your cart is empty">
            Browse restaurants or ask the assistant to build your order.
          </EmptyState>
        ) : (
          <div className="cart-layout">
            <div className="cart-items">
              {cart.items.map((item) => (
                <article key={item.dish_id} className="cart-item">
                  <div>
                    <h3>{item.dish_name}</h3>
                    <p className="muted">
                      {dietLabel(item.diet_type)}
                      {item.is_jain ? ' · Jain' : ''}
                      {item.allergens.length ? ` · Contains ${item.allergens.join(', ')}` : ''}
                    </p>
                    {!item.available && <p className="unavailable-reason">This dish is no longer available.</p>}
                  </div>
                  <div className="cart-item-controls">
                    <div className="quantity-control">
                      <button type="button" aria-label="Decrease quantity" onClick={() => void updateQuantity(item.dish_id, Math.max(0, item.quantity - 1))}>−</button>
                      <span>{item.quantity}</span>
                      <button type="button" aria-label="Increase quantity" onClick={() => void updateQuantity(item.dish_id, Math.min(50, item.quantity + 1))}>+</button>
                    </div>
                    <div className="cart-item-price">
                      <strong>{formatInr(item.line_total_inr)}</strong>
                      <small>{formatInr(item.unit_price_inr)} each</small>
                    </div>
                    <button type="button" className="button ghost danger" onClick={() => void removeItem(item.dish_id)}>Remove</button>
                  </div>
                </article>
              ))}
            </div>

            <aside className="cart-summary">
              <h2>Order summary</h2>
              {cart.restaurant_name && <p className="muted">{cart.restaurant_name}{cart.restaurant_is_open === false ? ' · closed' : ''}</p>}
              {cart.eta && <p className="muted">Estimated delivery: {cart.eta.estimated_total_minutes} min</p>}
              <div className="totals">
                <div><span>Items ({itemCount})</span><span>{totals?.subtotal}</span></div>
                <div><span>Tax</span><span>{totals?.tax}</span></div>
                <div><span>Delivery fee</span><span>{totals?.delivery}</span></div>
                <div className="total-row"><span>Total</span><strong>{totals?.total}</strong></div>
              </div>
              {!cart.within_user_budget && <p className="unavailable-reason">This cart is above your profile budget.</p>}
              {cart.requires_high_value_confirm && <p className="unavailable-reason">This order requires an additional high-value confirmation above ₹2,000.</p>}
              <label className="field">
                <span>Delivery address</span>
                <input value={deliveryAddress} onChange={(event) => setDeliveryAddress(event.target.value)} placeholder="Optional delivery address" maxLength={255} />
              </label>
              {previewError && <div className="form-error" role="alert">{previewError}</div>}
              <button type="button" className="button primary large" disabled={!canCheckout || previewLoading} onClick={() => void startPreview()}>
                {previewLoading ? 'Preparing preview…' : 'Review order'}
              </button>
            </aside>
          </div>
        )}
      </section>

      {preview && (
        <OrderConfirmModal
          confirmation={preview}
          busy={placing}
          error={placeError}
          onClose={() => {
            if (!placing) {
              setPreview(null);
              setPlaceError(null);
            }
          }}
          onPlace={(acknowledged) => void placeOrder(acknowledged)}
        />
      )}
    </div>
  );
}
