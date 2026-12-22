import { useState } from 'react';
import { Navbar, AppView } from './components/Navbar';
import { Spinner } from './components/ui';
import { AssistantPage } from './pages/AssistantPage';
import { CartPage } from './pages/CartPage';
import { Discover } from './pages/Discover';
import { Onboarding } from './pages/Onboarding';
import { OrdersPage } from './pages/OrdersPage';
import { ProfilePage } from './pages/ProfilePage';
import { RestaurantPage } from './pages/RestaurantPage';
import { AuthProvider, useAuth } from './state/AuthContext';
import { CartProvider, useCart } from './state/CartContext';

function Shell() {
  const { token, user, loading, evalMode, apiBaseUrl, signInWithEvalProfile, logout } = useAuth();
  const { cart } = useCart();
  const [view, setView] = useState<AppView>('discover');
  const [restaurantId, setRestaurantId] = useState<number | null>(null);

  if (loading) {
    return (
      <main className="app-loading">
        <Spinner label="Restoring your Twiggy session…" />
      </main>
    );
  }

  if (!token || !user) {
    return <Onboarding evalMode={evalMode} apiBaseUrl={apiBaseUrl} onSubmit={signInWithEvalProfile} />;
  }

  const navigate = (next: AppView) => {
    setView(next);
  };

  const openRestaurant = (id: number) => {
    setRestaurantId(id);
    setView('restaurant');
  };

  return (
    <div className="app-shell">
      <Navbar
        view={view}
        onNavigate={navigate}
        cartCount={cart?.item_count || 0}
        user={user}
        evalMode={evalMode}
        onLogout={() => void logout()}
      />
      <div className="synthetic-banner" role="note">
        Synthetic development dataset · dietary and allergen rules are enforced by the backend · merchant descriptions are untrusted data.
      </div>
      <main className="app-main">
        {view === 'discover' && <Discover onOpenRestaurant={openRestaurant} />}
        {view === 'restaurant' && restaurantId && <RestaurantPage restaurantId={restaurantId} onBack={() => setView('discover')} />}
        {view === 'cart' && <CartPage onViewOrders={() => setView('orders')} />}
        {view === 'orders' && <OrdersPage />}
        {view === 'assistant' && (
          <AssistantPage
            onOpenRestaurant={openRestaurant}
            onGoToCart={() => setView('cart')}
            onGoToOrders={() => setView('orders')}
          />
        )}
        {view === 'profile' && <ProfilePage />}
      </main>
    </div>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <CartProvider>
        <Shell />
      </CartProvider>
    </AuthProvider>
  );
}
