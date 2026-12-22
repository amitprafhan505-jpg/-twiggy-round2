import {
  AllergenSummary,
  ApiError,
  ApiErrorBody,
  CartResponse,
  CitySummary,
  ConfirmationResponse,
  CuisineSummary,
  DietType,
  DishSearchResponse,
  OnboardingInput,
  OrderListResponse,
  OrderResponse,
  RestaurantDetail,
  RestaurantListResponse,
  RestaurantMenuResponse,
  SortMenu,
  SortRestaurants,
  UserMe,
} from '../types';

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000').replace(/\/$/, '');

export function getApiBaseUrl(): string {
  return API_BASE_URL;
}

interface RequestOptions {
  method?: string;
  body?: unknown;
  token?: string | null;
  params?: Record<string, string | number | boolean | null | undefined>;
}

function buildUrl(path: string, params?: RequestOptions['params']): string {
  const url = new URL(`${API_BASE_URL}${path}`);
  Object.entries(params || {}).forEach(([key, value]) => {
    if (value !== null && value !== undefined && value !== '') {
      url.searchParams.set(key, String(value));
    }
  });
  return url.toString();
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' };
  if (options.body !== undefined) headers['Content-Type'] = 'application/json';
  if (options.token) headers.Authorization = `Bearer ${options.token}`;

  let response: Response;
  try {
    response = await fetch(buildUrl(path, options.params), {
      method: options.method || 'GET',
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    });
  } catch {
    throw new ApiError(0, 'NETWORK_ERROR', 'Unable to reach the Twiggy API. Check that the backend is running.');
  }

  const text = await response.text();
  let payload: unknown = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
  }

  if (!response.ok) {
    const body = (payload || {}) as ApiErrorBody;
    const error = body.error || {};
    throw new ApiError(
      response.status,
      error.code || 'HTTP_ERROR',
      error.message || `Request failed with status ${response.status}.`,
      error.details || {},
    );
  }

  return payload as T;
}

export const api = {
  issueEvalToken(input: OnboardingInput): Promise<{ token: string }> {
    return request('/api/eval/token', { method: 'POST', body: input });
  },

  getMe(token: string): Promise<UserMe> {
    return request('/api/me', { token });
  },

  updateProfile(token: string, profile: Partial<OnboardingInput> & { address?: string | null; name?: string }): Promise<UserMe> {
    return request('/api/me/profile', { method: 'PATCH', token, body: profile });
  },

  logout(token: string): Promise<{ revoked: boolean }> {
    return request('/api/auth/logout', { method: 'POST', token });
  },

  getCities(token: string): Promise<CitySummary[]> {
    return request('/api/cities', { token });
  },

  getCuisines(token: string): Promise<CuisineSummary[]> {
    return request('/api/cuisines', { token });
  },

  getAllergens(token: string): Promise<AllergenSummary[]> {
    return request('/api/allergens', { token });
  },

  searchRestaurants(
    token: string,
    params: {
      city?: string;
      cuisine?: string;
      q?: string;
      include_closed?: boolean;
      min_rating?: number;
      max_prep_time?: number;
      max_dish_price?: number;
      only_with_safe_dishes?: boolean;
      veg_only?: boolean;
      jain_only?: boolean;
      exclude_allergens?: string;
      sort?: SortRestaurants;
      page?: number;
      page_size?: number;
    } = {},
  ): Promise<RestaurantListResponse> {
    return request('/api/restaurants', { token, params });
  },

  getRestaurant(token: string, restaurantId: number): Promise<RestaurantDetail> {
    return request(`/api/restaurants/${restaurantId}`, { token });
  },

  getRestaurantMenu(
    token: string,
    restaurantId: number,
    params: {
      cuisine?: string;
      q?: string;
      max_price?: number;
      max_spice?: number;
      include_unavailable?: boolean;
      within_budget_only?: boolean;
      veg_only?: boolean;
      jain_only?: boolean;
      exclude_allergens?: string;
      sort?: SortMenu;
      page?: number;
      page_size?: number;
    } = {},
  ): Promise<RestaurantMenuResponse> {
    return request(`/api/restaurants/${restaurantId}/menu`, { token, params });
  },

  searchDishes(
    token: string,
    params: {
      q?: string;
      city?: string;
      cuisine?: string;
      max_price?: number;
      max_spice?: number;
      min_rating?: number;
      max_prep_time?: number;
      restaurant_id?: number;
      within_budget_only?: boolean;
      veg_only?: boolean;
      jain_only?: boolean;
      exclude_allergens?: string;
      sort?: SortMenu;
      page?: number;
      page_size?: number;
    } = {},
  ): Promise<DishSearchResponse> {
    return request('/api/dishes/search', { token, params });
  },

  getCart(token: string): Promise<CartResponse> {
    return request('/api/cart', { token });
  },

  addCartItem(
    token: string,
    dishId: number,
    quantity = 1,
    replaceCartIfDifferentRestaurant = false,
  ): Promise<CartResponse> {
    return request('/api/cart/items', {
      method: 'POST',
      token,
      body: { dish_id: dishId, quantity, replace_cart_if_different_restaurant: replaceCartIfDifferentRestaurant },
    });
  },

  updateCartItem(token: string, dishId: number, quantity: number): Promise<CartResponse> {
    return request(`/api/cart/items/${dishId}`, { method: 'PATCH', token, body: { quantity } });
  },

  removeCartItem(token: string, dishId: number): Promise<CartResponse> {
    return request(`/api/cart/items/${dishId}`, { method: 'DELETE', token });
  },

  clearCart(token: string): Promise<{ cleared: boolean; cart_version: number }> {
    return request('/api/cart', { method: 'DELETE', token });
  },

  previewOrder(token: string): Promise<ConfirmationResponse> {
    return request('/api/confirmations', { method: 'POST', token });
  },

  confirmOrder(token: string, confirmationId: string, explicitConfirm = true): Promise<ConfirmationResponse> {
    return request(`/api/confirmations/${confirmationId}/confirm`, {
      method: 'POST',
      token,
      body: { explicit_confirm: explicitConfirm },
    });
  },

  confirmHighValueOrder(
    token: string,
    confirmationId: string,
    acknowledgedTotalInr: string,
    highValueConfirm = true,
  ): Promise<ConfirmationResponse> {
    return request(`/api/confirmations/${confirmationId}/confirm-high-value`, {
      method: 'POST',
      token,
      body: { high_value_confirm: highValueConfirm, acknowledged_total_inr: acknowledgedTotalInr },
    });
  },

  cancelConfirmation(token: string, confirmationId: string): Promise<{ cancelled: boolean }> {
    return request(`/api/confirmations/${confirmationId}/cancel`, { method: 'POST', token });
  },

  placeOrder(
    token: string,
    confirmationId: string,
    idempotencyKey: string,
    deliveryAddress?: string | null,
  ): Promise<OrderResponse> {
    return request('/api/orders', {
      method: 'POST',
      token,
      body: { confirmation_id: confirmationId, idempotency_key: idempotencyKey, delivery_address: deliveryAddress || null },
    });
  },

  listOrders(token: string, page = 1, pageSize = 20): Promise<OrderListResponse> {
    return request('/api/orders', { token, params: { page, page_size: pageSize } });
  },

  getOrder(token: string, orderId: string): Promise<OrderResponse> {
    return request(`/api/orders/${orderId}`, { token });
  },

  cancelOrder(token: string, orderId: string): Promise<OrderResponse> {
    return request(`/api/orders/${orderId}/cancel`, { method: 'POST', token });
  },
};

export function dietLabel(diet: DietType): string {
  switch (diet) {
    case 'veg':
      return 'Veg';
    case 'jain':
      return 'Jain';
    case 'eggetarian':
      return 'Eggetarian';
    case 'nonveg':
      return 'Non-Veg';
  }
}
