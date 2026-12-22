import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { OrderConfirmModal } from '../components/OrderConfirmModal';
import { ConfirmationResponse } from '../types';

function confirmation(totalPaise: number, totalInr: string, requiresHighValue: boolean): ConfirmationResponse {
  return {
    confirmation_id: 'conf-1',
    status: 'pending',
    cart_id: 'cart-1',
    cart_version: 1,
    restaurant_id: 1,
    restaurant_name: 'Testaurant',
    profile_fingerprint: 'fp',
    snapshot_hash: 'hash',
    items: [
      {
        dish_id: 1,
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
    requires_high_value_confirm: requiresHighValue,
    high_value_threshold_inr: '2000.00',
    primary_confirmed_at: null,
    high_value_confirmed_at: null,
    expires_at: new Date(Date.now() + 300_000).toISOString(),
    required_steps: ['confirm'],
    eta: { prep_time_minutes: 15, estimated_travel_minutes: 20, estimated_total_minutes: 35, estimation_method: 'default', distance_km: null, assumptions: '' },
    applied_policy: { diet: 'veg', excluded_allergens: [], profile_city: 'Kolkata', budget_inr: 5000 },
  };
}

describe('OrderConfirmModal', () => {
  it('requires explicit primary confirmation for standard orders', () => {
    const onPlace = vi.fn();
    render(<OrderConfirmModal confirmation={confirmation(10_000, '100.00', false)} busy={false} error={null} onClose={() => {}} onPlace={onPlace} />);
    const button = screen.getByRole('button', { name: 'Place order' });
    expect(button).toBeDisabled();
    fireEvent.click(screen.getByRole('checkbox'));
    expect(button).toBeEnabled();
    fireEvent.click(button);
    expect(onPlace).toHaveBeenCalledWith(null);
  });

  it('requires exact total acknowledgement above ₹2,000', () => {
    const onPlace = vi.fn();
    render(<OrderConfirmModal confirmation={confirmation(210_000, '2100.00', true)} busy={false} error={null} onClose={() => {}} onPlace={onPlace} />);
    const button = screen.getByRole('button', { name: 'Place order' });
    const checkboxes = screen.getAllByRole('checkbox');
    fireEvent.click(checkboxes[0]);
    expect(button).toBeDisabled();

    const totalInput = screen.getByPlaceholderText('2100.00');
    fireEvent.change(totalInput, { target: { value: '2000.00' } });
    expect(checkboxes[1]).toBeDisabled();
    expect(button).toBeDisabled();

    fireEvent.change(totalInput, { target: { value: '2100.00' } });
    fireEvent.click(checkboxes[1]);
    expect(button).toBeEnabled();
    fireEvent.click(button);
    expect(onPlace).toHaveBeenCalledWith('2100.00');
  });
});
