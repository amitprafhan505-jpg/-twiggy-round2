import { FormEvent, useMemo, useState } from 'react';
import { DietType, OnboardingInput } from '../types';
import { dietLabel } from '../utils';
import { Badge } from '../components/ui';

const CITIES = ['Bhubaneswar', 'Cuttack', 'Kolkata', 'Bengaluru', 'Hyderabad', 'Delhi'];
const DIETS: DietType[] = ['veg', 'jain', 'eggetarian', 'nonveg'];
const ALLERGENS = [
  { code: 'gluten', label: 'Gluten' },
  { code: 'soy', label: 'Soy' },
  { code: 'milk', label: 'Milk / dairy' },
  { code: 'egg', label: 'Egg' },
  { code: 'fish', label: 'Fish' },
  { code: 'shellfish', label: 'Shellfish' },
  { code: 'peanut', label: 'Peanut' },
  { code: 'tree_nut', label: 'Tree nut' },
  { code: 'sesame', label: 'Sesame' },
];

interface OnboardingProps {
  evalMode: boolean;
  apiBaseUrl: string;
  onSubmit: (input: OnboardingInput) => Promise<void>;
}

export function Onboarding({ evalMode, apiBaseUrl, onSubmit }: OnboardingProps) {
  const [city, setCity] = useState(CITIES[0]);
  const [diet, setDiet] = useState<DietType>('veg');
  const [allergens, setAllergens] = useState<string[]>([]);
  const [budget, setBudget] = useState('1000');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const budgetNumber = useMemo(() => Number.parseInt(budget, 10), [budget]);
  const budgetValid = Number.isFinite(budgetNumber) && budgetNumber > 0 && budgetNumber <= 100_000;

  const toggleAllergen = (code: string) => {
    setAllergens((current) => (current.includes(code) ? current.filter((item) => item !== code) : [...current, code]));
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!budgetValid) {
      setError('Enter a budget between ₹1 and ₹100,000.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await onSubmit({ diet, allergens, city, budget: budgetNumber });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to create your session.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="onboarding-page">
      <section className="onboarding-card">
        <div className="onboarding-hero">
          <span className="brand-mark large">T</span>
          <h1>Twiggy</h1>
          <p>Safe, personalised food ordering across six Indian cities.</p>
          {evalMode && <Badge tone="info">Evaluation mode</Badge>}
        </div>

        <form className="onboarding-form" onSubmit={submit}>
          <fieldset>
            <legend>Choose your city</legend>
            <div className="choice-grid">
              {CITIES.map((item) => (
                <button
                  key={item}
                  type="button"
                  className={city === item ? 'choice selected' : 'choice'}
                  onClick={() => setCity(item)}
                >
                  {item}
                </button>
              ))}
            </div>
          </fieldset>

          <fieldset>
            <legend>Dietary preference</legend>
            <div className="choice-grid four">
              {DIETS.map((item) => (
                <button key={item} type="button" className={diet === item ? 'choice selected' : 'choice'} onClick={() => setDiet(item)}>
                  {dietLabel(item)}
                </button>
              ))}
            </div>
          </fieldset>

          <fieldset>
            <legend>Allergens to avoid</legend>
            <div className="allergen-grid">
              {ALLERGENS.map((item) => (
                <label key={item.code} className={allergens.includes(item.code) ? 'allergen-chip selected' : 'allergen-chip'}>
                  <input type="checkbox" checked={allergens.includes(item.code)} onChange={() => toggleAllergen(item.code)} />
                  <span>{item.label}</span>
                </label>
              ))}
            </div>
          </fieldset>

          <label className="field">
            <span>Budget per order (₹)</span>
            <input
              type="number"
              min={1}
              max={100000}
              value={budget}
              onChange={(event) => setBudget(event.target.value)}
              required
            />
          </label>

          {error && <div className="form-error" role="alert">{error}</div>}

          <button type="submit" className="button primary large" disabled={busy || !budgetValid}>
            {busy ? 'Creating secure session…' : 'Start ordering'}
          </button>
          <p className="muted small">Connected to {apiBaseUrl}. Your session token is stored only for this browser tab.</p>
        </form>
      </section>
    </main>
  );
}
