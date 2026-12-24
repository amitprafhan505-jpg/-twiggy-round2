import { FormEvent, useEffect, useMemo, useRef, useState } from 'react';
import { McpClient } from '../api/mcpClient';
import { normalizeCart } from '../agent/normalize';
import { AgentMessage, AgentMessageData, AgentState, initialAgentState } from '../agent/orderingAgent';
import { createAgentProvider } from '../agent/openaiProvider';
import { Badge, Spinner } from '../components/ui';
import { useAuth } from '../state/AuthContext';
import { CartResponse, MenuDish, OrderResponse } from '../types';
import { formatInr } from '../utils';

interface AssistantPageProps {
  onOpenRestaurant: (restaurantId: number) => void;
  onGoToCart: () => void;
  onGoToOrders: () => void;
}

function welcomeMessage(): AgentMessage {
  return {
    id: 'welcome',
    role: 'agent',
    text: 'Hi! I can find restaurants, open menus, add safe dishes, preview orders, track orders, and cancel eligible orders. What would you like to eat?',
    createdAt: Date.now(),
  };
}

function AgentDataView({
  data,
  onOpenRestaurant,
  onGoToCart,
  onGoToOrders,
  onAddDish,
}: {
  data: AgentMessageData;
  onOpenRestaurant: (id: number) => void;
  onGoToCart: () => void;
  onGoToOrders: () => void;
  onAddDish: (dish: MenuDish) => void;
}) {
  if (data.type === 'restaurants') {
    return (
      <div className="agent-data-grid">
        {data.items.map((restaurant) => (
          <div key={restaurant.id} className="agent-restaurant-card">
            <div>
              <strong>{restaurant.name}</strong>
              <span className="muted">{restaurant.city} · ★{restaurant.rating.toFixed(1)} · {restaurant.eta.estimated_total_minutes} min</span>
              <span className={restaurant.is_open ? 'status-open' : 'status-closed'}>{restaurant.is_open ? 'Open' : 'Closed'}</span>
            </div>
            <button type="button" className="button secondary" disabled={!restaurant.is_open} onClick={() => onOpenRestaurant(restaurant.id)}>
              View menu
            </button>
          </div>
        ))}
      </div>
    );
  }

  if (data.type === 'menu') {
    return (
      <div className="agent-data-list">
        <strong>{data.restaurant.name}</strong>
        {data.items.map((dish) => (
          <div key={dish.id} className="agent-dish-row">
            <div>
              <span>{dish.name}</span>
              <small className="muted">{formatInr(dish.price_inr)} · {dish.eta.estimated_total_minutes} min{dish.available ? '' : ' · unavailable'}</small>
            </div>
            <button type="button" className="button secondary" disabled={!dish.orderable || !dish.available} onClick={() => onAddDish(dish)}>
              Add
            </button>
          </div>
        ))}
      </div>
    );
  }

  if (data.type === 'cart') {
    return <CartPreview cart={data.cart} onGoToCart={onGoToCart} />;
  }

  if (data.type === 'confirmation') {
    const confirmation = data.confirmation;
    return (
      <div className="agent-confirmation">
        <strong>{confirmation.restaurant_name}</strong>
        <div className="confirmation-items compact">
          {confirmation.items.map((item) => (
            <div key={item.dish_id} className="confirmation-item">
              <span>{item.quantity} × {item.dish_name}</span>
              <span>{formatInr(item.line_total_inr)}</span>
            </div>
          ))}
        </div>
        <div className="totals compact">
          <div className="total-row"><span>Total</span><strong>{formatInr(confirmation.total_inr)}</strong></div>
        </div>
        {confirmation.requires_high_value_confirm && <Badge tone="warning">High-value confirmation required</Badge>}
      </div>
    );
  }

  if (data.type === 'order') {
    return <OrderPreview order={data.order} onGoToOrders={onGoToOrders} />;
  }

  if (data.type === 'orders') {
    return (
      <div className="agent-data-list">
        {data.orders.map((order) => <OrderPreview key={order.id} order={order} onGoToOrders={onGoToOrders} compact />)}
      </div>
    );
  }

  return null;
}

function CartPreview({ cart, onGoToCart }: { cart: CartResponse; onGoToCart: () => void }) {
  return (
    <div className="agent-cart-preview">
      <strong>{cart.restaurant_name || 'Cart'}</strong>
      {cart.items.length === 0 ? <p className="muted">Your cart is empty.</p> : (
        <div className="confirmation-items compact">
          {cart.items.map((item) => (
            <div key={item.dish_id} className="confirmation-item">
              <span>{item.quantity} × {item.dish_name}</span>
              <span>{formatInr(item.line_total_inr)}</span>
            </div>
          ))}
        </div>
      )}
      {cart.items.length > 0 && <div className="total-row"><span>Total</span><strong>{formatInr(cart.total_inr)}</strong></div>}
      <button type="button" className="button secondary" onClick={onGoToCart}>Open cart</button>
    </div>
  );
}

function OrderPreview({ order, onGoToOrders, compact = false }: { order: OrderResponse; onGoToOrders: () => void; compact?: boolean }) {
  return (
    <div className="agent-order-preview">
      <div className="order-card-side">
        <strong>{order.order_number}</strong>
        <Badge tone={order.status === 'delivered' ? 'success' : order.status === 'cancelled' ? 'danger' : 'info'}>{order.status.replace(/_/g, ' ')}</Badge>
      </div>
      <p className="muted">{order.restaurant_name} · {formatInr(order.total_inr)}{compact ? '' : ` · ETA ${order.eta.estimated_total_minutes} min`}</p>
      {!compact && <button type="button" className="button secondary" onClick={onGoToOrders}>View orders</button>}
    </div>
  );
}

export function AssistantPage({ onOpenRestaurant, onGoToCart, onGoToOrders }: AssistantPageProps) {
  const { token, user } = useAuth();
  const [messages, setMessages] = useState<AgentMessage[]>([welcomeMessage()]);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [agentState, setAgentState] = useState<AgentState>(initialAgentState);
  const agentStateRef = useRef(agentState);
  const mcp = useMemo(() => (token ? new McpClient(token) : null), [token]);
  const agentProvider = useMemo(() => createAgentProvider(), []);

  useEffect(() => {
    agentStateRef.current = agentState;
  }, [agentState]);

  const appendAgentResult = (result: { state: AgentState; message: AgentMessage }) => {
    agentStateRef.current = result.state;
    setAgentState(result.state);
    setMessages((current) => [...current, result.message]);
  };

  const send = async (textValue: string) => {
    const trimmed = textValue.trim();
    if (!trimmed || busy || !mcp || !user) return;
    setBusy(true);
    setInput('');
    const userMessage: AgentMessage = {
      id: `${Date.now()}-user`,
      role: 'user',
      text: trimmed,
      createdAt: Date.now(),
    };
    setMessages((current) => [...current, userMessage]);
    try {
      const pending = agentStateRef.current.pendingConfirmation;
      const result = await agentProvider.handleTurn({
        state: agentStateRef.current,
        input: trimmed,
        mcp,
        profile: user,
        token: token ?? undefined,
        history: messages.map((item) => ({ role: item.role, text: item.text })),
        pendingConfirmation: pending
          ? {
              confirmation_id: pending.confirmation_id,
              total_inr: String(pending.total_inr),
              requires_high_value_confirm: pending.requires_high_value_confirm,
            }
          : null,
      });
      appendAgentResult(result);
    } catch (error) {
      appendAgentResult({
        state: agentStateRef.current,
        message: {
          id: `${Date.now()}-error`,
          role: 'agent',
          text: `The assistant could not complete that request: ${error instanceof Error ? error.message : String(error)}`,
          createdAt: Date.now(),
        },
      });
    } finally {
      setBusy(false);
    }
  };

  const addDishThroughMcp = async (dish: MenuDish) => {
    if (!mcp || busy) return;
    setBusy(true);
    try {
      const raw = await mcp.callTool('add_to_cart', { dish_id: dish.id, quantity: 1, replace_cart_if_different_restaurant: false });
      const cart: CartResponse = normalizeCart(raw);
      appendAgentResult({
        state: { ...agentStateRef.current, cart },
        message: {
          id: `${Date.now()}-added`,
          role: 'agent',
          text: `Added ${dish.name} to your cart. ${cart.items.length} item${cart.items.length === 1 ? '' : 's'}, total ${formatInr(cart.total_inr)}.`,
          data: { type: 'cart', cart },
          createdAt: Date.now(),
        },
      });
    } catch (error) {
      appendAgentResult({
        state: agentStateRef.current,
        message: {
          id: `${Date.now()}-add-error`,
          role: 'agent',
          text: `I could not add ${dish.name}: ${error instanceof Error ? error.message : String(error)}`,
          createdAt: Date.now(),
        },
      });
    } finally {
      setBusy(false);
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void send(input);
  };

  return (
    <div className="assistant-page">
      <div className="chat-shell">
        <div className="chat-header">
          <div>
            <h1>Twiggy assistant</h1>
            <p className="muted">Natural-language ordering backed by the authenticated MCP tools.</p>
          </div>
          <Badge tone="info">MCP connected</Badge>
        </div>

        <div className="quick-actions" aria-label="Assistant shortcuts">
          <button type="button" className="chip" onClick={() => void send('Find restaurants near me')} disabled={busy}>Find restaurants</button>
          <button type="button" className="chip" onClick={() => void send('Show my cart')} disabled={busy}>View cart</button>
          <button type="button" className="chip" onClick={() => void send('Checkout')} disabled={busy}>Checkout</button>
          <button type="button" className="chip" onClick={() => void send('Track my order')} disabled={busy}>Track order</button>
        </div>

        <div className="chat-messages" aria-live="polite">
          {messages.map((item) => (
            <div key={item.id} className={`chat-message ${item.role}`}>
              <div className="chat-bubble">
                <p>{item.text}</p>
                {item.data && (
                  <AgentDataView
                    data={item.data}
                    onOpenRestaurant={onOpenRestaurant}
                    onGoToCart={onGoToCart}
                    onGoToOrders={onGoToOrders}
                    onAddDish={(dish) => void addDishThroughMcp(dish)}
                  />
                )}
              </div>
            </div>
          ))}
          {busy && (
            <div className="chat-message agent">
              <div className="chat-bubble"><Spinner label="Contacting MCP tools…" /></div>
            </div>
          )}
        </div>

        <form className="chat-input" onSubmit={submit}>
          <input
            value={input}
            onChange={(event) => setInput(event.target.value)}
            placeholder='Try "find veg restaurants in Kolkata", "add 2 dosa", or "track my order"'
            disabled={busy}
            maxLength={500}
          />
          <button type="submit" className="button primary" disabled={busy || !input.trim()}>
            Send
          </button>
        </form>
      </div>
    </div>
  );
}
