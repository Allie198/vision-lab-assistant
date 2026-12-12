// The old platform's request helpers, for the Machines page. Calls go to /api/monitor/* on our backend,
// which signs who is calling and passes them to the monitoring service.
import { SIGNED_OUT } from "@/api/client";
import { REAUTH } from "@/features/auth/AccountMenu";

import { serverText } from "./i18n";

const BASE = (import.meta.env.VITE_API_URL ?? "").replace(/\/$/, "");

export class ApiError extends Error {
  /** `raw` is the text the server sent; `message` is in Turkish when we know it. */
  status: number;
  raw: string;
  constructor(status: number, message: string, raw = message) {
    super(message);
    this.status = status;
    this.raw = raw;
  }
}

async function errorOf(r: Response): Promise<ApiError> {
  let msg = `${r.status}`;
  try {
    const body = await r.json();
    msg = typeof body.detail === "string" ? body.detail
      : Array.isArray(body.detail) ? body.detail.map((d: { msg: string }) => d.msg).join("; ")
      : msg;
  } catch { /* keep the status */ }
  if (r.status === 401) window.dispatchEvent(new Event(SIGNED_OUT));
  if (r.status === 403 && msg.startsWith("log in again")) window.dispatchEvent(new Event(REAUTH));
  return new ApiError(r.status, serverText(msg), msg);
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`${BASE}/api${path}`, { credentials: "same-origin", ...init });
  if (!r.ok) throw await errorOf(r);
  return r.json() as Promise<T>;
}

export const jsonBody = (body: unknown, method = "POST"): RequestInit =>
  ({ method, headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
