import { create } from 'zustand';
import { persist, createJSONStorage } from 'zustand/middleware';
import type { UserResponse } from '../types/api';
import { api } from '../api/client';

/** Prefer the API's `detail` message (e.g. "Incorrect username or password"). */
export function describeError(error: unknown, fallback: string): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail) && detail[0]?.msg) return String(detail[0].msg);
  return error instanceof Error ? error.message : fallback;
}

interface AuthState {
  user: UserResponse | null;
  accessToken: string | null;
  refreshToken: string | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  error: string | null;
  roles: string[];
  permissions: Record<string, string[]>;

  /** Resolves to 'mfa' (with mfaToken set) when a second factor is required. */
  login: (username: string, password: string) => Promise<'ok' | 'mfa'>;
  completeMFALogin: (mfaToken: string, code: string) => Promise<void>;
  register: (data: { email: string; username: string; password: string; full_name?: string }) => Promise<void>;
  logout: () => Promise<void>;
  refreshAccessToken: () => Promise<void>;
  fetchMe: () => Promise<void>;
  loginWithTokens: (accessToken: string, refreshToken: string) => Promise<void>;
  fetchRolesAndPermissions: () => Promise<void>;
  clearError: () => void;
  hasPermission: (resource: string, action: string) => boolean;
  hasRole: (role: string) => boolean;
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set, get) => {
      const storeTokens = async (accessToken: string, refreshToken: string) => {
        localStorage.setItem('access_token', accessToken);
        localStorage.setItem('refresh_token', refreshToken);
        set({ accessToken, refreshToken, isAuthenticated: true, isLoading: false });
        await get().fetchMe();
        await get().fetchRolesAndPermissions();
      };

      return {
      user: null,
      accessToken: null,
      refreshToken: null,
      isAuthenticated: false,
      isLoading: false,
      error: null,
      roles: [],
      permissions: {},

      clearError: () => set({ error: null }),

      login: async (username: string, password: string) => {
        set({ isLoading: true, error: null });
        try {
          const result = await api.login(username, password);
          if ('mfa_required' in result) {
            set({ isLoading: false });
            sessionStorage.setItem('mfa_token', result.mfa_token);
            return 'mfa';
          }
          await storeTokens(result.access_token, result.refresh_token);
          return 'ok';
        } catch (error: unknown) {
          const message = describeError(error, 'Login failed');
          set({ error: message, isLoading: false, isAuthenticated: false });
          throw new Error(message);
        }
      },

      completeMFALogin: async (mfaToken: string, code: string) => {
        set({ isLoading: true, error: null });
        try {
          const tokens = await api.loginWithMFA(mfaToken, code);
          sessionStorage.removeItem('mfa_token');
          await storeTokens(tokens.access_token!, tokens.refresh_token!);
        } catch (error: unknown) {
          const message = describeError(error, 'MFA verification failed');
          set({ error: message, isLoading: false });
          throw new Error(message);
        }
      },

      register: async (data) => {
        set({ isLoading: true, error: null });
        try {
          await api.register(data);
          await get().login(data.username, data.password);
        } catch (error: unknown) {
          const message = describeError(error, 'Registration failed');
          set({ error: message, isLoading: false });
          throw new Error(message);
        }
      },

      logout: async () => {
        // Revoke the refresh-token session server-side; ignore network errors.
        const refreshToken = localStorage.getItem('refresh_token');
        if (refreshToken) {
          try {
            await api.logout(refreshToken);
          } catch {
            /* already expired or offline */
          }
        }
        localStorage.removeItem('access_token');
        localStorage.removeItem('refresh_token');
        localStorage.removeItem('user');
        set({
          user: null,
          accessToken: null,
          refreshToken: null,
          isAuthenticated: false,
          roles: [],
          permissions: {},
        });
      },

      refreshAccessToken: async () => {
        const refreshToken = localStorage.getItem('refresh_token');
        if (!refreshToken) {
          await get().logout();
          throw new Error('No refresh token');
        }
        try {
          const tokens = await api.refreshToken(refreshToken);
          localStorage.setItem('access_token', tokens.access_token);
          if (tokens.refresh_token) localStorage.setItem('refresh_token', tokens.refresh_token); // rotated
          set({ accessToken: tokens.access_token, ...(tokens.refresh_token ? { refreshToken: tokens.refresh_token } : {}) });
        } catch {
          await get().logout();
          throw new Error('Token refresh failed');
        }
      },

      loginWithTokens: (accessToken: string, refreshToken: string) => storeTokens(accessToken, refreshToken),

      fetchMe: async () => {
        try {
          const user = await api.getMe();
          set({ user });
        } catch {
          await get().logout();
        }
      },

      fetchRolesAndPermissions: async () => {
        try {
          // The user's own roles/permissions (the /users/roles list is admin-only).
          const { roles, permissions } = await api.getMyPermissions();
          set({ roles, permissions });
        } catch {
          // Ignore errors fetching roles/permissions
        }
      },

      hasPermission: (resource: string, action: string) => {
        const { permissions } = get();
        if (permissions['*']?.includes('*')) return true;
        if (permissions[resource]?.includes(action)) return true;
        if (permissions[resource]?.includes('*')) return true;
        if (permissions['*']?.includes(action)) return true;
        return false;
      },

      hasRole: (role: string) => {
        const { roles } = get();
        return roles.includes('admin') || roles.includes(role);
      },
      };
    },
    {
      name: 'auth-storage',
      storage: createJSONStorage(() => localStorage),
      partialize: (state) => ({
        user: state.user,
        accessToken: state.accessToken,
        refreshToken: state.refreshToken,
        isAuthenticated: state.isAuthenticated,
        roles: state.roles,
        permissions: state.permissions,
      }),
    }
  )
);

export const useAuth = () => {
  const { user, isAuthenticated, isLoading, error, login, loginWithTokens, completeMFALogin, register, logout, hasPermission, hasRole, clearError } = useAuthStore();
  return { user, isAuthenticated, isLoading, error, login, loginWithTokens, completeMFALogin, register, logout, hasPermission, hasRole, clearError };
};