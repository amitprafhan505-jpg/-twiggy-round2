import { FormEvent, useCallback, useEffect, useMemo, useState } from 'react';
import { api } from '../api/client';
import { RestaurantCard } from '../components/RestaurantCard';
import { EmptyState, ErrorState, Spinner } from '../components/ui';
import { useAuth } from '../state/AuthContext';
import { CitySummary, CuisineSummary, RestaurantListResponse, SortRestaurants } from '../types';

interface DiscoverProps {
  onOpenRestaurant: (restaurantId: number) => void;
}

export function Discover({ onOpenRestaurant }: DiscoverProps) {
  const { token, user, handleUnauthorized } = useAuth();
  const [result, setResult] = useState<RestaurantListResponse | null>(null);
  const [cities, setCities] = useState<CitySummary[]>([]);
  const [cuisines, setCuisines] = useState<CuisineSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [page, setPage] = useState(1);

  const [q, setQ] = useState('');
  const [city, setCity] = useState(user?.profile.city || '');
  const [cuisine, setCuisine] = useState('');
  const [sort, setSort] = useState<SortRestaurants>('rating');
  const [vegOnly, setVegOnly] = useState(false);
  const [jainOnly, setJainOnly] = useState(false);
  const [includeClosed, setIncludeClosed] = useState(false);
  const [maxDishPrice, setMaxDishPrice] = useState('');
  const [maxPrepTime, setMaxPrepTime] = useState('');
  const [minRating, setMinRating] = useState('');

  useEffect(() => {
    setCity(user?.profile.city || '');
  }, [user?.profile.city]);

  useEffect(() => {
    if (!token) return;
    Promise.all([api.getCities(token), api.getCuisines(token)])
      .then(([cityRows, cuisineRows]) => {
        setCities(cityRows);
        setCuisines(cuisineRows);
      })
      .catch(() => {
        // Filters still work without metadata endpoints.
      });
  }, [token]);

  const params = useMemo(
    () => ({
      city: city || undefined,
      cuisine: cuisine || undefined,
      q: q || undefined,
      include_closed: includeClosed,
      min_rating: minRating ? Number(minRating) : undefined,
      max_prep_time: maxPrepTime ? Number(maxPrepTime) : undefined,
      max_dish_price: maxDishPrice ? Number(maxDishPrice) : undefined,
      veg_only: vegOnly,
      jain_only: jainOnly,
      sort,
      page,
      page_size: 12,
    }),
    [city, cuisine, q, includeClosed, minRating, maxPrepTime, maxDishPrice, vegOnly, jainOnly, sort, page],
  );

  const load = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      setResult(await api.searchRestaurants(token, params));
    } catch (err) {
      if (err instanceof Error && 'status' in err && (err as { status?: number }).status === 401) handleUnauthorized();
      setError(err);
    } finally {
      setLoading(false);
    }
  }, [token, params, handleUnauthorized]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void load();
    }, 250);
    return () => window.clearTimeout(timer);
  }, [load]);

  const submitSearch = (event: FormEvent) => {
    event.preventDefault();
    setPage(1);
    void load();
  };

  return (
    <div className="page-grid discover-page">
      <aside className="filter-panel">
        <form onSubmit={submitSearch}>
          <h2>Find food</h2>
          <label className="field">
            <span>Search</span>
            <input value={q} onChange={(event) => setQ(event.target.value)} placeholder="Restaurant, dish, or cuisine" />
          </label>
          <label className="field">
            <span>City</span>
            <select value={city} onChange={(event) => { setCity(event.target.value); setPage(1); }}>
              <option value="">All supported cities</option>
              {(cities.length ? cities.map((item) => item.city) : ['Bhubaneswar', 'Cuttack', 'Kolkata', 'Bengaluru', 'Hyderabad', 'Delhi']).map((item) => (
                <option key={item} value={item}>{item}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Cuisine</span>
            <select value={cuisine} onChange={(event) => { setCuisine(event.target.value); setPage(1); }}>
              <option value="">All cuisines</option>
              {cuisines.map((item) => (
                <option key={item.slug} value={item.name}>{item.name}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Sort by</span>
            <select value={sort} onChange={(event) => setSort(event.target.value as SortRestaurants)}>
              <option value="rating">Top rated</option>
              <option value="prep_time">Fastest prep</option>
              <option value="eta">Lowest ETA</option>
              <option value="name">Name</option>
            </select>
          </label>
          <div className="filter-row">
            <label className="field">
              <span>Max dish ₹</span>
              <input type="number" min={1} value={maxDishPrice} onChange={(event) => setMaxDishPrice(event.target.value)} />
            </label>
            <label className="field">
              <span>Max prep min</span>
              <input type="number" min={1} max={240} value={maxPrepTime} onChange={(event) => setMaxPrepTime(event.target.value)} />
            </label>
            <label className="field">
              <span>Min rating</span>
              <input type="number" min={0} max={5} step="0.1" value={minRating} onChange={(event) => setMinRating(event.target.value)} />
            </label>
          </div>
          <div className="toggle-list">
            <label><input type="checkbox" checked={vegOnly} onChange={(event) => setVegOnly(event.target.checked)} /> Vegetarian only</label>
            <label><input type="checkbox" checked={jainOnly} onChange={(event) => setJainOnly(event.target.checked)} /> Jain only</label>
            <label><input type="checkbox" checked={includeClosed} onChange={(event) => setIncludeClosed(event.target.checked)} /> Show closed restaurants</label>
          </div>
          <button type="submit" className="button primary">Apply filters</button>
        </form>
      </aside>

      <section className="results-panel">
        <div className="results-header">
          <div>
            <h1>Restaurants</h1>
            <p className="muted">
              {result ? `${result.total} result${result.total === 1 ? '' : 's'} in ${result.city_filter || 'all cities'}` : 'Finding safe options for your profile…'}
            </p>
          </div>
          {result?.applied_policy && (
            <div className="policy-summary">
              <span>{result.applied_policy.diet}</span>
              <span>{result.applied_policy.budget_inr ? `Budget ₹${result.applied_policy.budget_inr}` : ''}</span>
              {result.applied_policy.excluded_allergens.length > 0 && <span>Avoids {result.applied_policy.excluded_allergens.join(', ')}</span>}
            </div>
          )}
        </div>

        {loading && !result ? <Spinner label="Loading restaurants…" /> : error ? <ErrorState error={error} onRetry={() => void load()} /> : !result || result.items.length === 0 ? (
          <EmptyState title="No restaurants match those filters">
            Try a broader search or adjust your dietary preferences.
          </EmptyState>
        ) : (
          <>
            <div className="restaurant-grid">
              {result.items.map((restaurant) => (
                <RestaurantCard key={restaurant.id} restaurant={restaurant} onOpen={onOpenRestaurant} />
              ))}
            </div>
            {result.total_pages > 1 && (
              <div className="pagination">
                <button type="button" className="button secondary" disabled={page <= 1} onClick={() => setPage((value) => value - 1)}>
                  Previous
                </button>
                <span>Page {result.page} of {result.total_pages}</span>
                <button type="button" className="button secondary" disabled={page >= result.total_pages} onClick={() => setPage((value) => value + 1)}>
                  Next
                </button>
              </div>
            )}
          </>
        )}
      </section>
    </div>
  );
}
