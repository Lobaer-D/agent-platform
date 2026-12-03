import axios from 'axios';

export const TOKEN_KEY = 'ap_token';
export const USER_KEY = 'ap_user';

export interface CurrentUser {
  id: string;
  username: string;
  display_name: string;
  role: 'admin' | 'user';
}

export const api = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || '',
});

api.interceptors.request.use((config) => {
  const token = localStorage.getItem(TOKEN_KEY);
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      localStorage.removeItem(TOKEN_KEY);
      localStorage.removeItem(USER_KEY);
      const loginPath = `${import.meta.env.BASE_URL}login`.replace('//', '/');
      if (!window.location.pathname.startsWith(loginPath)) {
        window.location.href = loginPath;
      }
    }
    return Promise.reject(error);
  },
);

export function storedUser(): CurrentUser | null {
  try {
    const raw = localStorage.getItem(USER_KEY);
    return raw ? (JSON.parse(raw) as CurrentUser) : null;
  } catch {
    return null;
  }
}

export function errorMessage(error: unknown): string {
  const e = error as {
    response?: { data?: { detail?: unknown } };
    message?: string;
  };
  const detail = e.response?.data?.detail;
  return typeof detail === 'string' ? detail : e.message ?? '请求失败';
}
