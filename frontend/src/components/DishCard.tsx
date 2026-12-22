import { MenuDish } from '../types';
import { dietLabel, formatInr, spiceLabel } from '../utils';
import { Badge, MerchantDescription } from './ui';

interface DishCardProps {
  dish: MenuDish;
  onAdd: (dish: MenuDish) => void;
  adding?: boolean;
}

export function DishCard({ dish, onAdd, adding = false }: DishCardProps) {
  const canAdd = dish.orderable && dish.available;
  return (
    <article className={`dish-card${canAdd ? '' : ' unavailable'}`}>
      <div className="dish-card-main">
        <div className="dish-title-row">
          <h4>{dish.name}</h4>
          <strong>{formatInr(dish.price_inr)}</strong>
        </div>
        <div className="dish-badges">
          <Badge tone={dish.is_veg ? 'success' : 'danger'}>{dietLabel(dish.diet_type)}</Badge>
          {dish.is_jain && <Badge tone="info">Jain</Badge>}
          <Badge tone="neutral">{spiceLabel(dish.spice_level)}</Badge>
          <Badge tone="neutral">★ {dish.rating.toFixed(1)}</Badge>
          <Badge tone="neutral">{dish.eta.estimated_total_minutes} min</Badge>
        </div>
        {dish.allergens.length > 0 && <p className="muted">Contains: {dish.allergens.join(', ')}</p>}
        <MerchantDescription text={dish.description} compact />
        {!canAdd && (
          <p className="unavailable-reason">
            {dish.available ? 'Not orderable for your profile.' : 'Currently unavailable.'}
            {dish.non_orderable_reasons.length > 0 && ` ${dish.non_orderable_reasons.join(' ')}`}
          </p>
        )}
        {!dish.within_user_budget && <p className="unavailable-reason">Estimated order total is above your budget.</p>}
      </div>
      <button type="button" className="button" disabled={!canAdd || adding} onClick={() => onAdd(dish)}>
        {adding ? 'Adding…' : canAdd ? 'Add to cart' : 'Unavailable'}
      </button>
    </article>
  );
}
