import { SortRestaurants } from '../types';

export type AgentIntent =
  | 'help'
  | 'search_restaurants'
  | 'show_menu'
  | 'add_dish'
  | 'view_cart'
  | 'checkout'
  | 'track_order'
  | 'cancel_order'
  | 'affirmative'
  | 'negative'
  | 'unknown';

export interface ParsedIntent {
  intent: AgentIntent;
  normalized: string;
  query?: string;
  dishQuery?: string;
  restaurantQuery?: string;
  dishId?: number;
  restaurantId?: number;
  quantity?: number;
  city?: string;
  cuisine?: string;
  vegOnly?: boolean;
  jainOnly?: boolean;
  excludeAllergens?: string[];
  maxDishPriceInr?: number;
  maxPrepTimeMinutes?: number;
  minRating?: number;
  sort?: SortRestaurants;
  withinBudgetOnly?: boolean;
  maxPriceInr?: number;
  maxSpice?: number;
  amountInr?: number;
  isAffirmative: boolean;
  isNegative: boolean;
}

const CITIES = ['Bhubaneswar', 'Cuttack', 'Kolkata', 'Bengaluru', 'Hyderabad', 'Delhi'];
const CUISINE_PATTERNS: Array<[RegExp, string]> = [
  [/\bsouth\s+indian\b/, 'South Indian'],
  [/\bnorth\s+indian\b/, 'North Indian'],
  [/\bstreet\s+food\b/, 'Street Food'],
  [/\bchinese\b/, 'Chinese'],
  [/\bitalian\b/, 'Italian'],
  [/\bcontinental\b/, 'Continental'],
  [/\bmughlai\b/, 'Mughlai'],
  [/\bbengali\b/, 'Bengali'],
  [/\bandhra\b/, 'Andhra'],
  [/\bcoastal\b/, 'Coastal'],
  [/\bindian\b/, 'Indian'],
];
const ALLERGEN_PATTERNS: Array<[RegExp, string]> = [
  [/\bpeanuts?\b|\bgroundnuts?\b/, 'peanut'],
  [/\bdairy\b|\bmilk\b/, 'milk'],
  [/\beggs?\b/, 'egg'],
  [/\bgluten\b|\bwheat\b|\bmaida\b|\bflour\b/, 'gluten'],
  [/\bsoy\b|\bsoya\b/, 'soy'],
  [/\bfish\b/, 'fish'],
  [/\bshellfish\b|\bprawn(s)?\b|\bshrimp(s)?\b/, 'shellfish'],
  [/\bpeanut\b/, 'peanut'],
  [/\b(tree\s+)?nuts?\b|\balmonds?\b|\bcashews?\b|\bwalnuts?\b|\bpistachios?\b/, 'tree_nut'],
  [/\bsesame\b|\btill\b/, 'sesame'],
];
const NUMBER_WORDS: Record<string, number> = {
  one: 1,
  two: 2,
  three: 3,
  four: 4,
  five: 5,
  six: 6,
  seven: 7,
  eight: 8,
  nine: 9,
  ten: 10,
};

function normalizeText(text: string): string {
  return text.toLowerCase().replace(/[₹]/g, 'inr ').replace(/\s+/g, ' ').trim();
}

function extractCity(text: string): { city?: string; rest: string } {
  for (const city of CITIES) {
    const pattern = new RegExp(`\\b${city.toLowerCase().replace(/\s+/g, '\\s+')}\\b`, 'i');
    if (pattern.test(text)) {
      return { city, rest: text.replace(pattern, ' ') };
    }
  }
  return { rest: text };
}

function extractCuisine(text: string): { cuisine?: string; rest: string } {
  for (const [pattern, name] of CUISINE_PATTERNS) {
    if (pattern.test(text)) {
      return { cuisine: name, rest: text.replace(pattern, ' ') };
    }
  }
  return { rest: text };
}

function extractAllergens(text: string): { allergens: string[]; rest: string } {
  const found = new Set<string>();
  let rest = text;
  for (const [pattern, code] of ALLERGEN_PATTERNS) {
    if (pattern.test(rest)) {
      found.add(code);
      rest = rest.replace(pattern, ' ');
    }
  }
  return { allergens: Array.from(found), rest };
}

function extractQuantity(text: string): { quantity?: number; rest: string } {
  const digit = text.match(/(?:^|\s)(\d{1,2})\s*(?:x\s*)?/);
  if (digit?.index !== undefined) {
    const qty = Number.parseInt(digit[1], 10);
    if (qty >= 1 && qty <= 50) {
      return { quantity: qty, rest: text.replace(digit[0], ' ') };
    }
  }
  const word = text.match(/(?:^|\s)(one|two|three|four|five|six|seven|eight|nine|ten)\s+/);
  if (word?.index !== undefined) {
    const qty = NUMBER_WORDS[word[1]];
    return { quantity: qty, rest: text.replace(word[0], ' ') };
  }
  const suffix = text.match(/\b(\d{1,2})x\b/);
  if (suffix) {
    const qty = Number.parseInt(suffix[1], 10);
    if (qty >= 1 && qty <= 50) return { quantity: qty, rest: text.replace(suffix[0], ' ') };
  }
  return { rest: text };
}

function extractAmount(text: string): { amount?: number; rest: string } {
  const match = text.match(/(?:under|below|within|max(?:imum)?|less than|upto|up to|around|about|budget(?: of)?)\s*(?:inr|₹|rs\.?)?\s*(\d{1,7}(?:\.\d{1,2})?)/);
  if (match?.index !== undefined) {
    const amount = Number.parseFloat(match[1]);
    if (Number.isFinite(amount)) return { amount, rest: text.replace(match[0], ' ') };
  }
  return { rest: text };
}

function extractRatingAndTime(text: string): { minRating?: number; maxPrepTime?: number; rest: string } {
  let rest = text;
  let minRating: number | undefined;
  let maxPrepTime: number | undefined;
  const rating = rest.match(/(?:rated?\s*)?(?:above|over|at least|minimum of)?\s*(\d(?:\.\d)?)\s*(?:stars?|rating)?/);
  if (rating && /(rated|rating|stars|above|over|at least)/.test(rest)) {
    minRating = Number.parseFloat(rating[1]);
    rest = rest.replace(rating[0], ' ');
  }
  const time = rest.match(/(?:under|below|within|less than|max(?:imum)?)\s*(\d{1,3})\s*(?:minutes?|mins?|min)\b/);
  if (time) {
    maxPrepTime = Number.parseInt(time[1], 10);
    rest = rest.replace(time[0], ' ');
  }
  return { minRating, maxPrepTime, rest };
}

function cleanQuery(text: string): string | undefined {
  const cleaned = text
    .replace(/\b(find|show|me|restaurants?|places?|options?|food|near|in|at|for|please|i|want|like|get|some|a|an|the|top|best|good|cheap|budget|under|below|within|max|less than|around|about|jain|veg|vegetarian|eggetarian|non-?veg|pure)\b/g, ' ')
    .replace(/[^a-z0-9\s-]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  return cleaned.length >= 2 ? cleaned.slice(0, 120) : undefined;
}

function extractDishAndRestaurant(text: string): { dishQuery?: string; restaurantQuery?: string; dishId?: number; restaurantId?: number } {
  let rest = text;
  const dishIdMatch = rest.match(/\b(?:dish|item)\s*(?:id)?\s*#?\s*(\d{1,6})\b/);
  const dishId = dishIdMatch ? Number.parseInt(dishIdMatch[1], 10) : undefined;
  if (dishIdMatch) rest = rest.replace(dishIdMatch[0], ' ');

  const restaurantIdMatch = rest.match(/\b(?:restaurant|resto)\s*(?:id)?\s*#?\s*(\d{1,6})\b/);
  const restaurantId = restaurantIdMatch ? Number.parseInt(restaurantIdMatch[1], 10) : undefined;
  if (restaurantIdMatch) rest = rest.replace(restaurantIdMatch[0], ' ');

  let dishQuery = rest;
  let restaurantQuery: string | undefined;
  const fromMatch = rest.match(/^(.*?)\b(?:from|at)\s+(.+)$/);
  if (fromMatch) {
    dishQuery = fromMatch[1];
    restaurantQuery = fromMatch[2].trim();
  }

  dishQuery = dishQuery
    .replace(/\b(i want|i would like|i'd like|i am craving|i'm craving|craving|can i have|can you get me|could i get|please|add|order|get me|give me|i need|i need to order|i want to order|i would like to order|i'd like to order)\b/g, ' ')
    .replace(/[^a-z0-9\s-]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();

  return {
    dishQuery: dishQuery.length >= 2 ? dishQuery.slice(0, 120) : undefined,
    restaurantQuery: restaurantQuery && restaurantQuery.length >= 2 ? restaurantQuery.slice(0, 120) : undefined,
    dishId,
    restaurantId,
  };
}

export function parseAgentIntent(input: string): ParsedIntent {
  const normalized = normalizeText(input);
  const affirmative = /^(yes|yeah|yep|yup|confirm|confirmed|place it|place order|go ahead|ok|okay|sure|do it|approve|approved)\b/.test(normalized);
  const negative = /^(no|nope|cancel|stop|don't|do not|not now|nevermind|never mind)\b/.test(normalized);

  const cityResult = extractCity(normalized);
  const cuisineResult = extractCuisine(cityResult.rest);
  const allergenResult = extractAllergens(cuisineResult.rest);
  const amountResult = extractAmount(allergenResult.rest);
  const ratingResult = extractRatingAndTime(amountResult.rest);
  const quantityResult = extractQuantity(ratingResult.rest);
  const rest = quantityResult.rest;

  const base: ParsedIntent = {
    intent: 'unknown',
    normalized,
    city: cityResult.city,
    cuisine: cuisineResult.cuisine,
    vegOnly: /\b(veg|vegetarian|pure veg|only veg)\b/.test(normalized) ? true : undefined,
    jainOnly: /\bjain\b/.test(normalized) ? true : undefined,
    excludeAllergens: allergenResult.allergens.length ? allergenResult.allergens : undefined,
    maxDishPriceInr: amountResult.amount,
    maxPrepTimeMinutes: ratingResult.maxPrepTime,
    minRating: ratingResult.minRating,
    amountInr: amountResult.amount,
    isAffirmative: affirmative,
    isNegative: negative,
    sort: /\bfastest|quick|prep time\b/.test(normalized)
      ? 'prep_time'
      : /\btop rated|best rated|highest rated\b/.test(normalized)
        ? 'rating'
        : undefined,
  };

  if (/\b(help|what can you do|how do you work|commands)\b/.test(normalized) || /^(hi|hello|hey|namaste)\b/.test(normalized)) {
    return { ...base, intent: 'help' };
  }
  if (/\b(cart|basket)\b/.test(normalized) && !/\b(add|order|checkout|place)\b/.test(normalized)) {
    return { ...base, intent: 'view_cart' };
  }
  if (/\bcancel\b/.test(normalized) && /\border\b/.test(normalized)) {
    return { ...base, intent: 'cancel_order' };
  }
  if (/\b(checkout|check out|place (my )?order|order this|confirm (my )?order|buy this|get this ordered)\b/.test(normalized)) {
    return { ...base, intent: 'checkout' };
  }
  if (/\b(track|tracking|where is my order|order status|delivery status|my order)\b/.test(normalized)) {
    return { ...base, intent: 'track_order' };
  }

  const menuMatch = normalized.match(/\b(?:menu|dishes?|what'?s? on the menu|show me the menu|food at|at)\b/);
  const restaurantQueryRaw = rest
    .replace(/\b(show me|show|menu|dishes?|what'?s?|on|the|at|from|please|restaurant|place|food)\b/g, ' ')
    .replace(/[^a-z0-9\s-]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  if (menuMatch && /\b(menu|dishes?|what'?s? on)\b/.test(normalized)) {
    const extracted = extractDishAndRestaurant(restaurantQueryRaw);
    return {
      ...base,
      intent: 'show_menu',
      restaurantQuery: extracted.restaurantQuery || (restaurantQueryRaw.length >= 2 ? restaurantQueryRaw.slice(0, 120) : undefined),
      restaurantId: extracted.restaurantId,
      query: cleanQuery(rest),
    };
  }

  const addIntent = /\b(add|order|want|like|get me|craving|crave|need|have|buy|book|place)\b/.test(normalized);
  if (addIntent) {
    const extracted = extractDishAndRestaurant(rest);
    return {
      ...base,
      intent: 'add_dish',
      dishQuery: extracted.dishQuery,
      restaurantQuery: extracted.restaurantQuery,
      dishId: extracted.dishId,
      restaurantId: extracted.restaurantId,
      quantity: quantityResult.quantity || 1,
      withinBudgetOnly: amountResult.amount ? true : undefined,
      maxPriceInr: amountResult.amount,
    };
  }

  const searchIntent = /\b(find|search|show|restaurants?|places?|options?|near|hungry|eat|food)\b/.test(normalized);
  if (searchIntent || cityResult.city || cuisineResult.cuisine || allergenResult.allergens.length) {
    return {
      ...base,
      intent: 'search_restaurants',
      query: cleanQuery(rest),
      withinBudgetOnly: amountResult.amount ? true : undefined,
    };
  }

  if (affirmative) return { ...base, intent: 'affirmative' };
  if (negative) return { ...base, intent: 'negative' };

  return base;
}
