"use client";

import type { AuthResponse, AuthUser } from "@/types/auth";

const TOKEN_KEY = "rag-auth-token:v1";
const USER_KEY = "rag-auth-user:v1";
export const AUTH_EXPIRED_EVENT = "rag:auth-expired";

const LEGACY_KEYS = [
  "rag-conversations:v1",
  "rag-active-conversation",
  "rag-selected-document:v1",
];

export function getAuthToken() {
  if (typeof window === "undefined") return "";
  try {
    return window.localStorage.getItem(TOKEN_KEY) || "";
  } catch {
    return "";
  }
}

export function getStoredAuthUser(): AuthUser | null {
  if (typeof window === "undefined") return null;
  try {
    const value = window.localStorage.getItem(USER_KEY);
    if (!value) return null;
    const user = JSON.parse(value) as Partial<AuthUser>;
    if (
      typeof user.id !== "string" ||
      typeof user.username !== "string" ||
      typeof user.display_name !== "string" ||
      typeof user.role !== "string"
    ) {
      return null;
    }
    return user as AuthUser;
  } catch {
    return null;
  }
}

export function setAuthSession(response: AuthResponse) {
  removeLegacyBrowserData();
  window.localStorage.setItem(TOKEN_KEY, response.token);
  window.localStorage.setItem(USER_KEY, JSON.stringify(response.user));
}

export function clearAuthSession() {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.removeItem(TOKEN_KEY);
    window.localStorage.removeItem(USER_KEY);
  } catch {
    // The React state is cleared as well, even when storage is unavailable.
  }
}

export function userStorageKey(base: string) {
  const user = getStoredAuthUser();
  return user ? `${base}:${user.id}` : `${base}:signed-out`;
}

export function clearUserBrowserData(userId: string) {
  if (typeof window === "undefined") return;
  try {
    const suffix = `:${userId}`;
    const keys = Array.from({ length: window.localStorage.length }, (_, index) =>
      window.localStorage.key(index),
    ).filter((key): key is string => Boolean(key));
    keys.forEach((key) => {
      if (key.endsWith(suffix)) window.localStorage.removeItem(key);
    });
    removeLegacyBrowserData();
  } catch {
    // Server-side isolation does not depend on browser cache cleanup.
  }
}

function removeLegacyBrowserData() {
  if (typeof window === "undefined") return;
  try {
    LEGACY_KEYS.forEach((key) => window.localStorage.removeItem(key));
    const keys = Array.from({ length: window.localStorage.length }, (_, index) =>
      window.localStorage.key(index),
    ).filter((key): key is string => Boolean(key));
    keys.forEach((key) => {
      if (key.startsWith("rag-chat-outbox:") && key.split(":").length === 2) {
        window.localStorage.removeItem(key);
      }
    });
  } catch {
    // Ignore unavailable browser storage.
  }
}
