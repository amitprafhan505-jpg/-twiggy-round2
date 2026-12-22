import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { api } from '../api/client';
import { useAuth } from './AuthContext';
import { ApiError, CartResponse } from '../types';

interface CartContextValue {
  cart: CartResponse | null;
  loading: boolean;
  error: string | null;
  refreshCart: () => Promise<CartResponse | null>;
  addItem: (dishId: number, quantity?: number, replace?: boolean) => Promise<CartResponse>;
  updateQuantity: (dishId: number, quantity: number) => Promise<CartResponse>;
  removeItem: (dishId: number) => Promise<CartResponse>;
  clearCart: () => Promise<void>;
}

const CartContext = createContext<CartContextValue | null>(null);

export function CartProvider({ children }: { children: ReactNode }) {
  const { token, handleUnauthorized } = useAuth();
  const [cart, setCart] = useState<CartResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refreshCart = useCallback(async () => {
    if (!token) {
      setCart(null);
      return null;
    }
    setLoading(true);
    setError(null);
    try {
      const next = await api.getCart(token);
      setCart(next);
      return next;
    } catch (err) {
      if (err instanceof ApiError && (err.status === 401 || err.code === 'AUTH_REQUIRED' || err.code === 'TOKEN_REVOKED')) {
        handleUnauthorized();
        return null;
      }
      setError(err instanceof Error ? err.message : 'Unable to load cart.');
      return null;
    } finally {
      setLoading(false);
    }
  }, [token, handleUnauthorized]);

  useEffect(() => {
    void refreshCart();
  }, [refreshCart]);

  const runMutation = useCallback(
    async (operation: () => Promise<CartResponse>) => {
      const next = await operation();
      setCart(next);
      setError(null);
      return next;
    },
    [],
  );

  const addItem = useCallback(
    (dishId: number, quantity = 1, replace = false) => {
      if (!token) return Promise.reject(new ApiError(401, 'AUTH_REQUIRED', 'You must be signed in.'));
      return runMutation(() => api.addCartItem(token, dishId, quantity, replace));
    },
    [token, runMutation],
  );

  const updateQuantity = useCallback(
    (dishId: number, quantity: number) => {
      if (!token) return Promise.reject(new ApiError(401, 'AUTH_REQUIRED', 'You must be signed in.'));
      return runMutation(() => api.updateCartItem(token, dishId, quantity));
    },
    [token, runMutation],
  );

  const removeItem = useCallback(
    (dishId: number) => {
      if (!token) return Promise.reject(new ApiError(401, 'AUTH_REQUIRED', 'You must be signed in.'));
      return runMutation(() => api.removeCartItem(token, dishId));
    },
    [token, runMutation],
  );

  const clearCart = useCallback(async () => {
    if (!token) return;
    await api.clearCart(token);
    await refreshCart();
  }, [token, refreshCart]);

  const value = useMemo<CartContextValue>(
    () => ({ cart, loading, error, refreshCart, addItem, updateQuantity, removeItem, clearCart }),
    [cart, loading, error, refreshCart, addItem, updateQuantity, removeItem, clearCart],
  );

  return <CartContext.Provider value={value}>{children}</CartContext.Provider>;
}

export function useCart(): CartContextValue {
  const context = useContext(CartContext);
  if (!context) throw new Error('useCart must be used within CartProvider');
  return context;
}
