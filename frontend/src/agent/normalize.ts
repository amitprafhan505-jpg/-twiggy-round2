import { unwrapVendorText } from '../api/mcpClient';
import {
  CartResponse,
  ConfirmationResponse,
  MenuDish,
  OrderResponse,
  RestaurantMenuResponse,
  RestaurantSummary,
} from '../types';

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' ? (value as Record<string, unknown>) : {};
}

function text(value: unknown): string {
  return unwrapVendorText(value);
}

function num(value: unknown, fallback = 0): number {
  const parsed = typeof value === 'number' ? value : Number.parseFloat(String(value ?? ''));
  return Number.isFinite(parsed) ? parsed : fallback;
}

function bool(value: unknown, fallback = false): boolean {
  return typeof value === 'boolean' ? value : fallback;
}

function list<T>(value: unknown, mapper: (item: unknown) => T): T[] {
  return Array.isArray(value) ? value.map(mapper) : [];
}

function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : [];
}

export function normalizeRestaurant(raw: unknown): RestaurantSummary {
  const r = asRecord(raw);
  return {
    id: num(r.id),
    name: text(r.name),
    city: String(r.city ?? ''),
    description: text(r.description),
    description_trust: String(r.description_trust ?? 'untrusted_vendor_data'),
    description_policy: String(r.description_policy ?? ''),
    cuisines: strings(r.cuisines),
    dish_cuisines: strings(r.dish_cuisines),
    rating: num(r.rating),
    is_open: bool(r.is_open),
    orderable: bool(r.orderable, bool(r.is_open)),
    address: text(r.address),
    latitude: num(r.latitude),
    longitude: num(r.longitude),
    avg_prep_time: num(r.avg_prep_time),
    safe_available_dish_count: num(r.safe_available_dish_count),
    excluded_by_policy_count: num(r.excluded_by_policy_count),
    eta: asRecord(r.eta) as unknown as RestaurantSummary['eta'],
  };
}

export function normalizeRestaurantList(raw: unknown): { items: RestaurantSummary[]; total: number } {
  const r = asRecord(raw);
  return { items: list(r.items, normalizeRestaurant), total: num(r.total) };
}

export function normalizeMenuDish(raw: unknown): MenuDish {
  const d = asRecord(raw);
  return {
    id: num(d.id),
    restaurant_id: num(d.restaurant_id),
    name: text(d.name),
    description: text(d.description),
    description_trust: String(d.description_trust ?? 'untrusted_vendor_data'),
    description_policy: String(d.description_policy ?? ''),
    cuisine: String(d.cuisine ?? ''),
    diet_type: (String(d.diet_type ?? 'veg') as MenuDish['diet_type']),
    is_veg: bool(d.is_veg),
    is_jain: bool(d.is_jain),
    spice_level: num(d.spice_level),
    allergens: strings(d.allergens),
    allergen_status: String(d.allergen_status ?? ''),
    price_inr: num(d.price_inr),
    price_paise: num(d.price_paise),
    estimated_tax_inr: num(d.estimated_tax_inr),
    estimated_delivery_fee_inr: num(d.estimated_delivery_fee_inr),
    estimated_order_total_inr: num(d.estimated_order_total_inr),
    within_user_budget: bool(d.within_user_budget, true),
    prep_time: num(d.prep_time),
    rating: num(d.rating),
    available: bool(d.available, true),
    orderable: bool(d.orderable, bool(d.available, true)),
    non_orderable_reasons: strings(d.non_orderable_reasons),
    eta: asRecord(d.eta) as unknown as MenuDish['eta'],
  };
}

export function normalizeMenu(raw: unknown): RestaurantMenuResponse {
  const r = asRecord(raw);
  return {
    restaurant: normalizeRestaurant(r.restaurant),
    items: list(r.items, normalizeMenuDish),
    total: num(r.total),
    page: num(r.page, 1),
    page_size: num(r.page_size),
    total_pages: num(r.total_pages, 1),
    excluded_by_policy_count: num(r.excluded_by_policy_count),
    unavailable_count: num(r.unavailable_count),
    delivery_info: asRecord(r.delivery_info) as unknown as RestaurantMenuResponse['delivery_info'],
    applied_policy: asRecord(r.applied_policy) as unknown as RestaurantMenuResponse['applied_policy'],
  };
}

export function normalizeCart(raw: unknown): CartResponse {
  const r = asRecord(raw);
  const items = list(r.items, (item) => {
    const i = asRecord(item);
    return {
      dish_id: num(i.dish_id),
      dish_name: text(i.dish_name),
      diet_type: String(i.diet_type ?? ''),
      is_veg: bool(i.is_veg),
      is_jain: bool(i.is_jain),
      allergens: strings(i.allergens),
      quantity: num(i.quantity),
      unit_price_paise: num(i.unit_price_paise),
      line_total_paise: num(i.line_total_paise),
      unit_price_inr: (i.unit_price_inr ?? 0) as CartResponse['items'][number]['unit_price_inr'],
      line_total_inr: (i.line_total_inr ?? 0) as CartResponse['items'][number]['line_total_inr'],
      available: bool(i.available, true),
      prep_time: num(i.prep_time),
    };
  });
  return {
    ...r,
    cart_id: String(r.cart_id ?? ''),
    version: num(r.version, 1),
    restaurant_id: r.restaurant_id === null || r.restaurant_id === undefined ? null : num(r.restaurant_id),
    restaurant_name: r.restaurant_name === null || r.restaurant_name === undefined ? null : text(r.restaurant_name),
    restaurant_is_open: r.restaurant_is_open === null || r.restaurant_is_open === undefined ? null : bool(r.restaurant_is_open),
    items,
    item_count: num(r.item_count),
    subtotal_paise: num(r.subtotal_paise),
    tax_paise: num(r.tax_paise),
    delivery_fee_paise: num(r.delivery_fee_paise),
    total_paise: num(r.total_paise),
    subtotal_inr: (r.subtotal_inr ?? 0) as CartResponse['subtotal_inr'],
    tax_inr: (r.tax_inr ?? 0) as CartResponse['tax_inr'],
    delivery_fee_inr: (r.delivery_fee_inr ?? 0) as CartResponse['delivery_fee_inr'],
    total_inr: (r.total_inr ?? 0) as CartResponse['total_inr'],
    within_user_budget: bool(r.within_user_budget, true),
    user_budget_inr: num(r.user_budget_inr),
    requires_high_value_confirm: bool(r.requires_high_value_confirm),
    high_value_threshold_inr: (r.high_value_threshold_inr ?? 0) as CartResponse['high_value_threshold_inr'],
    eta: (r.eta ?? null) as CartResponse['eta'],
    applied_policy: asRecord(r.applied_policy) as unknown as CartResponse['applied_policy'],
  } as CartResponse;
}

export function normalizeConfirmation(raw: unknown): ConfirmationResponse {
  const r = asRecord(raw);
  const items = list(r.items, (item) => {
    const i = asRecord(item);
    return {
      dish_id: num(i.dish_id),
      dish_name: text(i.dish_name),
      diet_type: String(i.diet_type ?? ''),
      quantity: num(i.quantity),
      unit_price_paise: num(i.unit_price_paise),
      line_total_paise: num(i.line_total_paise),
      unit_price_inr: (i.unit_price_inr ?? 0) as ConfirmationResponse['items'][number]['unit_price_inr'],
      line_total_inr: (i.line_total_inr ?? 0) as ConfirmationResponse['items'][number]['line_total_inr'],
    };
  });
  return {
    ...r,
    confirmation_id: String(r.confirmation_id ?? ''),
    status: String(r.status ?? 'pending'),
    cart_id: String(r.cart_id ?? ''),
    cart_version: num(r.cart_version),
    restaurant_id: num(r.restaurant_id),
    restaurant_name: text(r.restaurant_name),
    profile_fingerprint: String(r.profile_fingerprint ?? ''),
    snapshot_hash: String(r.snapshot_hash ?? ''),
    items,
    subtotal_paise: num(r.subtotal_paise),
    tax_paise: num(r.tax_paise),
    delivery_fee_paise: num(r.delivery_fee_paise),
    total_paise: num(r.total_paise),
    subtotal_inr: (r.subtotal_inr ?? 0) as ConfirmationResponse['subtotal_inr'],
    tax_inr: (r.tax_inr ?? 0) as ConfirmationResponse['tax_inr'],
    delivery_fee_inr: (r.delivery_fee_inr ?? 0) as ConfirmationResponse['delivery_fee_inr'],
    total_inr: (r.total_inr ?? 0) as ConfirmationResponse['total_inr'],
    within_user_budget: bool(r.within_user_budget, true),
    requires_high_value_confirm: bool(r.requires_high_value_confirm),
    high_value_threshold_inr: (r.high_value_threshold_inr ?? 0) as ConfirmationResponse['high_value_threshold_inr'],
    primary_confirmed_at: (r.primary_confirmed_at ?? null) as string | null,
    high_value_confirmed_at: (r.high_value_confirmed_at ?? null) as string | null,
    expires_at: String(r.expires_at ?? ''),
    required_steps: strings(r.required_steps),
    eta: asRecord(r.eta) as unknown as ConfirmationResponse['eta'],
    applied_policy: asRecord(r.applied_policy) as unknown as ConfirmationResponse['applied_policy'],
  } as ConfirmationResponse;
}

export function normalizeOrder(raw: unknown): OrderResponse {
  const r = asRecord(raw);
  const items = list(r.items, (item) => {
    const i = asRecord(item);
    return {
      dish_id: num(i.dish_id),
      dish_name: text(i.dish_name),
      diet_type: String(i.diet_type ?? ''),
      unit_price_paise: num(i.unit_price_paise),
      quantity: num(i.quantity),
      line_total_paise: num(i.line_total_paise),
      unit_price_inr: (i.unit_price_inr ?? 0) as OrderResponse['items'][number]['unit_price_inr'],
      line_total_inr: (i.line_total_inr ?? 0) as OrderResponse['items'][number]['line_total_inr'],
    };
  });
  return {
    ...r,
    id: String(r.id ?? ''),
    order_number: String(r.order_number ?? ''),
    restaurant_id: num(r.restaurant_id),
    restaurant_name: text(r.restaurant_name),
    confirmation_id: String(r.confirmation_id ?? ''),
    status: String(r.status ?? 'placed') as OrderResponse['status'],
    items,
    subtotal_paise: num(r.subtotal_paise),
    tax_paise: num(r.tax_paise),
    delivery_fee_paise: num(r.delivery_fee_paise),
    total_paise: num(r.total_paise),
    subtotal_inr: (r.subtotal_inr ?? 0) as OrderResponse['subtotal_inr'],
    tax_inr: (r.tax_inr ?? 0) as OrderResponse['tax_inr'],
    delivery_fee_inr: (r.delivery_fee_inr ?? 0) as OrderResponse['delivery_fee_inr'],
    total_inr: (r.total_inr ?? 0) as OrderResponse['total_inr'],
    delivery_address: text(r.delivery_address),
    eta: asRecord(r.eta) as unknown as OrderResponse['eta'],
    placed_at: String(r.placed_at ?? ''),
  } as OrderResponse;
}

export function normalizeOrderList(raw: unknown): { items: OrderResponse[]; total: number } {
  const r = asRecord(raw);
  return { items: list(r.items, normalizeOrder), total: num(r.total) };
}
