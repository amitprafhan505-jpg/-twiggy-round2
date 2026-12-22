import { describe, expect, it } from 'vitest';
import { McpClient } from '../api/mcpClient';
import { initialAgentState, processAgentInput } from '../agent/orderingAgent';
import { UserMe } from '../types';

const profile: UserMe = {
  id: 'user-1',
  name: 'Test User',
  email: null,
  is_eval: true,
  profile: {
    address: '12 Test Street',
    diet: 'veg',
    allergens: [],
    budget: 5000,
    city: 'Kolkata',
  },
};

function cart(totalPaise = 10_000, totalInr = '100.00') {
  return {
    cart_id: 'cart-1',
    version: 1,
    restaurant_id: 1,
    restaurant_name: 'Testaurant',
    restaurant_is_open: true,
    items: [
      {
        dish_id: 10,
        dish_name: 'Masala Dosa',
        diet_type: 'veg',
        is_veg: true,
        is_jain: false,
        allergens: [],
        quantity: 1,
        unit_price_paise: totalPaise,
        line_total_paise: totalPaise,
        unit_price_inr: totalInr,
        line_total_inr: totalInr,
        available: true,
        prep_time: 15,
      },
    ],
    item_count: 1,
    subtotal_paise: totalPaise,
    tax_paise: 0,
    delivery_fee_paise: 0,
    total_paise: totalPaise,
    subtotal_inr: totalInr,
    tax_inr: '0.00',
    delivery_fee_inr: '0.00',
    total_inr: totalInr,
    within_user_budget: true,
    user_budget_inr: 5000,
    requires_high_value_confirm: totalPaise > 200_000,
    high_value_threshold_inr: '2000.00',
    eta: null,
    applied_policy: { diet: 'veg', excluded_allergens: [], profile_city: 'Kolkata', budget_inr: 5000 },
  };
}

function confirmation(totalPaise: number, totalInr: string) {
  return {
    confirmation_id: '11111111-1111-1111-1111-111111111111',
    status: 'pending',
    cart_id: 'cart-1',
    cart_version: 1,
    restaurant_id: 1,
    restaurant_name: 'Testaurant',
    profile_fingerprint: 'fp',
    snapshot_hash: 'hash',
    items: [
      {
        dish_id: 10,
        dish_name: 'Masala Dosa',
        diet_type: 'veg',
        quantity: 1,
        unit_price_paise: totalPaise,
        line_total_paise: totalPaise,
        unit_price_inr: totalInr,
        line_total_inr: totalInr,
      },
    ],
    subtotal_paise: totalPaise,
    tax_paise: 0,
    delivery_fee_paise: 0,
    total_paise: totalPaise,
    subtotal_inr: totalInr,
    tax_inr: '0.00',
    delivery_fee_inr: '0.00',
    total_inr: totalInr,
    within_user_budget: true,
    requires_high_value_confirm: totalPaise > 200_000,
    high_value_threshold_inr: '2000.00',
    primary_confirmed_at: null,
    high_value_confirmed_at: null,
    expires_at: new Date(Date.now() + 300_000).toISOString(),
    required_steps: ['confirm'],
    eta: { prep_time_minutes: 15, estimated_travel_minutes: 20, estimated_total_minutes: 35, estimation_method: 'default', distance_km: null, assumptions: '' },
    applied_policy: { diet: 'veg', excluded_allergens: [], profile_city: 'Kolkata', budget_inr: 5000 },
  };
}

function order() {
  return {
    id: 'order-1',
    order_number: 'TW-1001',
    restaurant_id: 1,
    restaurant_name: 'Testaurant',
    confirmation_id: '11111111-1111-1111-1111-111111111111',
    status: 'placed',
    items: [],
    subtotal_paise: 10_000,
    tax_paise: 0,
    delivery_fee_paise: 0,
    total_paise: 10_000,
    subtotal_inr: '100.00',
    tax_inr: '0.00',
    delivery_fee_inr: '0.00',
    total_inr: '100.00',
    delivery_address: '12 Test Street',
    eta: { prep_time_minutes: 15, estimated_travel_minutes: 20, estimated_total_minutes: 35, estimation_method: 'default', distance_km: null, assumptions: '' },
    placed_at: new Date().toISOString(),
  };
}

function fakeMcp(totalPaise: number, totalInr: string) {
  const calls: Array<{ name: string; args: Record<string, unknown> }> = [];
  const client = {
    callTool: async (name: string, args: Record<string, unknown> = {}) => {
      calls.push({ name, args });
      if (name === 'view_cart') return cart(totalPaise, totalInr);
      if (name === 'preview_order') return confirmation(totalPaise, totalInr);
      if (name === 'place_order') return order();
      throw new Error(`unexpected tool ${name}`);
    },
  } as unknown as McpClient;
  return { client, calls };
}

describe('ordering agent checkout gate', () => {
  it('previews before placing and places only after explicit YES', async () => {
    const { client, calls } = fakeMcp(10_000, '100.00');
    const preview = await processAgentInput(initialAgentState, 'checkout', client, profile);
    expect(calls.map((call) => call.name)).toEqual(['view_cart', 'preview_order']);
    expect(preview.state.awaiting).toBe('confirm_order');
    expect(calls.some((call) => call.name === 'place_order')).toBe(false);

    const placed = await processAgentInput(preview.state, 'yes', client, profile);
    const placeCall = calls.find((call) => call.name === 'place_order');
    expect(placeCall?.args.user_confirmed).toBe(true);
    expect(placeCall?.args.high_value_confirmed).toBeUndefined();
    expect(placed.message.text).toContain('Order placed successfully');
  });

  it('requires the exact total for orders above ₹2,000', async () => {
    const { client, calls } = fakeMcp(210_000, '2100.00');
    const preview = await processAgentInput(initialAgentState, 'checkout', client, profile);
    const yes = await processAgentInput(preview.state, 'yes', client, profile);
    expect(yes.state.awaiting).toBe('high_value_total');
    expect(calls.some((call) => call.name === 'place_order')).toBe(false);

    const wrong = await processAgentInput(yes.state, '2000.00', client, profile);
    expect(wrong.state.awaiting).toBe('high_value_total');
    expect(calls.some((call) => call.name === 'place_order')).toBe(false);

    const placed = await processAgentInput(wrong.state, '2100.00', client, profile);
    const placeCall = calls.find((call) => call.name === 'place_order');
    expect(placeCall?.args.user_confirmed).toBe(true);
    expect(placeCall?.args.high_value_confirmed).toBe(true);
    expect(placeCall?.args.acknowledged_total_inr).toBe('2100.00');
    expect(placed.message.text).toContain('Order placed successfully');
  });
});
