import { McpClient } from '../api/mcpClient';
import { CartResponse, ConfirmationResponse, MenuDish, OrderResponse, RestaurantSummary, UserMe } from '../types';
import { formatInr } from '../utils';
import {
  normalizeCart,
  normalizeConfirmation,
  normalizeMenu,
  normalizeOrder,
  normalizeOrderList,
  normalizeRestaurantList,
} from './normalize';
import { parseAgentIntent, ParsedIntent } from './parser';

export type AgentAwaiting =
  | 'choose_restaurant'
  | 'choose_dish'
  | 'confirm_order'
  | 'high_value_total'
  | 'cancel_order'
  | 'replace_cart'
  | 'delivery_address'
  | null;

export interface PendingDishRequest {
  dishQuery: string;
  quantity: number;
  restaurantQuery?: string;
}

export interface AgentState {
  lastRestaurants: RestaurantSummary[];
  lastMenu: { restaurant: RestaurantSummary; items: MenuDish[] } | null;
  cart: CartResponse | null;
  pendingConfirmation: ConfirmationResponse | null;
  lastOrderId: string | null;
  awaiting: AgentAwaiting;
  pendingDish?: PendingDishRequest | null;
  pendingDishCandidates?: MenuDish[] | null;
  pendingMenuRestaurantQuery?: string | null;
  pendingAdd?: { dishId: number; quantity: number } | null;
  pendingOrderId?: string | null;
  pendingDeliveryAddress?: string | null;
}

export type AgentMessageData =
  | { type: 'restaurants'; items: RestaurantSummary[] }
  | { type: 'menu'; restaurant: RestaurantSummary; items: MenuDish[] }
  | { type: 'cart'; cart: CartResponse }
  | { type: 'confirmation'; confirmation: ConfirmationResponse }
  | { type: 'order'; order: OrderResponse }
  | { type: 'orders'; orders: OrderResponse[] }
  | { type: 'text'; text: string };

export interface AgentMessage {
  id: string;
  role: 'user' | 'agent';
  text: string;
  data?: AgentMessageData;
  createdAt: number;
}

export interface AgentResult {
  state: AgentState;
  message: AgentMessage;
}

export const initialAgentState: AgentState = {
  lastRestaurants: [],
  lastMenu: null,
  cart: null,
  pendingConfirmation: null,
  lastOrderId: null,
  awaiting: null,
  pendingDish: null,
  pendingDishCandidates: null,
  pendingMenuRestaurantQuery: null,
  pendingAdd: null,
  pendingOrderId: null,
  pendingDeliveryAddress: null,
};

function message(textValue: string, data?: AgentMessageData): AgentMessage {
  return {
    id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    role: 'agent',
    text: textValue,
    data,
    createdAt: Date.now(),
  };
}

function result(state: AgentState, textValue: string, data?: AgentMessageData): AgentResult {
  return { state, message: message(textValue, data) };
}

function norm(value: string): string {
  return value.toLowerCase().replace(/[^a-z0-9\s]/g, ' ').replace(/\s+/g, ' ').trim();
}

function selectIndex(textValue: string): number | null {
  const normalized = norm(textValue);
  const ordinal = normalized.match(/\b(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|sixth|6th|seventh|7th|eighth|8th|ninth|9th|tenth|10th)\b/);
  if (ordinal) {
    const map: Record<string, number> = {
      first: 1, '1st': 1, second: 2, '2nd': 2, third: 3, '3rd': 3, fourth: 4, '4th': 4,
      fifth: 5, '5th': 5, sixth: 6, '6th': 6, seventh: 7, '7th': 7, eighth: 8, '8th': 8,
      ninth: 9, '9th': 9, tenth: 10, '10th': 10,
    };
    return map[ordinal[1]] ?? null;
  }
  const digit = normalized.match(/\b(\d{1,2})\b/);
  return digit ? Number.parseInt(digit[1], 10) : null;
}

function pickByIndexOrName<T>(items: T[], textValue: string, name: (item: T) => string): T | null {
  const index = selectIndex(textValue);
  if (index !== null && index >= 1 && index <= items.length) return items[index - 1];
  const normalized = norm(textValue);
  const exact = items.find((item) => norm(name(item)) === normalized);
  if (exact) return exact;
  const partial = items.filter((item) => {
    const candidate = norm(name(item));
    return candidate && (candidate.includes(normalized) || normalized.includes(candidate));
  });
  return partial.length === 1 ? partial[0] : null;
}

function dishScore(dish: MenuDish, query: string): number {
  const name = norm(dish.name);
  const q = norm(query);
  if (!q) return 0;
  if (name === q) return 100;
  if (name.includes(q)) return 60 + q.length;
  if (q.includes(name)) return 40;
  const tokens = q.split(' ').filter((token) => token.length > 2);
  return tokens.filter((token) => name.includes(token)).length * 10;
}

function bestDish(items: MenuDish[], query: string): MenuDish | null {
  const scored = items
    .map((dish) => ({ dish, score: dishScore(dish, query) }))
    .filter((entry) => entry.score > 0)
    .sort((a, b) => b.score - a.score || b.dish.rating - a.dish.rating);
  if (!scored.length) return null;
  const best = scored[0];
  const tied = scored.filter((entry) => entry.score === best.score);
  return tied.length === 1 ? best.dish : null;
}

function orderableDishes(items: MenuDish[]): MenuDish[] {
  return items.filter((dish) => dish.orderable && dish.available);
}

function cartSummary(cart: CartResponse): string {
  if (!cart.items.length) return 'Your cart is empty.';
  const lines = cart.items.map((item) => `${item.quantity} × ${item.dish_name}`).join(', ');
  return `${lines}. Total ${formatInr(cart.total_inr)} from ${cart.restaurant_name || 'your selected restaurant'}.`;
}

function confirmationSummary(confirmation: ConfirmationResponse): string {
  const itemCount = confirmation.items.reduce((sum, item) => sum + item.quantity, 0);
  const lines = confirmation.items.map((item) => `${item.quantity} × ${item.dish_name}`).join(', ');
  const highValue = confirmation.requires_high_value_confirm
    ? ` Because this is above ₹2,000, after you reply YES I will ask you to type the exact total ${formatInr(confirmation.total_inr)} for the second approval.`
    : '';
  return `Order preview from ${confirmation.restaurant_name}: ${lines}. ${itemCount} item${itemCount === 1 ? '' : 's'}, total ${formatInr(confirmation.total_inr)}.${highValue} Reply YES to place it, or NO to cancel.`;
}

function orderSummary(order: OrderResponse): string {
  return `${order.order_number} is ${order.status.replace(/_/g, ' ')} at ${order.restaurant_name}. Total ${formatInr(order.total_inr)}. ETA ${order.eta?.estimated_total_minutes ?? 'unknown'} minutes.`;
}

async function callSearch(
  mcp: McpClient,
  intent: ParsedIntent,
  profile: UserMe,
  overrides: Record<string, unknown> = {},
): Promise<{ items: RestaurantSummary[]; total: number }> {
  const result = await mcp.callTool('search_restaurants', {
    city: intent.city || profile.profile.city,
    cuisine: intent.cuisine,
    query: intent.query,
    veg_only: intent.vegOnly,
    jain_only: intent.jainOnly,
    exclude_allergens: intent.excludeAllergens,
    max_dish_price_inr: intent.maxDishPriceInr,
    min_rating: intent.minRating,
    max_prep_time_minutes: intent.maxPrepTimeMinutes,
    include_closed: false,
    sort: intent.sort || 'rating',
    page: 1,
    page_size: 8,
    ...overrides,
  });
  return normalizeRestaurantList(result);
}

async function callMenu(
  mcp: McpClient,
  restaurantId: number,
  intent: ParsedIntent,
  _profile: UserMe,
  overrides: Record<string, unknown> = {},
) {
  const result = await mcp.callTool('get_menu', {
    restaurant_id: restaurantId,
    cuisine: intent.cuisine,
    query: intent.query,
    max_price_inr: intent.maxPriceInr ?? intent.maxDishPriceInr,
    max_spice: intent.maxSpice,
    within_budget_only: intent.withinBudgetOnly,
    veg_only: intent.vegOnly,
    jain_only: intent.jainOnly,
    exclude_allergens: intent.excludeAllergens,
    sort: intent.sort === 'prep_time' ? 'prep_time' : intent.sort === 'rating' ? 'rating' : 'rating',
    page: 1,
    page_size: 30,
    ...overrides,
  });
  return normalizeMenu(result);
}

async function addDishToCart(
  mcp: McpClient,
  state: AgentState,
  dishId: number,
  quantity: number,
  replace = false,
): Promise<AgentResult> {
  try {
    const raw = await mcp.callTool('add_to_cart', {
      dish_id: dishId,
      quantity,
      replace_cart_if_different_restaurant: replace,
    });
    const cart = normalizeCart(raw);
    const addedName = cart.items.find((item) => item.dish_id === dishId)?.dish_name ?? `dish ${dishId}`;
    return result(
      { ...state, cart, awaiting: null, pendingAdd: null, pendingDish: null, pendingDishCandidates: null },
      `Added ${quantity} × ${addedName} to your cart. ${cartSummary(cart)}`,
      { type: 'cart', cart },
    );
  } catch (error) {
    const messageText = error instanceof Error ? error.message : String(error);
    if (messageText.includes('CART_RESTAURANT_CONFLICT')) {
      return result(
        { ...state, awaiting: 'replace_cart', pendingAdd: { dishId, quantity } },
        'Your cart already has items from another restaurant. Reply YES to replace the cart, or NO to keep it.',
      );
    }
    return result(state, `I could not add that dish: ${messageText}`);
  }
}

async function resolveDishAndAdd(
  mcp: McpClient,
  state: AgentState,
  profile: UserMe,
  request: PendingDishRequest,
  restaurant?: RestaurantSummary,
): Promise<AgentResult> {
  const menu = restaurant
    ? await callMenu(
        mcp,
        restaurant.id,
        {
          intent: 'show_menu',
          normalized: request.dishQuery,
          query: request.dishQuery,
          isAffirmative: false,
          isNegative: false,
        },
        profile,
      )
    : state.lastMenu
      ? { restaurant: state.lastMenu.restaurant, items: state.lastMenu.items }
      : null;

  if (!menu) {
    return result(state, 'I need a restaurant before I can find that dish. Which restaurant should I check?');
  }

  const candidates = orderableDishes(menu.items).filter((dish) => dishScore(dish, request.dishQuery) > 0);
  const exact = bestDish(candidates, request.dishQuery);
  if (exact) {
    return addDishToCart(mcp, { ...state, lastMenu: { restaurant: menu.restaurant, items: menu.items } }, exact.id, request.quantity);
  }
  if (candidates.length === 1) {
    return addDishToCart(mcp, { ...state, lastMenu: { restaurant: menu.restaurant, items: menu.items } }, candidates[0].id, request.quantity);
  }
  if (candidates.length > 1) {
    const top = candidates.slice(0, 5);
    const list = top.map((dish, index) => `${index + 1}. ${dish.name} — ${formatInr(dish.price_inr)}`).join('\n');
    return result(
      {
        ...state,
        lastMenu: { restaurant: menu.restaurant, items: menu.items },
        awaiting: 'choose_dish',
        pendingDish: request,
        pendingDishCandidates: top,
      },
      `I found a few matches at ${menu.restaurant.name}. Which one should I add?\n${list}\nReply with the number or dish name.`,
      { type: 'menu', restaurant: menu.restaurant, items: top },
    );
  }
  return result(
    { ...state, lastMenu: { restaurant: menu.restaurant, items: menu.items } },
    `I could not find a safe, orderable match for "${request.dishQuery}" at ${menu.restaurant.name}.`,
  );
}

async function startDishSearch(
  mcp: McpClient,
  state: AgentState,
  profile: UserMe,
  intent: ParsedIntent,
): Promise<AgentResult> {
  const request: PendingDishRequest = {
    dishQuery: intent.dishQuery || intent.query || '',
    quantity: intent.quantity || 1,
    restaurantQuery: intent.restaurantQuery,
  };
  if (!request.dishQuery) {
    return result(state, 'Which dish would you like, and from which restaurant?');
  }

  if (intent.dishId) {
    return addDishToCart(mcp, state, intent.dishId, request.quantity);
  }

  if (state.lastMenu && !intent.restaurantQuery) {
    const local = await resolveDishAndAdd(mcp, state, profile, request);
    if (!local.message.text.includes('I could not find') && !local.message.text.includes('I need a restaurant')) {
      return local;
    }
  }

  const restaurantQuery = intent.restaurantQuery || request.restaurantQuery;
  const search = await callSearch(mcp, intent, profile, {
    query: restaurantQuery || request.dishQuery,
    page_size: 8,
  });
  const restaurants = search.items.filter((restaurant) => restaurant.is_open);

  if (restaurantQuery && restaurants.length === 1) {
    const nextState = { ...state, lastRestaurants: restaurants };
    const resolved = await resolveDishAndAdd(mcp, nextState, profile, request, restaurants[0]);
    return resolved;
  }

  if (restaurants.length === 0) {
    return result(state, `I could not find a safe restaurant match for "${request.dishQuery}". Which restaurant should I check?`);
  }

  const list = restaurants.slice(0, 5).map((restaurant, index) => `${index + 1}. ${restaurant.name} — ${restaurant.city}, ★${restaurant.rating.toFixed(1)}`).join('\n');
  return result(
    {
      ...state,
      lastRestaurants: restaurants,
      awaiting: 'choose_restaurant',
      pendingDish: request,
      pendingMenuRestaurantQuery: null,
    },
    `Which restaurant should I use for ${request.quantity > 1 ? `${request.quantity} × ` : ''}"${request.dishQuery}"?\n${list}\nReply with the number or restaurant name.`,
    { type: 'restaurants', items: restaurants.slice(0, 5) },
  );
}

async function showMenu(
  mcp: McpClient,
  state: AgentState,
  profile: UserMe,
  intent: ParsedIntent,
): Promise<AgentResult> {
  let restaurant: RestaurantSummary | undefined;
  if (intent.restaurantId) {
    const menu = await callMenu(mcp, intent.restaurantId, intent, profile);
    return result(
      { ...state, lastMenu: { restaurant: menu.restaurant, items: menu.items } },
      `Here are safe dishes at ${menu.restaurant.name}. ${menu.items.length} shown; ${menu.excluded_by_policy_count} hidden by your profile.`,
      { type: 'menu', restaurant: menu.restaurant, items: menu.items.slice(0, 8) },
    );
  }

  if (intent.restaurantQuery) {
    const search = await callSearch(mcp, intent, profile, { query: intent.restaurantQuery, page_size: 5 });
    const restaurants = search.items.filter((item) => item.is_open);
    if (restaurants.length === 1) restaurant = restaurants[0];
    else if (restaurants.length > 1) {
      const list = restaurants.slice(0, 5).map((item, index) => `${index + 1}. ${item.name} — ${item.city}`).join('\n');
      return result(
        { ...state, lastRestaurants: restaurants, awaiting: 'choose_restaurant', pendingDish: null, pendingMenuRestaurantQuery: intent.restaurantQuery },
        `Which restaurant did you mean?\n${list}\nReply with the number or name.`,
        { type: 'restaurants', items: restaurants.slice(0, 5) },
      );
    }
  }

  if (!restaurant && state.lastRestaurants.length) {
    restaurant = pickByIndexOrName(state.lastRestaurants, intent.restaurantQuery || '', (item) => item.name) || undefined;
  }
  if (!restaurant) {
    return result(state, 'Which restaurant menu should I open? You can also ask me to find restaurants first.');
  }

  const menu = await callMenu(mcp, restaurant.id, intent, profile);
  return result(
    { ...state, lastMenu: { restaurant: menu.restaurant, items: menu.items }, awaiting: null, pendingMenuRestaurantQuery: null },
    `Here are safe dishes at ${menu.restaurant.name}. ${menu.items.length} shown; ${menu.excluded_by_policy_count} hidden by your profile; ${menu.unavailable_count} unavailable.`,
    { type: 'menu', restaurant: menu.restaurant, items: menu.items.slice(0, 8) },
  );
}

async function checkout(mcp: McpClient, state: AgentState, profile: UserMe): Promise<AgentResult> {
  const cartRaw = await mcp.callTool('view_cart');
  const cart = normalizeCart(cartRaw);
  if (!cart.items.length) {
    return result({ ...state, cart }, 'Your cart is empty. Add a dish first, then ask me to checkout.');
  }
  const deliveryAddress = state.pendingDeliveryAddress || profile.profile.address || null;
  if (!deliveryAddress) {
    return result(
      { ...state, cart, awaiting: 'delivery_address' },
      'What delivery address should I use for this order? Reply with the full address, or NO to cancel checkout.',
    );
  }
  const previewRaw = await mcp.callTool('preview_order');
  const confirmation = normalizeConfirmation(previewRaw);
  return result(
    {
      ...state,
      cart,
      pendingConfirmation: confirmation,
      awaiting: 'confirm_order',
      pendingOrderId: null,
    },
    confirmationSummary(confirmation),
    { type: 'confirmation', confirmation },
  );
}

async function placePendingOrder(
  mcp: McpClient,
  state: AgentState,
  profile: UserMe,
  highValueAcknowledgement: string | null,
): Promise<AgentResult> {
  const confirmation = state.pendingConfirmation;
  if (!confirmation) {
    return result({ ...state, awaiting: null }, 'There is no pending order to place. Add items and ask me to checkout first.');
  }
  try {
    const args: Record<string, unknown> = {
      confirmation_id: confirmation.confirmation_id,
      user_confirmed: true,
      delivery_address: state.pendingDeliveryAddress || profile.profile.address || undefined,
      idempotency_key: `agent-${confirmation.confirmation_id}`,
    };
    if (confirmation.requires_high_value_confirm) {
      if (!highValueAcknowledgement) {
        return result(
          { ...state, awaiting: 'high_value_total' },
          `This order total is ${formatInr(confirmation.total_inr)}, above ₹2,000. For the second approval, type the exact total ${formatInr(confirmation.total_inr)}.`,
        );
      }
      args.high_value_confirmed = true;
      args.acknowledged_total_inr = highValueAcknowledgement;
    }
    const raw = await mcp.callTool('place_order', args);
    const order = normalizeOrder(raw);
    return result(
      {
        ...state,
        cart: null,
        pendingConfirmation: null,
        awaiting: null,
        lastOrderId: order.id,
        pendingOrderId: null,
        pendingDeliveryAddress: null,
      },
      `Order placed successfully. ${orderSummary(order)}`,
      { type: 'order', order },
    );
  } catch (error) {
    const messageText = error instanceof Error ? error.message : String(error);
    return result(state, `I could not place the order: ${messageText}`);
  }
}

async function trackOrder(mcp: McpClient, state: AgentState): Promise<AgentResult> {
  if (state.lastOrderId) {
    const raw = await mcp.callTool('track_order', { order_id: state.lastOrderId });
    const order = normalizeOrder(raw);
    return result({ ...state, lastOrderId: order.id }, orderSummary(order), { type: 'order', order });
  }
  const raw = await mcp.callTool('track_order', { page: 1, page_size: 5 });
  const orders = normalizeOrderList(raw);
  if (!orders.items.length) {
    return result(state, 'You do not have any orders yet.');
  }
  const latest = orders.items[0];
  return result(
    { ...state, lastOrderId: latest.id },
    `Your latest order is ${orderSummary(latest)}.`,
    { type: 'orders', orders: orders.items },
  );
}

async function prepareCancel(mcp: McpClient, state: AgentState): Promise<AgentResult> {
  let order: OrderResponse | null = null;
  if (state.lastOrderId) {
    const raw = await mcp.callTool('track_order', { order_id: state.lastOrderId });
    order = normalizeOrder(raw);
  } else {
    const raw = await mcp.callTool('track_order', { page: 1, page_size: 1 });
    order = normalizeOrderList(raw).items[0] || null;
  }
  if (!order) return result(state, 'You do not have an order to cancel.');
  if (order.status !== 'placed') {
    return result({ ...state, lastOrderId: order.id }, `I cannot cancel ${order.order_number} because it is already ${order.status.replace(/_/g, ' ')}.`);
  }
  return result(
    { ...state, lastOrderId: order.id, awaiting: 'cancel_order', pendingOrderId: order.id },
    `Cancel ${order.order_number} from ${order.restaurant_name} for ${formatInr(order.total_inr)}? Reply YES to cancel or NO to keep it.`,
    { type: 'order', order },
  );
}

function amountFromText(textValue: string): number | null {
  const match = textValue.match(/(?:₹|inr|rs\.?)?\s*(\d{1,7}(?:\.\d{1,2})?)/);
  if (!match) return null;
  const value = Number.parseFloat(match[1]);
  return Number.isFinite(value) ? value : null;
}

export async function processAgentInput(
  state: AgentState,
  input: string,
  mcp: McpClient,
  profile: UserMe,
): Promise<AgentResult> {
  const trimmed = input.trim();
  if (!trimmed) return result(state, 'Please type a food request, for example "find veg restaurants in Kolkata" or "add 2 dosa from the first result".');

  const pending = state.awaiting;

  if (pending === 'choose_restaurant') {
    const restaurants = state.lastRestaurants;
    const chosen = pickByIndexOrName(restaurants, trimmed, (item) => item.name);
    if (!chosen) {
      return result(state, 'I did not recognise that restaurant. Reply with the number or exact restaurant name.');
    }
    if (state.pendingDish) {
      return resolveDishAndAdd(mcp, { ...state, awaiting: null, pendingMenuRestaurantQuery: null }, profile, state.pendingDish, chosen);
    }
    const menuIntent: ParsedIntent = {
      intent: 'show_menu',
      normalized: trimmed,
      query: state.pendingMenuRestaurantQuery || undefined,
      isAffirmative: false,
      isNegative: false,
    };
    const menu = await callMenu(mcp, chosen.id, menuIntent, profile);
    return result(
      { ...state, lastMenu: { restaurant: menu.restaurant, items: menu.items }, awaiting: null, pendingMenuRestaurantQuery: null },
      `Here are safe dishes at ${menu.restaurant.name}. ${menu.items.length} shown; ${menu.excluded_by_policy_count} hidden by your profile.`,
      { type: 'menu', restaurant: menu.restaurant, items: menu.items.slice(0, 8) },
    );
  }

  if (pending === 'choose_dish') {
    const candidates = state.pendingDishCandidates || [];
    const chosen = pickByIndexOrName(candidates, trimmed, (item) => item.name);
    if (!chosen || !state.pendingDish) {
      return result(state, 'Please reply with the dish number or exact dish name.');
    }
    return addDishToCart(mcp, { ...state, awaiting: null, pendingDishCandidates: null }, chosen.id, state.pendingDish.quantity);
  }

  if (pending === 'confirm_order') {
    const parsed = parseAgentIntent(trimmed);
    if (parsed.isNegative) {
      return result(
        { ...state, pendingConfirmation: null, awaiting: null },
        'Order cancelled. Nothing was placed.',
      );
    }
    if (parsed.isAffirmative) {
      return placePendingOrder(mcp, state, profile, null);
    }
    return result(state, 'Please reply YES to place the previewed order or NO to cancel it.');
  }

  if (pending === 'high_value_total') {
    const parsed = parseAgentIntent(trimmed);
    if (parsed.isNegative) {
      return result(
        { ...state, pendingConfirmation: null, awaiting: null },
        'Order cancelled. Nothing was placed.',
      );
    }
    const amount = amountFromText(trimmed);
    const expected = state.pendingConfirmation ? Number(String(state.pendingConfirmation.total_inr)) : null;
    if (amount !== null && expected !== null && Math.abs(amount - expected) < 0.005) {
      return placePendingOrder(mcp, state, profile, amount.toFixed(2));
    }
    return result(
      state,
      `That total does not match. Please type the exact total ${state.pendingConfirmation ? formatInr(state.pendingConfirmation.total_inr) : ''} to approve, or NO to cancel.`,
    );
  }

  if (pending === 'cancel_order') {
    const parsed = parseAgentIntent(trimmed);
    if (parsed.isNegative) {
      return result({ ...state, awaiting: null, pendingOrderId: null }, 'Order kept. I did not cancel anything.');
    }
    if (parsed.isAffirmative && state.pendingOrderId) {
      const raw = await mcp.callTool('cancel_order', { order_id: state.pendingOrderId });
      const order = normalizeOrder(raw);
      return result(
        { ...state, awaiting: null, pendingOrderId: null, lastOrderId: order.id },
        `Cancelled ${order.order_number}. Status is now ${order.status}.`,
        { type: 'order', order },
      );
    }
    return result(state, 'Please reply YES to cancel the order or NO to keep it.');
  }

  if (pending === 'delivery_address') {
    const parsed = parseAgentIntent(trimmed);
    if (parsed.isNegative) {
      return result({ ...state, awaiting: null }, 'Checkout paused. Your cart is unchanged.');
    }
    const address = trimmed.slice(0, 255);
    return checkout(mcp, { ...state, awaiting: null, pendingDeliveryAddress: address }, profile);
  }

  if (pending === 'replace_cart') {
    const parsed = parseAgentIntent(trimmed);
    if (parsed.isNegative) {
      return result({ ...state, awaiting: null, pendingAdd: null }, 'Kept your existing cart.');
    }
    if (parsed.isAffirmative && state.pendingAdd) {
      return addDishToCart(mcp, { ...state, awaiting: null }, state.pendingAdd.dishId, state.pendingAdd.quantity, true);
    }
    return result(state, 'Please reply YES to replace the cart or NO to keep it.');
  }

  const parsed = parseAgentIntent(trimmed);

  try {
    switch (parsed.intent) {
      case 'help':
        return result(
          state,
          'I can find restaurants, open menus, add safe dishes to your cart, preview orders, place orders only after explicit confirmation, track orders, and cancel eligible orders. Try "find veg restaurants in Kolkata", "show menu at <restaurant>", "add 2 dosa", "view cart", or "track my order".',
        );
      case 'view_cart': {
        const raw = await mcp.callTool('view_cart');
        const cart = normalizeCart(raw);
        return result({ ...state, cart }, cartSummary(cart), { type: 'cart', cart });
      }
      case 'checkout':
        return checkout(mcp, state, profile);
      case 'track_order':
        return trackOrder(mcp, state);
      case 'cancel_order':
        return prepareCancel(mcp, state);
      case 'show_menu':
        return showMenu(mcp, state, profile, parsed);
      case 'add_dish':
        return startDishSearch(mcp, state, profile, parsed);
      case 'search_restaurants': {
        const search = await callSearch(mcp, parsed, profile);
        const restaurants = search.items;
        if (!restaurants.length) {
          return result(state, 'I could not find restaurants matching those filters. Try a broader city, cuisine, or budget.');
        }
        const list = restaurants.slice(0, 5).map((restaurant, index) => `${index + 1}. ${restaurant.name} — ${restaurant.city}, ★${restaurant.rating.toFixed(1)}, ${restaurant.eta.estimated_total_minutes} min`).join('\n');
        return result(
          { ...state, lastRestaurants: restaurants, awaiting: null },
          `I found ${search.total} restaurant${search.total === 1 ? '' : 's'}. Top matches:\n${list}\nAsk me to "show menu" for one, or tell me a dish you want.`,
          { type: 'restaurants', items: restaurants.slice(0, 5) },
        );
      }
      case 'affirmative':
        return result(state, 'There is nothing waiting for confirmation right now.');
      case 'negative':
        return result(state, 'Okay, I will not continue with that action.');
      default:
        return result(
          state,
          'I can help with restaurant discovery, menus, cart, checkout, tracking, and cancellation. Please tell me what you would like to eat or ask for help.',
        );
    }
  } catch (error) {
    const messageText = error instanceof Error ? error.message : String(error);
    return result(state, `The MCP request failed: ${messageText}`);
  }
}
