// Typed calls to the backend. Types come from shared/types/api.ts, generated from the
// backend's OpenAPI schema (npm run gen:api), so a backend change breaks the build here.
import type { components } from "@shared/types/api";

type S = components["schemas"];
export type PaperSummary = S["PaperSummary"];
export type Paper = S["Paper"];
export type Note = S["Note"];
export type AddedPaper = S["AddedPaper"];
export type Hit = S["Hit"];
export type Answer = S["Answer"];
export type User = S["User"];
export type AuthStatus = S["AuthStatus"];
export type Person = S["Person"];
export type GroupSummary = S["GroupSummary"];
export type Group = S["Group"];
export type FeedItem = S["FeedItem"];
export type Invite = S["Invite"];
export type RelatedPaper = S["RelatedPaper"];
export type PaperVisibility = Paper["visibility"];
export type NoteVisibility = Note["visibility"];
export type Sharing = { visibility: PaperVisibility; group_ids: number[] };

const BASE = (import.meta.env.VITE_API_URL ?? "").replace(/\/$/, "");

/** Fired when the session ended (expired, signed out elsewhere); the app shows the sign-in screen. */
export const SIGNED_OUT = "vla:signed-out";

// The backend answers in English; the messages people can run into, in Turkish.
const TR: Record<string, string> = {
  "wrong username or password": "Kullanıcı adı ya da şifre yanlış.",
  "too many wrong passwords; try again in 15 minutes": "Çok fazla yanlış şifre. 15 dakika sonra tekrar deneyin.",
  "wrong password": "Şifre yanlış.",
  "an invite code is needed to sign up": "Kayıt için davet kodu gerekli.",
  "this invite code is not valid or was already used": "Davet kodu geçersiz ya da daha önce kullanılmış.",
  "that username is taken": "Bu kullanıcı adı alınmış.",
  "username: 2-32 characters, lowercase letters, digits, dot, dash or underscore":
    "Kullanıcı adı 2-32 karakter olmalı: küçük harf, rakam, nokta, tire ya da alt çizgi.",
  "password must be at least 10 characters": "Şifre en az 10 karakter olmalı.",
  "only an admin can invite people": "Davet kodunu yalnızca yönetici oluşturabilir.",
  "no lab member with that username": "Bu kullanıcı adıyla bir lab üyesi yok.",
  "group name is empty": "Grup adı boş olamaz.",
  "choose at least one group": "En az bir grup seçin.",
  "a private paper cannot be posted to groups": "Yalnızca size açık bir makale gruba gönderilemez.",
  "you can post only to groups you are in": "Yalnızca üyesi olduğunuz gruplara gönderebilirsiniz.",
  "only the group's owner can do this": "Bunu yalnızca grubun sahibi yapabilir.",
  "only the group's owner can remove others": "Başkalarını yalnızca grubun sahibi çıkarabilir.",
  "the owner cannot leave; delete the group instead": "Grubun sahibi gruptan çıkamaz; isterse grubu silebilir.",
  "only the person who added a paper can delete it": "Makaleyi yalnızca ekleyen kişi silebilir.",
  "only the person who added a paper can change who sees it": "Kimin göreceğini yalnızca makaleyi ekleyen değiştirebilir.",
  "paper not found": "Makale bulunamadı.",
  "group not found": "Grup bulunamadı.",
  "note is empty": "Not boş olamaz.",
  "invalid arXiv id": "Geçersiz arXiv kimliği.",
  "not a PDF file": "Bu bir PDF dosyası değil.",
  "PDF too large (50 MB max)": "PDF çok büyük (en fazla 50 MB).",
};

export function turkish(message: string): string {
  if (TR[message]) return TR[message];
  if (message.endsWith(" is already in this group")) return "Bu kişi zaten grupta.";
  if (message.endsWith(" is already in the library")) return "Bu makale zaten kütüphanede.";
  return message;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(BASE + path, { credentials: "same-origin", ...init });
  if (!r.ok) {
    let detail = r.statusText;
    try {
      const body = await r.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* not JSON */
    }
    if (r.status === 401 && !path.startsWith("/api/auth/")) window.dispatchEvent(new Event(SIGNED_OUT));
    throw new ApiError(r.status, turkish(detail));
  }
  return r.json() as Promise<T>;
}

const json = (body: unknown, method = "POST"): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  // signing in
  status: () => call<AuthStatus>("/api/auth/status"),
  login: (username: string, password: string) => call<User>("/api/auth/login", json({ username, password })),
  register: (body: { username: string; display_name: string; password: string; invite: string | null }) =>
    call<User>("/api/auth/register", json(body)),
  logout: () => call<S["Ok"]>("/api/auth/logout", { method: "POST" }),
  confirm: (password: string) => call<S["Ok"]>("/api/auth/confirm", json({ password })),
  changePassword: (old: string, next: string) => call<S["Ok"]>("/api/auth/password", json({ old, new: next })),
  invite: () => call<Invite>("/api/invites", { method: "POST" }),
  people: () => call<Person[]>("/api/people"),

  // groups
  groups: () => call<GroupSummary[]>("/api/groups"),
  group: (id: number) => call<Group>(`/api/groups/${id}`),
  createGroup: (name: string) => call<Group>("/api/groups", json({ name })),
  renameGroup: (id: number, name: string) => call<Group>(`/api/groups/${id}`, json({ name }, "PATCH")),
  deleteGroup: (id: number) => call<S["Removed"]>(`/api/groups/${id}`, { method: "DELETE" }),
  addMember: (id: number, username: string) => call<Group>(`/api/groups/${id}/members`, json({ username })),
  removeMember: (id: number, userId: number) =>
    call<S["Removed"]>(`/api/groups/${id}/members/${userId}`, { method: "DELETE" }),

  // library
  papers: (groupId?: number) => call<PaperSummary[]>(groupId ? `/api/papers?group_id=${groupId}` : "/api/papers"),
  paper: (id: number) => call<Paper>(`/api/papers/${id}`),
  related: (id: number) => call<RelatedPaper[]>(`/api/papers/${id}/related`),
  deletePaper: (id: number) => call<S["Deleted"]>(`/api/papers/${id}`, { method: "DELETE" }),
  share: (id: number, sharing: Sharing) => call<Paper>(`/api/papers/${id}/sharing`, json(sharing, "PUT")),
  uploadPdf: (form: FormData) => call<AddedPaper>("/api/papers/upload", { method: "POST", body: form }),
  addArxiv: (arxiv_id: string, sharing: Sharing) => call<AddedPaper>("/api/papers/arxiv", json({ arxiv_id, ...sharing })),
  addNote: (paperId: number, body: string, page: number | null, visibility: NoteVisibility) =>
    call<Note>(`/api/papers/${paperId}/notes`, json({ body, page, visibility })),
  deleteNote: (id: number) => call<S["Deleted"]>(`/api/notes/${id}`, { method: "DELETE" }),
  search: (q: string) => call<Hit[]>(`/api/search?q=${encodeURIComponent(q)}&k=10`),
  ask: (question: string) => call<Answer>("/api/ask", json({ question })),
  reindex: () => call<S["Reindexed"]>("/api/reindex", { method: "POST" }),
};
