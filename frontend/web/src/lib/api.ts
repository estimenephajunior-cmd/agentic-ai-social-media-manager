export type SessionUser = { id: number; email: string; is_admin: boolean; timezone: string; daily_text_limit: number; daily_image_limit: number };

// Keep private previews on the same origin so the browser sends its session.
export function apiBaseUrl() {
  return "/api/backend";
}

export function mediaPreviewUrl(value: string): string {
  try {
    const path = new URL(value, "https://preview.invalid").pathname;
    if (path.startsWith("/media-files/")) return `${apiBaseUrl()}${path}`;
  } catch { /* The image element will show its fallback. */ }
  return value;
}

let currentUser: Promise<SessionUser> | null = null;
export function clearSessionCache() { currentUser = null; }

async function sessionUser(): Promise<SessionUser> {
  if (!currentUser) {
    currentUser = fetch("/api/backend/auth/me", { credentials: "same-origin", cache: "no-store" })
      .then(async (res) => {
        if (!res.ok) throw new Error("Sign in required");
        return res.json() as Promise<SessionUser>;
      }).catch((error: unknown) => { currentUser = null; throw error; });
  }
  return currentUser;
}

async function request<T>(path: string, init?: RequestInit, body?: unknown): Promise<T> {
  const url = new URL(path.startsWith("/") ? path : `/${path}`, "http://internal");
  // Existing UI callers send a demo ID; derive actual ownership from the verified session.
  if (url.searchParams.has("user_id") || (body && typeof body === "object" && "user_id" in body)) {
    const user = await sessionUser();
    if (url.searchParams.has("user_id")) url.searchParams.set("user_id", String(user.id));
    if (body && typeof body === "object" && "user_id" in body) body = { ...body, user_id: user.id };
  }
  const res = await fetch(`/api/backend${url.pathname}${url.search}`, {
    ...init, credentials: "same-origin", cache: "no-store",
    headers: { "content-type": "application/json", ...(init?.headers || {}) },
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  });
  if (!res.ok) {
    if (res.status === 401) clearSessionCache();
    const text = await res.text().catch(() => "");
    throw new Error(`API ${res.status}: ${text || res.statusText}`);
  }
  return res.json() as Promise<T>;
}

export const apiGetJson = <T>(path: string, init?: RequestInit) => request<T>(path, init);
export const apiPostJson = <T>(path: string, body: unknown, init?: RequestInit) => request<T>(path, { method: "POST", ...init }, body);
export const apiPatchJson = <T>(path: string, body: unknown, init?: RequestInit) => request<T>(path, { method: "PATCH", ...init }, body);
export const apiDeleteJson = <T>(path: string, init?: RequestInit) => request<T>(path, { method: "DELETE", ...init });
