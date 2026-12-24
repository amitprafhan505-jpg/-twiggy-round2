import { describe, expect, it } from 'vitest';
import { McpClient } from '../api/mcpClient';
import { createAgentProvider } from '../agent/openaiProvider';
import { ScriptedAgentProvider } from '../agent/provider';
import { initialAgentState } from '../agent/orderingAgent';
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

function fakeMcp() {
  return {
    callTool: async (name: string) => {
      if (name === 'view_cart') {
        return {
          cart_id: 'cart-1',
          version: 1,
          restaurant_id: null,
          restaurant_name: null,
          restaurant_is_open: false,
          items: [],
          item_count: 0,
          subtotal_paise: 0,
          tax_paise: 0,
          delivery_fee_paise: 0,
          total_paise: 0,
          subtotal_inr: '0.00',
          tax_inr: '0.00',
          delivery_fee_inr: '0.00',
          total_inr: '0.00',
          within_user_budget: true,
          user_budget_inr: 5000,
          requires_high_value_confirm: false,
          high_value_threshold_inr: '2000.00',
          eta: null,
          applied_policy: { diet: 'veg', excluded_allergens: [], profile_city: 'Kolkata', budget_inr: 5000 },
        };
      }
      throw new Error(`unexpected tool ${name}`);
    },
  } as unknown as McpClient;
}

describe('agent provider', () => {
  it('defaults to the scripted provider', () => {
    const provider = createAgentProvider();
    expect(provider).toBeInstanceOf(ScriptedAgentProvider);
    expect(provider.id).toBe('scripted');
  });

  it('scripted provider delegates a turn to the ordering agent', async () => {
    const provider = new ScriptedAgentProvider();
    const result = await provider.handleTurn({
      state: initialAgentState,
      input: 'show my cart',
      mcp: fakeMcp(),
      profile,
    });
    expect(result.message.text).toContain('cart is empty');
  });
});
