import { DietType, MoneyValue } from './types';

export function toInrNumber(value: MoneyValue | null | undefined): number {
  if (value === null || value === undefined) return 0;
  if (typeof value === 'number') return value;
  const parsed = Number.parseFloat(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

export function formatInr(value: MoneyValue | number | null | undefined): string {
  const amount = toInrNumber(value as MoneyValue | null | undefined);
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: amount % 1 === 0 ? 0 : 2,
  }).format(amount);
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat('en-IN', {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date);
}

export function dietLabel(diet: DietType | string): string {
  switch (diet) {
    case 'veg':
      return 'Veg';
    case 'jain':
      return 'Jain';
    case 'eggetarian':
      return 'Eggetarian';
    case 'nonveg':
      return 'Non-Veg';
    default:
      return diet;
  }
}

export function spiceLabel(level: number): string {
  return `Spice ${Math.max(0, Math.min(5, level))}/5`;
}

export function safeList(values: string[] | null | undefined): string {
  return values && values.length ? values.join(', ') : 'None selected';
}
