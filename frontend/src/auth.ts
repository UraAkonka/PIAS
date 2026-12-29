// OpenID Connect (Authorization Code + PKCE) against Keycloak (ADR-006).
// When VITE_AUTH_DISABLED=true (demo stand without Keycloak) the app runs in
// demo mode and sends X-Debug-User / X-Debug-Roles headers instead of a Bearer token.
import { User, UserManager, WebStorageStateStore } from "oidc-client-ts";

const KEYCLOAK_URL = import.meta.env.VITE_KEYCLOAK_URL || `${window.location.origin}`;
const REALM = import.meta.env.VITE_KEYCLOAK_REALM || "ias-pc";
const CLIENT_ID = import.meta.env.VITE_KEYCLOAK_CLIENT_ID || "ias-pc";
export const AUTH_DISABLED = String(import.meta.env.VITE_AUTH_DISABLED || "false") === "true";

export const userManager = new UserManager({
  authority: `${KEYCLOAK_URL}/realms/${REALM}`,
  client_id: CLIENT_ID,
  redirect_uri: `${window.location.origin}/auth/callback`,
  post_logout_redirect_uri: `${window.location.origin}/`,
  response_type: "code",
  scope: "openid profile email",
  automaticSilentRenew: true,
  userStore: new WebStorageStateStore({ store: window.sessionStorage }),
  stateStore: new WebStorageStateStore({ store: window.localStorage }),
  loadUserInfo: false,
});

let currentUser: User | null = null;

export async function initAuth(): Promise<User | null> {
  if (AUTH_DISABLED) return null;
  currentUser = await userManager.getUser();
  return currentUser;
}

export async function login(): Promise<void> {
  if (AUTH_DISABLED) return;
  await userManager.signinRedirect();
}

export async function completeLogin(): Promise<User | null> {
  if (AUTH_DISABLED) return null;
  currentUser = await userManager.signinRedirectCallback();
  return currentUser;
}

export async function logout(): Promise<void> {
  if (AUTH_DISABLED) return;
  await userManager.signoutRedirect();
}

export function getAccessToken(): string | null {
  return currentUser?.access_token ?? null;
}

function decodeJwtPayload(token: string): any {
  try {
    const parts = token.split(".");
    if (parts.length < 2) return null;
    const base64 = parts[1].replace(/-/g, "+").replace(/_/g, "/");
    const padded = base64 + "=".repeat((4 - (base64.length % 4)) % 4);
    const bytes = Uint8Array.from(atob(padded), (c) => c.charCodeAt(0));
    return JSON.parse(new TextDecoder().decode(bytes));
  } catch {
    return null;
  }
}

export function getUserRoles(): string[] {
  if (AUTH_DISABLED) return [localStorage.getItem("ias_demo_role") || "client"];
  const profile = currentUser?.profile as Record<string, any> | undefined;
  let roles = profile?.realm_access?.roles as string[] | undefined;
  if (!roles || roles.length === 0) {
    const claims = currentUser?.access_token ? decodeJwtPayload(currentUser.access_token) : null;
    roles = claims?.realm_access?.roles;
  }
  return Array.isArray(roles) ? roles : [];
}

export function getUsername(): string {
  if (AUTH_DISABLED) return localStorage.getItem("ias_demo_user") || "demo";
  return (currentUser?.profile?.preferred_username as string) || currentUser?.profile?.sub || "user";
}
