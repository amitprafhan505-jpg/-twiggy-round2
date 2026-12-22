import { useCallback, useEffect, useMemo, useState } from 'react';
import { api } from '../api/client';
import { DishCard } from '../components/DishCard';
import { Badge, EmptyState, ErrorState, MerchantDescription, Spinner } from '../components/ui';
import { useAuth } from '../state/AuthContext';
import { useCart } from '../state/CartContext';
import { ApiError, MenuDish, RestaurantDetail, RestaurantMenuResponse, SortMenu } from '../types';
import { dietLabel, formatInr } from '../utils';

interface RestaurantPageProps {
  restaurantId: number;
  onBack: () => void;
}

export function RestaurantPage({ restaurantId, onBack }: RestaurantPageProps) {
  const { token, handleUnauthorized } = useAuth();
  const { addItem } = useCart();
  const [detail, setDetail] = useState<RestaurantDetail | null>(null);
  const [menu, setMenu] = useState<RestaurantMenuResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [addingDishId, setAddingDishId] = useState<number | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [conflictDish, setConflictDish] = useState<MenuDish | null>(null);

  const [q, setQ] = useState('');
  const [cuisine, setCuisine] = useState('');
  const [sort, setSort] = useState<SortMenu>('rating');
  const [maxPrice, setMaxPrice] = useState('');
  const [maxSpice, setMaxSpice] = useState('');
  const [withinBudgetOnly, setWithinBudgetOnly] = useState(false);
  const [includeUnavailable, setIncludeUnavailable] = useState(false);

  const cuisineOptions = useMemo(() => {
    const names = new Set<string>();
    menu?.items.forEach((dish) => names.add(dish.cuisine));
    detail?.dish_cuisines.forEach((name) => names.add(name));
    return Array.from(names).sort();
  }, [menu, detail]);

  const load = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      const [restaurant, menuResponse] = await Promise.all([
        api.getRestaurant(token, restaurantId),
        api.getRestaurantMenu(token, restaurantId, {
          q: q || undefined,
          cuisine: cuisine || undefined,
          max_price: maxPrice ? Number(maxPrice) : undefined,
          max_spice: maxSpice ? Number(maxSpice) : undefined,
          within_budget_only: withinBudgetOnly,
          include_unavailable: includeUnavailable,
          sort,
          page_size: 100,
        }),
      ]);
      setDetail(restaurant);
      setMenu(menuResponse);
    } catch (err) {
      if (err instanceof ApiError && (err.status === 401 || err.code === 'AUTH_REQUIRED' || err.code === 'TOKEN_REVOKED')) {
        handleUnauthorized();
      }
      setError(err);
    } finally {
      setLoading(false);
    }
  }, [token, restaurantId, q, cuisine, maxPrice, maxSpice, withinBudgetOnly, includeUnavailable, sort, handleUnauthorized]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void load();
    }, 250);
    return () => window.clearTimeout(timer);
  }, [load]);

  const handleAdd = async (dish: MenuDish, replace = false) => {
    setAddingDishId(dish.id);
    setActionError(null);
    try {
      await addItem(dish.id, 1, replace);
      setConflictDish(null);
    } catch (err) {
      if (err instanceof ApiError && err.code === 'CART_RESTAURANT_CONFLICT') {
        setConflictDish(dish);
      } else {
        setActionError(err instanceof Error ? err.message : 'Unable to add that dish.');
      }
    } finally {
      setAddingDishId(null);
    }
  };

  return (
    <div className="page-grid restaurant-page">
      <section className="results-panel">
        <button type="button" className="button ghost" onClick={onBack}>← Back to restaurants</button>
        {loading && !detail ? <Spinner label="Loading restaurant…" /> : error ? <ErrorState error={error} onRetry={() => void load()} /> : detail && menu ? (
          <>
            <div className="restaurant-hero">
              <div>
                <div className="title-row">
                  <h1>{detail.name}</h1>
                  <Badge tone={detail.is_open ? 'success' : 'danger'}>{detail.is_open ? 'Open' : 'Closed'}</Badge>
                </div>
                <p className="muted">{detail.city} · {detail.address}</p>
                <p>{detail.cuisines.join(', ') || 'Multi-cuisine'} · ★ {detail.rating.toFixed(1)} · {detail.eta.estimated_total_minutes} min ETA</p>
                <MerchantDescription text={detail.description} />
              </div>
            </div>

            <div className="menu-filters">
              <label className="field">
                <span>Search menu</span>
                <input value={q} onChange={(event) => setQ(event.target.value)} placeholder="Dish or cuisine" />
              </label>
              <label className="field">
                <span>Cuisine</span>
                <select value={cuisine} onChange={(event) => setCuisine(event.target.value)}>
                  <option value="">All</option>
                  {cuisineOptions.map((name) => <option key={name} value={name}>{name}</option>)}
                </select>
              </label>
              <label className="field">
                <span>Sort</span>
                <select value={sort} onChange={(event) => setSort(event.target.value as SortMenu)}>
                  <option value="rating">Top rated</option>
                  <option value="price_asc">Price: low to high</option>
                  <option value="price_desc">Price: high to low</option>
                  <option value="prep_time">Fastest</option>
                  <option value="name">Name</option>
                </select>
              </label>
              <label className="field">
                <span>Max price ₹</span>
                <input type="number" min={1} value={maxPrice} onChange={(event) => setMaxPrice(event.target.value)} />
              </label>
              <label className="field">
                <span>Max spice</span>
                <input type="number" min={1} max={5} value={maxSpice} onChange={(event) => setMaxSpice(event.target.value)} />
              </label>
              <div className="toggle-list compact">
                <label><input type="checkbox" checked={withinBudgetOnly} onChange={(event) => setWithinBudgetOnly(event.target.checked)} /> Within my budget</label>
                <label><input type="checkbox" checked={includeUnavailable} onChange={(event) => setIncludeUnavailable(event.target.checked)} /> Show unavailable</label>
              </div>
            </div>

            {conflictDish && (
              <div className="inline-warning" role="alert">
                <span>Your cart contains items from another restaurant. Adding {conflictDish.name} will clear the current cart.</span>
                <div className="inline-actions">
                  <button type="button" className="button secondary" onClick={() => setConflictDish(null)}>Keep cart</button>
                  <button type="button" className="button primary" onClick={() => void handleAdd(conflictDish, true)}>Replace cart</button>
                </div>
              </div>
            )}
            {actionError && <div className="form-error" role="alert">{actionError}</div>}

            <div className="menu-summary">
              <span>{menu.total} dishes shown</span>
              <span>{menu.excluded_by_policy_count} hidden by your diet/allergen profile</span>
              <span>{menu.unavailable_count} unavailable</span>
              <span>Profile: {dietLabel(menu.applied_policy.diet)} · budget {formatInr(menu.applied_policy.budget_inr)}</span>
            </div>

            {menu.items.length === 0 ? (
              <EmptyState title="No dishes match these filters">Try clearing a filter or showing unavailable dishes.</EmptyState>
            ) : (
              <div className="dish-list">
                {menu.items.map((dish) => (
                  <DishCard key={dish.id} dish={dish} adding={addingDishId === dish.id} onAdd={(item) => void handleAdd(item)} />
                ))}
              </div>
            )}
          </>
        ) : null}
      </section>
    </div>
  );
}
