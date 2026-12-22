import { describe, expect, it } from 'vitest';
import { parseAgentIntent } from '../agent/parser';

describe('parseAgentIntent', () => {
  it('parses restaurant search with city, cuisine, diet, allergen and budget', () => {
    const parsed = parseAgentIntent('Find veg Chinese restaurants in Kolkata under ₹500 without peanuts');
    expect(parsed.intent).toBe('search_restaurants');
    expect(parsed.city).toBe('Kolkata');
    expect(parsed.cuisine).toBe('Chinese');
    expect(parsed.vegOnly).toBe(true);
    expect(parsed.excludeAllergens).toContain('peanut');
    expect(parsed.maxDishPriceInr).toBe(500);
  });

  it('parses dish ordering with quantity and restaurant', () => {
    const parsed = parseAgentIntent('I want 2 butter chicken from Spice Route');
    expect(parsed.intent).toBe('add_dish');
    expect(parsed.quantity).toBe(2);
    expect(parsed.dishQuery).toContain('butter chicken');
    expect(parsed.restaurantQuery).toBe('spice route');
  });

  it('parses checkout, tracking and cancellation commands', () => {
    expect(parseAgentIntent('checkout').intent).toBe('checkout');
    expect(parseAgentIntent('track my order').intent).toBe('track_order');
    expect(parseAgentIntent('cancel my order').intent).toBe('cancel_order');
    expect(parseAgentIntent('show cart').intent).toBe('view_cart');
    expect(parseAgentIntent('show menu at Golden Express').intent).toBe('show_menu');
  });

  it('detects affirmative and negative replies', () => {
    expect(parseAgentIntent('yes').isAffirmative).toBe(true);
    expect(parseAgentIntent('no').isNegative).toBe(true);
    expect(parseAgentIntent('under 500').maxDishPriceInr).toBe(500);
  });
});
