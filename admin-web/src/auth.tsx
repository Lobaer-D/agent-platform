import { createContext, useContext, useState } from 'react';
import type { ReactNode } from 'react';

import { storedUser, TOKEN_KEY, USER_KEY } from './api/client';
import type { CurrentUser } from './api/client';

interface AuthValue {
  user: CurrentUser | null;
  signIn: (token: string, user: CurrentUser) => void;
  signOut: () => void;
}

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<CurrentUser | null>(storedUser());

  const signIn = (token: string, next: CurrentUser) => {
    localStorage.setItem(TOKEN_KEY, token);
    localStorage.setItem(USER_KEY, JSON.stringify(next));
    setUser(next);
  };

  const signOut = () => {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
    setUser(null);
  };

  return (
    <AuthContext.Provider value={{ user, signIn, signOut }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error('useAuth must be used inside AuthProvider');
  return value;
}
