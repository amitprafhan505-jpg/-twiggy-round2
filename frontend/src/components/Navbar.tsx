import { UserMe } from '../types';
import { dietLabel } from '../utils';

export type AppView = 'discover' | 'restaurant' | 'cart' | 'orders' | 'assistant' | 'profile';

interface NavbarProps {
  view: AppView;
  onNavigate: (view: AppView) => void;
  cartCount: number;
  user: UserMe;
  evalMode: boolean;
  onLogout: () => void;
}

const NAV_ITEMS: Array<{ id: AppView; label: string }> = [
  { id: 'discover', label: 'Discover' },
  { id: 'assistant', label: 'Assistant' },
  { id: 'cart', label: 'Cart' },
  { id: 'orders', label: 'Orders' },
  { id: 'profile', label: 'Profile' },
];

export function Navbar({ view, onNavigate, cartCount, user, evalMode, onLogout }: NavbarProps) {
  return (
    <header className="navbar">
      <div className="navbar-inner">
        <button type="button" className="brand" onClick={() => onNavigate('discover')}>
          <span className="brand-mark">T</span>
          <span>Twiggy</span>
        </button>
        <nav className="nav-links" aria-label="Primary">
          {NAV_ITEMS.map((item) => (
            <button
              key={item.id}
              type="button"
              className={view === item.id ? 'nav-link active' : 'nav-link'}
              onClick={() => onNavigate(item.id)}
            >
              {item.label}
              {item.id === 'cart' && cartCount > 0 && <span className="cart-count">{cartCount}</span>}
            </button>
          ))}
        </nav>
        <div className="user-chip">
          <div>
            <strong>{user.name || 'Twiggy user'}</strong>
            <small>
              {user.profile.city} · {dietLabel(user.profile.diet)}
            </small>
          </div>
          {evalMode && <span className="badge badge-info">Eval session</span>}
          <button type="button" className="button ghost" onClick={onLogout}>
            Sign out
          </button>
        </div>
      </div>
    </header>
  );
}
