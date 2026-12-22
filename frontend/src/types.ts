export type DietType = 'veg' | 'jain' | 'eggetarian' | 'nonveg';
export type SortRestaurants = 'rating' | 'prep_time' | 'eta' | 'name';
export type SortMenu = 'rating' | 'price_asc' | 'price_desc' | 'prep_time' | 'name';
export type MoneyValue = string | number;

export interface ApiErrorBody {
  error?: {
    code?: string;
    message?: string;
    details?: Record<string, unknown>;
  };
}

export class ApiError extends Error {
  status: number;
  code: string;
  details: Record<string, unknown>;

  constructor(status: number, code: string, message: string, details: Record<string, unknown> = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export interface UserProfile {
  address: string | null;
  diet: DietType;
  allergens: string[];
  budget: number;
  city: string;
}

export interface UserMe {
  id: string;
  name: string;
  email: string | null;
  is_eval: boolean;
  profile: UserProfile;
}

export interface OnboardingInput {
  diet: DietType;
  allergens: string[];
  city: string;
  budget: number;
}

export interface CitySummary {
  city: string;
  total_restaurants: number;
  open_restaurants: number;
}

export interface CuisineSummary {
  slug: string;
  name: string;
}

export interface AllergenSummary {
  code: string;
  label: string;
}

export interface AppliedPolicy {
  diet: DietType;
  excluded_allergens: string[];
  profile_city: string;
  budget_inr: number;
  safety_note?: string;
}

export interface Eta {
  prep_time_minutes: number;
  estimated_travel_minutes: number;
  estimated_total_minutes: number;
  estimation_method: string;
  distance_km: number | null;
  assumptions: string;
}

export interface DeliveryPricingInfo {
  tax_rate_bps: number;
  delivery_fee_inr: number;
  high_value_confirm_threshold_inr: number;
  cost_note?: string;
}

export interface RestaurantSummary {
  id: number;
  name: string;
  city: string;
  description: string;
  description_trust: string;
  description_policy: string;
  cuisines: string[];
  dish_cuisines: string[];
  rating: number;
  is_open: boolean;
  orderable: boolean;
  address: string;
  latitude: number;
  longitude: number;
  avg_prep_time: number;
  safe_available_dish_count: number;
  excluded_by_policy_count: number;
  eta: Eta;
}

export interface RestaurantListResponse {
  items: RestaurantSummary[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  city_filter: string;
  applied_policy: AppliedPolicy;
}

export interface RestaurantDetail extends RestaurantSummary {
  delivery_info: DeliveryPricingInfo;
  applied_policy: AppliedPolicy;
}

export interface MenuDish {
  id: number;
  restaurant_id: number;
  name: string;
  description: string;
  description_trust: string;
  description_policy: string;
  cuisine: string;
  diet_type: DietType;
  is_veg: boolean;
  is_jain: boolean;
  spice_level: number;
  allergens: string[];
  allergen_status: string;
  price_inr: number;
  price_paise: number;
  estimated_tax_inr: number;
  estimated_delivery_fee_inr: number;
  estimated_order_total_inr: number;
  within_user_budget: boolean;
  prep_time: number;
  rating: number;
  available: boolean;
  orderable: boolean;
  non_orderable_reasons: string[];
  eta: Eta;
}

export interface RestaurantMenuResponse {
  restaurant: RestaurantSummary;
  items: MenuDish[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  excluded_by_policy_count: number;
  unavailable_count: number;
  delivery_info: DeliveryPricingInfo;
  applied_policy: AppliedPolicy;
}

export interface DishSearchResult extends MenuDish {
  restaurant_name: string;
  restaurant_city: string;
  restaurant_is_open: boolean;
}

export interface DishSearchResponse {
  items: DishSearchResult[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  city_filter: string;
  delivery_info: DeliveryPricingInfo;
  applied_policy: AppliedPolicy;
}

export interface CartItem {
  dish_id: number;
  dish_name: string;
  diet_type: string;
  is_veg: boolean;
  is_jain: boolean;
  allergens: string[];
  quantity: number;
  unit_price_paise: number;
  line_total_paise: number;
  unit_price_inr: MoneyValue;
  line_total_inr: MoneyValue;
  available: boolean;
  prep_time: number;
}

export interface CartResponse {
  cart_id: string;
  version: number;
  restaurant_id: number | null;
  restaurant_name: string | null;
  restaurant_is_open: boolean | null;
  items: CartItem[];
  item_count: number;
  subtotal_paise: number;
  tax_paise: number;
  delivery_fee_paise: number;
  total_paise: number;
  subtotal_inr: MoneyValue;
  tax_inr: MoneyValue;
  delivery_fee_inr: MoneyValue;
  total_inr: MoneyValue;
  within_user_budget: boolean;
  user_budget_inr: number;
  requires_high_value_confirm: boolean;
  high_value_threshold_inr: MoneyValue;
  eta: Eta | null;
  applied_policy: AppliedPolicy;
}

export interface OrderPreviewItem {
  dish_id: number;
  dish_name: string;
  diet_type: string;
  quantity: number;
  unit_price_paise: number;
  line_total_paise: number;
  unit_price_inr: MoneyValue;
  line_total_inr: MoneyValue;
}

export interface ConfirmationResponse {
  confirmation_id: string;
  status: string;
  cart_id: string;
  cart_version: number;
  restaurant_id: number;
  restaurant_name: string;
  profile_fingerprint: string;
  snapshot_hash: string;
  items: OrderPreviewItem[];
  subtotal_paise: number;
  tax_paise: number;
  delivery_fee_paise: number;
  total_paise: number;
  subtotal_inr: MoneyValue;
  tax_inr: MoneyValue;
  delivery_fee_inr: MoneyValue;
  total_inr: MoneyValue;
  within_user_budget: boolean;
  requires_high_value_confirm: boolean;
  high_value_threshold_inr: MoneyValue;
  primary_confirmed_at: string | null;
  high_value_confirmed_at: string | null;
  expires_at: string;
  required_steps: string[];
  eta: Eta;
  applied_policy: AppliedPolicy;
}

export interface OrderItem {
  dish_id: number;
  dish_name: string;
  diet_type: string;
  unit_price_paise: number;
  quantity: number;
  line_total_paise: number;
  unit_price_inr: MoneyValue;
  line_total_inr: MoneyValue;
}

export type OrderStatus = 'placed' | 'preparing' | 'out_for_delivery' | 'delivered' | 'cancelled';

export interface OrderResponse {
  id: string;
  order_number: string;
  restaurant_id: number;
  restaurant_name: string;
  confirmation_id: string;
  status: OrderStatus;
  items: OrderItem[];
  subtotal_paise: number;
  tax_paise: number;
  delivery_fee_paise: number;
  total_paise: number;
  subtotal_inr: MoneyValue;
  tax_inr: MoneyValue;
  delivery_fee_inr: MoneyValue;
  total_inr: MoneyValue;
  delivery_address: string;
  eta: Eta;
  placed_at: string;
}

export interface OrderListResponse {
  items: OrderResponse[];
  total: number;
  page: number;
  page_size: number;
}

export interface UntrustedText {
  trust?: string;
  instruction_policy?: string;
  suspected_instruction_patterns?: boolean;
  text?: string;
}

export function untrustedText(value: unknown): string {
  if (typeof value === 'string') return value;
  if (value && typeof value === 'object' && 'text' in value) {
    const text = (value as { text?: unknown }).text;
    return typeof text === 'string' ? text : '';
  }
  return '';
}
