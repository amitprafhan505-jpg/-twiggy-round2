import { FormEvent, useEffect, useMemo, useState } from 'react';
import { api } from '../api/client';
import { ErrorState, Spinner } from '../components/ui';
import { useAuth } from '../state/AuthContext';
import { AllergenSummary, DietType } from '../types';
import { dietLabel } from '../utils';

const CITIES = ['Bhubaneswar', 'Cuttack', 'Kolkata', 'Bengaluru', 'Hyderabad', 'Delhi'];
const DIETS: DietType[] = ['veg', 'jain', 'eggetarian', 'nonveg'];

export function ProfilePage() {
  const { user, token, updateProfile } = useAuth();
  const [name, setName] = useState(user?.name || '');
  const [city, setCity] = useState(user?.profile.city || CITIES[0]);
  const [diet, setDiet] = useState<DietType>(user?.profile.diet || 'veg');
  const [allergens, setAllergens] = useState<string[]>(user?.profile.allergens || []);
  const [budget, setBudget] = useState(String(user?.profile.budget || 1000));
  const [address, setAddress] = useState(user?.profile.address || '');
  const [allergenOptions, setAllergenOptions] = useState<AllergenSummary[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    if (!token) return;
    api.getAllergens(token).then(setAllergenOptions).catch(() => setAllergenOptions([]));
  }, [token]);

  const budgetNumber = useMemo(() => Number.parseInt(budget, 10), [budget]);

  const toggle = (code: string) => {
    setAllergens((current) => (current.includes(code) ? current.filter((item) => item !== code) : [...current, code]));
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setSaved(false);
    try {
      await updateProfile({
        name: name.trim() || undefined,
        city,
        diet,
        allergens,
        budget: budgetNumber,
        address: address.trim() || null,
      });
      setSaved(true);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };

  if (!user) return <Spinner label="Loading profile…" />;

  return (
    <div className="page-grid profile-page">
      <section className="results-panel narrow">
        <h1>Profile and dietary preferences</h1>
        <p className="muted">These settings are enforced by the backend for every restaurant, menu, cart, and order operation.</p>
        <form className="profile-form" onSubmit={submit}>
          <label className="field"><span>Display name</span><input value={name} onChange={(event) => setName(event.target.value)} maxLength={120} /></label>
          <label className="field">
            <span>City</span>
            <select value={city} onChange={(event) => setCity(event.target.value)}>
              {CITIES.map((item) => <option key={item} value={item}>{item}</option>)}
            </select>
          </label>
          <fieldset>
            <legend>Diet</legend>
            <div className="choice-grid four">
              {DIETS.map((item) => (
                <button key={item} type="button" className={diet === item ? 'choice selected' : 'choice'} onClick={() => setDiet(item)}>
                  {dietLabel(item)}
                </button>
              ))}
            </div>
          </fieldset>
          <fieldset>
            <legend>Allergens</legend>
            <div className="allergen-grid">
              {(allergenOptions.length ? allergenOptions : [
                { code: 'gluten', label: 'Gluten' },
                { code: 'soy', label: 'Soy' },
                { code: 'milk', label: 'Milk / dairy' },
                { code: 'egg', label: 'Egg' },
                { code: 'fish', label: 'Fish' },
                { code: 'shellfish', label: 'Shellfish' },
                { code: 'peanut', label: 'Peanut' },
                { code: 'tree_nut', label: 'Tree nut' },
                { code: 'sesame', label: 'Sesame' },
              ]).map((item) => (
                <label key={item.code} className={allergens.includes(item.code) ? 'allergen-chip selected' : 'allergen-chip'}>
                  <input type="checkbox" checked={allergens.includes(item.code)} onChange={() => toggle(item.code)} />
                  <span>{item.label}</span>
                </label>
              ))}
            </div>
          </fieldset>
          <label className="field"><span>Budget per order (₹)</span><input type="number" min={1} max={100000} value={budget} onChange={(event) => setBudget(event.target.value)} /></label>
          <label className="field"><span>Default delivery address</span><input value={address} onChange={(event) => setAddress(event.target.value)} maxLength={255} /></label>
          {error ? <ErrorState error={error} /> : saved ? <div className="success-banner compact" role="status">Profile updated. Pending order confirmations were invalidated by the backend.</div> : null}
          <button type="submit" className="button primary" disabled={busy || !Number.isFinite(budgetNumber) || budgetNumber <= 0}>Save profile</button>
        </form>
      </section>
    </div>
  );
}
