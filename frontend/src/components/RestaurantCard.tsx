import { RestaurantSummary } from '../types';
import { MerchantDescription } from './ui';

interface RestaurantCardProps {
  restaurant: RestaurantSummary;
  onOpen: (restaurantId: number) => void;
}

export function RestaurantCard({ restaurant, onOpen }: RestaurantCardProps) {
  return (
    <article className={`restaurant-card${restaurant.is_open ? '' : ' closed'}`}>
      <div className="restaurant-card-top">
        <div>
          <h3>{restaurant.name}</h3>
          <p className="muted">
            {restaurant.city} · {restaurant.cuisines.length ? restaurant.cuisines.join(', ') : 'Multi-cuisine'}
          </p>
        </div>
        <div className="rating">★ {restaurant.rating.toFixed(1)}</div>
      </div>
      <MerchantDescription text={restaurant.description} compact />
      <div className="restaurant-meta">
        <span className={restaurant.is_open ? 'status-open' : 'status-closed'}>
          {restaurant.is_open ? 'Open' : 'Closed'}
        </span>
        <span>{restaurant.eta.estimated_total_minutes} min ETA</span>
        <span>{restaurant.safe_available_dish_count} safe dishes</span>
        {restaurant.excluded_by_policy_count > 0 && <span>{restaurant.excluded_by_policy_count} hidden by policy</span>}
      </div>
      <button type="button" className="button" disabled={!restaurant.is_open} onClick={() => onOpen(restaurant.id)}>
        {restaurant.is_open ? 'View menu' : 'Unavailable'}
      </button>
    </article>
  );
}
