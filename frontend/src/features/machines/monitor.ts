import { jsonBody as json, request as call } from "@/features/machines/lib/http";
import { t } from "@/features/machines/lib/i18n";

/** Lab machines (ADR 0042). Everything in a sample is text from a machine: show it, never interpret it. */
export interface GpuProcess {
  pid: number; user: string | null; mem: number | null; util: number | null; elapsed: number | null; idle_s: number | null;
  active_on: number[]; program: string; args: string | null; container?: string | null;
}
export interface Gpu {
  index: number; name: string; util: number | null; temp: number | null; fan: number | null; power: number | null;
  mem_used: number | null; mem_total: number | null; slowdown?: number | null; throttle?: string[]; unowned?: number | null;
  state?: string; processes: GpuProcess[];
}
export interface Mount { mount: string; fstype: string; size: number | null; used: number | null; avail?: number | null; inodes: number | null; inodes_used: number | null }
export interface Process { pid: number; user: string; elapsed: number; cpu: number; rss: number; program: string; args: string | null }
/** Fields marked optional are missing in samples from the older collector. */
export interface Sample {
  kernel: string; uptime: number | null; load: number[]; cores?: number | null; cpu_pct?: number | null; iowait_pct?: number | null;
  cpu_temp?: number | null; oom_kills?: number | null; driver?: string | null; cuda?: string | null; memory: Record<string, number>;
  gpus: Gpu[]; mounts: Mount[]; raid: { array: string; degraded: boolean; rebuilding: boolean }[]; processes: Process[]; logins: string[];
  disk_io?: { device: string; model: string; rotational: boolean; read: number | null; write: number | null; busy: number | null }[];
  users?: { user: string; cpu: number; ram: number; gpus: number[]; gpu_mem: number }[];
  servers?: { kind: string; model: string; port: number | null; user: string; elapsed: number; gpus: number[] }[];
}
export interface History {
  gpus: { gpu: number; start: number; end: number; step: number; util: [number, number][]; mem: [number, number][] }[];
  hours: { user: string; hours: number }[]; state: "ok" | "off" | "unavailable";
  directories: { dir: string; at: string; bytes: number | null; error: string | null; children: { path: string; owner: string; bytes: number }[] }[];
}
export type Fill = Record<string, { per_day: number | null; days: number | null }>;
export interface Machine {
  id: string; transport?: "ssh" | "client"; class: "pool" | "personal"; name: string; status: string; shared: boolean; manage: boolean; own: boolean;
  at: string | null; age: number | null; sample: Sample | null; host?: string; port?: number; ssh_user?: string;
  observed_fp?: string | null; confirmed_fp?: string | null; last_error?: string | null; line_old?: boolean; watched_dirs?: string[];
}
export type AlertKind = "down" | "disk" | "hot" | "idle";
export interface MachineAlert {
  id: number; host_id: string; host: string; kind: AlertKind; subject: string; value: number | null;
  opened_at: string; resolved_at: string | null; lasted: number; muted: boolean;
  /** How often in the last 7 days, this one counted. */
  times: number;
  /** Other machines that report the same network disk. */
  also?: string[];
}
export interface Mute { host_id: string | null; host: string | null; kind: AlertKind | null }
export interface Alerts { open: MachineAlert[]; resolved: MachineAlert[]; mutes: Mute[] }
export interface FreeGpus {
  machines: { host_id: string; name: string; own: boolean; age: number; gpus: { index: number; name: string; free: number; total: number; free_for: number | null }[] }[];
  silent: { name: string; age: number | null }[];
  /** Only when nothing fits: machines with some free card. `fit` is how many are big enough. */
  close: { host_id: string; name: string; own: boolean; fit: number; free: number; largest: number }[];
}
export interface NewMachine { class: "pool" | "personal"; name: string; host: string; port: number; ssh_user: string }
export interface Job { id: number; status: "queued" | "running" | "done" | "failed"; progress: string[]; error: string | null }

const job = (id: number) => call<Job>(`/monitor/jobs/${id}`);

export const monitorApi = {
  enabled: () => call<{ enabled: boolean }>("/monitor/status"),
  list: () => call<Machine[]>("/monitor/hosts"),
  add: (m: NewMachine) => call<{ id: string; key_line: string }>("/monitor/hosts", json(m)),
  keyLine: (id: string) => call<{ key_line: string; password_setup: boolean }>(`/monitor/hosts/${id}/key-line`),
  history: (id: string, span: "24h" | "7d") => call<History>(`/monitor/hosts/${id}/history?span=${span}`),
  fill: (id: string) => call<Fill>(`/monitor/hosts/${id}/fill`),
  setDirectories: (id: string, paths: string[]) => call(`/monitor/hosts/${id}/directories`, json({ paths })),
  confirm: (id: string, fingerprint: string) => call(`/monitor/hosts/${id}/confirm`, json({ fingerprint })),
  /** The password is used for this one request to add the key line; it is stored nowhere. */
  installKey: (id: string, password: string) => call(`/monitor/hosts/${id}/install-key`, json({ password })),
  alerts: () => call<Alerts>("/monitor/alerts"),
  mute: (target: { host_id: string } | { kind: AlertKind }, muted: boolean) => call("/monitor/alerts/mute", json({ ...target, muted })),
  freeGpus: (memoryGb: number, count: number) => call<FreeGpus>(`/monitor/free-gpus?memory_gb=${memoryGb}&count=${count}`),
  discard: (id: string) => call(`/monitor/hosts/${id}`, { method: "DELETE" }),
  /** Starts a connection test and waits for its result. */
  async test(id: string): Promise<Job> {
    const { job_id } = await call<{ job_id: number }>(`/monitor/hosts/${id}/test`, { method: "POST" });
    for (let i = 0; i < 120; i++) {
      await new Promise((r) => setTimeout(r, 1000));
      const j = await job(job_id);
      if (j.status === "done" || j.status === "failed") return j;
    }
    throw new Error(t("The test is taking too long. Check that the monitoring worker is running."));
  },
};
