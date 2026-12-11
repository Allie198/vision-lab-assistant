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
export type MachineStatus = S["MachineStatus"];
export type GpuStatus = S["GpuStatus"];
export type FreeGpu = S["FreeGpu"];

const BASE = (import.meta.env.VITE_API_URL ?? "").replace(/\/$/, "");

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(BASE + path, init);
  if (!r.ok) {
    let detail = r.statusText;
    try {
      const body = await r.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* not JSON */
    }
    throw new ApiError(r.status, detail);
  }
  return r.json() as Promise<T>;
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  papers: () => call<PaperSummary[]>("/api/papers"),
  paper: (id: number) => call<Paper>(`/api/papers/${id}`),
  deletePaper: (id: number) => call<S["Deleted"]>(`/api/papers/${id}`, { method: "DELETE" }),
  uploadPdf: (form: FormData) => call<AddedPaper>("/api/papers/upload", { method: "POST", body: form }),
  addArxiv: (arxiv_id: string) => call<AddedPaper>("/api/papers/arxiv", json({ arxiv_id })),
  addNote: (paperId: number, body: string, page: number | null) =>
    call<Note>(`/api/papers/${paperId}/notes`, json({ body, page })),
  deleteNote: (id: number) => call<S["Deleted"]>(`/api/notes/${id}`, { method: "DELETE" }),
  search: (q: string) => call<Hit[]>(`/api/search?q=${encodeURIComponent(q)}&k=10`),
  ask: (question: string) => call<Answer>("/api/ask", json({ question })),
  reindex: () => call<S["Reindexed"]>("/api/reindex", { method: "POST" }),
  machines: () => call<MachineStatus[]>("/api/machines"),
  freeGpus: () => call<FreeGpu[]>("/api/machines/free-gpus"),
};
