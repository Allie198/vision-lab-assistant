import { Fragment, useEffect, useState } from "react";
import { ChevronDown, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { toast } from "sonner";
import { diskPct, isFree } from "@/features/machines/machine-state";
import { monitorApi, type Fill, type Gpu, type GpuProcess, type History, type Machine, type Process, type Sample } from "@/features/machines/monitor";
import { cn } from "@/lib/utils";
import { locale, lower, msg, serverText, t as tr, tn } from "@/features/machines/lib/i18n";
import { StatusChip, type Tone } from "@/features/machines/lib/shell";

const GB = 2 ** 30;
export const gib = (b: number | null | undefined) =>
  b == null ? "–" : b >= 1000 * GB ? `${(b / GB / 1024).toFixed(1)} TB` : b < GB ? `${Math.round(b / 2 ** 20)} MB` : `${(b / GB).toFixed(b < 10 * GB ? 1 : 0)} GB`;
const pct = (a: number | null | undefined, b: number | null | undefined) => (a != null && b ? Math.round((a / b) * 100) : null);
const rate = (b: number | null) => (b == null ? "–" : `${(b / 2 ** 20).toFixed(b < 10 * 2 ** 20 ? 1 : 0)} MB/s`);
export function dur(s: number | null | undefined) {
  if (s == null) return "–";
  if (s < 3600) return tr("{max} min", { max: Math.max(1, Math.round(s / 60)) });
  if (s < 2 * 86400) return tr("{s} h", { s: (s / 3600).toFixed(s < 36000 ? 1 : 0) });
  return tr("{n} days", { n: Math.round(s / 86400) });
}
const STATUS: Record<string, string> = {
  new: msg("Not connected yet"), confirmed: msg("Not connected yet"), active: msg("Connected"), paused: msg("Paused"),
  key_mismatch: msg("Stopped: its key changed"), error: msg("Error"),
};
const STATE: Record<string, { text: string; tone: Tone }> = {
  free: { text: msg("Free"), tone: "ok" }, busy: { text: msg("In use"), tone: "info" },
  held_idle: { text: msg("Held, not computing"), tone: "warn" },
  unowned: { text: msg("Memory without a process"), tone: "bad" }, unknown: { text: msg("Use not known"), tone: "idle" },
};

function Bar({ value, label, warn = 90 }: { value: number | null; label: string; warn?: number }) {
  return (
    <div role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={value ?? undefined} className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
      <div className={cn("h-full rounded-full", (value ?? 0) >= warn ? "bg-destructive" : "bg-primary")} style={{ width: `${Math.min(value ?? 0, 100)}%` }} />
    </div>
  );
}
function Cell({ title, children, value, warn }: { title: string; children: React.ReactNode; value?: number | null; warn?: number }) {
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <span className="[overflow-wrap:anywhere]">{title}</span>
      <span className="text-xs text-muted-foreground tabular-nums">{children}</span>
      {value !== undefined && <Bar value={value} label={title} warn={warn} />}
    </div>
  );
}
const GRID = "grid grid-cols-[repeat(auto-fit,minmax(min(100%,11rem),1fr))] gap-x-6 gap-y-4 text-sm";
function Part({ title, children }: { title: string; children: React.ReactNode }) {
  return <section className="flex flex-col gap-2 border-t pt-4"><h3 className="text-sm font-medium">{title}</h3>{children}</section>;
}
const TH = "py-1 pr-4 font-normal";
const TD = "py-1 pr-4 align-top tabular-nums";

/** The command line only where the viewer may read it; the short name otherwise. */
function Program({ p }: { p: { program: string; args: string | null } }) {
  if (!p.args) return <span className="[overflow-wrap:anywhere]">{p.program || tr("unknown")}</span>;
  return <details><summary className="cursor-pointer [overflow-wrap:anywhere]">{p.program || tr("unknown")}</summary>
    <code className="text-[11px] text-muted-foreground [overflow-wrap:anywhere]">{p.args}</code></details>;
}

function why(p: GpuProcess) {
  if (p.active_on.length) return tr("part of a job computing on GPU {active_on}", { active_on: p.active_on.join(", ") });
  if (p.idle_s != null && p.idle_s >= 600) return tr("not computing for {dur}", { dur: dur(p.idle_s) });
  return p.util == null ? "" : tr("using {n}%", { n: Math.round(p.util) });
}

function GpuRow({ g, old }: { g: Gpu; old: boolean }) {
  const now = g.state === "free" && !isFree(g) ? STATE.busy : STATE[g.state ?? "unknown"] ?? STATE.unknown;
  const state = old ? { text: tr("Was: {text}", { text: lower(tr(now.text)) }), tone: "idle" as const } : now;
  const margin = g.slowdown != null && g.temp != null ? Math.round(g.slowdown - g.temp) : null;
  const big = g.processes.filter((p) => (p.mem ?? 0) >= 200 * 2 ** 20 || (p.util ?? 0) >= 5);      // a desktop's own small ones are left out
  return (
    <div className="flex flex-col gap-3 py-1">
      <div className="grid gap-x-6 gap-y-2 text-sm md:grid-cols-[minmax(14rem,1.3fr)_1fr_1fr]">
        <div className="flex flex-col gap-1">
          <span className="flex flex-wrap items-center gap-2"><span className="font-medium">{tr("GPU {index}", { index: g.index })}</span><span className="text-muted-foreground">{g.name}</span><StatusChip tone={state.tone}>{old ? state.text : tr(state.text)}</StatusChip></span>
          <span className={cn("text-xs tabular-nums", margin != null && margin <= 5 ? "text-destructive" : "text-muted-foreground")}>
            {[g.temp != null && `${g.temp} °C`, margin != null && (margin > 0 ? tr("{margin} °C below slowdown", { margin }) : tr("at its slowdown temperature")),
              g.power != null && `${Math.round(g.power)} W`, g.fan != null && tr("fan {fan}%", { fan: g.fan })].filter(Boolean).join(", ")}
          </span>
          {!!g.throttle?.length && <span className="text-xs text-destructive">{tr("Slowed down: {throttle}", { throttle: g.throttle.map((t) => ({ thermal: tr("too hot"), power: tr("power limit"), hardware: tr("hardware") })[t] ?? t).join(", ") })}</span>}
        </div>
        <Cell title={tr("Use")} value={g.util} warn={101}>{g.util == null ? "–" : `${g.util}%`}</Cell>
        <Cell title={tr("Memory")} value={pct(g.mem_used, g.mem_total)}>{tr("{gib} of {gib2}", { gib: gib(g.mem_used), gib2: gib(g.mem_total) })}</Cell>
      </div>
      {big.length > 0 && (
        <div className="overflow-x-auto"><table className="w-full min-w-[34rem] text-left text-xs">
          <thead className="text-muted-foreground"><tr><th className={TH}>{tr("User")}</th><th className={TH}>{tr("Memory")}</th><th className={TH}>{tr("Running for")}</th><th className={TH}>{tr("Now")}</th><th className={TH}>{tr("Program")}</th></tr></thead>
          <tbody>{big.map((p) => (
            <tr key={p.pid} className="border-t">
              <td className={TD}>{p.user ?? tr("unknown")}</td><td className={TD}>{gib(p.mem)}</td><td className={TD}>{dur(p.elapsed)}</td>
              <td className={cn(TD, p.idle_s != null && p.idle_s >= 600 && !p.active_on.length && "text-destructive")}>{why(p) || "–"}</td>
              <td className={TD}><Program p={p} />{p.container && <span className="text-muted-foreground">{tr("container {container}", { container: p.container })}</span>}</td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
      {!!g.unowned && <p className="text-xs text-destructive">{tr("{gib} is taken but belongs to no process we can see. A crashed job may have left it; it can also be a process hidden from our account.", { gib: gib(g.unowned) })}</p>}
    </div>
  );
}

function Chart({ points, start, end, label, second }: { points: [number, number][]; start: number; end: number; label: string; second: [number, number][] }) {
  const [at, setAt] = useState<number | null>(null);
  const W = 600, H = 90;
  const x = (t: number) => ((t - start) / (end - start)) * W;
  const path = (pts: [number, number][]) => {
    const step = pts.length > 1 ? Math.min(...pts.slice(1).map((p, i) => p[0] - pts[i][0])) : 0;
    return pts.map((p, i) => `${i === 0 || p[0] - pts[i - 1][0] > step * 1.5 ? "M" : "L"}${x(p[0]).toFixed(1)},${(H - (Math.min(p[1], 100) / 100) * H).toFixed(1)}`).join("");
  };
  const near = (pts: [number, number][]) => (at == null || !pts.length ? null : pts.reduce((a, b) => (Math.abs(b[0] - at) < Math.abs(a[0] - at) ? b : a)));
  const n = near(points), m = near(second);
  const t = n?.[0] ?? m?.[0];
  const mean = points.length ? Math.round(points.reduce((a, p) => a + p[1], 0) / points.length) : null;
  return (
    <figure className="flex flex-col gap-1 text-xs">
      <figcaption className="flex flex-wrap justify-between gap-2"><span className="font-medium">{label}</span>
        <span className="text-muted-foreground tabular-nums">{t != null ? (n ? (m ? tr("{when}: use {n}%, memory {m}%", { when: new Date(t * 1000).toLocaleString(locale(), { dateStyle: "short", timeStyle: "short" }), n: n[1], m: m[1] }) : tr("{when}: use {n}%, memory –", { when: new Date(t * 1000).toLocaleString(locale(), { dateStyle: "short", timeStyle: "short" }), n: n[1] })) : (m ? tr("{when}: use –, memory {m}%", { when: new Date(t * 1000).toLocaleString(locale(), { dateStyle: "short", timeStyle: "short" }), m: m[1] }) : tr("{when}: use –, memory –", { when: new Date(t * 1000).toLocaleString(locale(), { dateStyle: "short", timeStyle: "short" }) }))) : mean != null ? tr("average use {mean}%", { mean }) : second.length ? tr("use is not measured") : tr("no data yet")}</span></figcaption>
      <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="h-24 w-full touch-pan-y rounded bg-muted/40" role="img" aria-label={tr("{label}: average use {mean} percent", { label, mean: mean ?? tr("unknown") })}
           onPointerDown={(e) => { const r = e.currentTarget.getBoundingClientRect(); setAt(start + ((e.clientX - r.left) / r.width) * (end - start)); }}
           onPointerMove={(e) => { const r = e.currentTarget.getBoundingClientRect(); setAt(start + ((e.clientX - r.left) / r.width) * (end - start)); }} onPointerLeave={() => setAt(null)}>
        {[0.25, 0.5, 0.75].map((f) => <line key={f} x1={0} x2={W} y1={H * f} y2={H * f} className="stroke-border" vectorEffect="non-scaling-stroke" />)}
        <path d={path(second)} fill="none" className="stroke-muted-foreground" strokeDasharray="3 3" strokeWidth={1.25} vectorEffect="non-scaling-stroke" />
        <path d={path(points)} fill="none" className="stroke-primary" strokeWidth={2} vectorEffect="non-scaling-stroke" />
        {t != null && <line x1={x(t)} x2={x(t)} y1={0} y2={H} className="stroke-foreground/40" vectorEffect="non-scaling-stroke" />}
      </svg>
      <span aria-hidden className="pointer-events-none absolute top-0 left-1 text-[10px] text-muted-foreground">100%</span>
      <span aria-hidden className="pointer-events-none absolute bottom-0 left-1 text-[10px] text-muted-foreground">0%</span>
      </div>
      <div className="flex justify-between text-muted-foreground"><span>{new Date(start * 1000).toLocaleString(locale(), { dateStyle: "short", timeStyle: "short" })}</span><span>{tr("now")}</span></div>
    </figure>
  );
}

function Directories({ m, h, reload }: { m: Machine; h: History; reload: () => void }) {
  const [text, setText] = useState((m.watched_dirs ?? []).join(" "));
  const [error, setError] = useState("");
  return (
    <div className="flex flex-col gap-3 text-xs">
      {h.directories.map((d) => (
        <div key={d.dir} className="overflow-x-auto">
          <p className="pb-1">{d.dir} {gib(d.bytes)}{d.error && <span className="text-muted-foreground"> ({serverText(d.error)})</span>}</p>
          <table className="w-full text-left"><tbody>{d.children.slice(0, 12).map((c) => (
            <tr key={c.path} className="border-t"><td className={TD}>{gib(c.bytes)}</td><td className={TD}>{c.owner}</td><td className={cn(TD, "[overflow-wrap:anywhere]")}>{c.path}</td></tr>
          ))}</tbody></table>
        </div>
      ))}
      <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); setError("");
        monitorApi.setDirectories(m.id, text.split(/\s+/).filter(Boolean)).then(() => { toast.success(tr("Saved. Sizes are measured at night.")); reload(); }).catch((x) => setError(x.message)); }}>
        <Input aria-label={tr("Directories to measure every night")} className="max-w-sm" placeholder={tr("/home /mnt/disk1")} value={text} onChange={(e) => setText(e.target.value)} />
        <Button size="sm" variant="outline" type="submit">{tr("Measure these every night")}</Button>
        {error && <span className="text-destructive">{error}</span>}
      </form>
      {h.directories.length === 0 && <p className="text-muted-foreground">{tr("No sizes yet. Measuring runs at night with the lowest disk priority.")}</p>}
    </div>
  );
}

function HistoryPart({ m }: { m: Machine }) {
  const [span, setSpan] = useState<"24h" | "7d">("24h");
  const [h, setH] = useState<History | null>(null);
  const [error, setError] = useState("");
  const [n, setN] = useState(0);
  useEffect(() => {
    let on = true;      // an answer for the other span, or for a closed card, is dropped
    const load = () => monitorApi.history(m.id, span).then((x) => {
      if (!on) return;
      setH((was) => (x.state === "unavailable" && was ? { ...x, gpus: was.gpus, hours: was.hours } : x));
      setError(x.state === "unavailable" ? tr("The history is not available right now. Trying again every 5 minutes.") : "");
    }).catch((e) => { if (on) setError(e.message); });
    load();
    const t = setInterval(load, 300_000);
    return () => { on = false; clearInterval(t); };
  }, [m.id, span, n]);
  return (
    <>
      <Part title={tr("History")}>
        <div className="flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
          <div className="flex gap-1">{(["24h", "7d"] as const).map((s) => <Button key={s} size="xs" variant={span === s ? "secondary" : "ghost"} aria-pressed={span === s} onClick={() => { if (s !== span) { setSpan(s); setH(null); } }}>{s === "24h" ? tr("Last 24 hours") : tr("Last 7 days")}</Button>)}</div>
          <span>{tr("Solid line: use. Dashed line: memory.")}</span>
        </div>
        {error && <p role="status" className="text-sm text-destructive">{error}{!!h?.gpus.length && " " + tr("What is shown may be old.")}</p>}
        {!h && !error && <Loader2 className="size-4 animate-spin" aria-label={tr("Loading")} />}
        {h && <div className="grid gap-5 md:grid-cols-2">{h.gpus.map((g) => <Chart key={g.gpu} label={tr("GPU {gpu}", { gpu: g.gpu })} points={g.util} second={g.mem} start={g.start} end={g.end} />)}</div>}
        {h && h.gpus.length === 0 && h.state !== "unavailable" && <p className="text-sm text-muted-foreground">{h.state === "off" ? tr("History is not recorded on this server.") : tr("No GPU data was recorded in this time. Charts appear as data comes in.")}</p>}
      </Part>
      {h && h.hours.length > 0 && (
        <Part title={tr("GPU hours in the last 7 days")}>
          <table className="w-fit text-left text-xs"><tbody>{h.hours.map((u) => <tr key={u.user} className="border-t first:border-0"><td className={TD}>{u.user}</td><td className={TD}>{tr("{hours} h", { hours: u.hours })}</td></tr>)}</tbody></table>
          <p className="text-xs text-muted-foreground">{tr("Holding one card for one hour counts as 1, also when it is not computing. Counted since recording started.")}</p>
        </Part>
      )}
      {h && m.manage && <Part title={tr("Largest directories")}><Directories key={(m.watched_dirs ?? []).join()} m={m} h={h} reload={() => setN(n + 1)} /></Part>}
    </>
  );
}

function Processes({ rows }: { rows: Process[] }) {
  const users = [...new Set(rows.map((p) => p.user))].map((u) => ({ u, ps: rows.filter((p) => p.user === u) }))
    .sort((a, b) => b.ps.reduce((s, p) => s + p.rss, 0) - a.ps.reduce((s, p) => s + p.rss, 0));
  return (
    <div className="overflow-x-auto"><table className="w-full min-w-[26rem] text-left text-xs">
      <thead className="text-muted-foreground"><tr><th className={TH}>{tr("Program")}</th><th className={TH}>{tr("CPU, average")}</th><th className={TH}>{tr("RAM")}</th><th className={TH}>{tr("Running for")}</th></tr></thead>
      <tbody>{users.map(({ u, ps }) => (
        <Fragment key={u}>
          <tr className="border-t"><td colSpan={4} className="pt-2 pb-1 font-medium">{u}</td></tr>
          {ps.filter((p) => p.cpu >= 1 || p.rss >= 100 * 2 ** 20).map((p) => (
            <tr key={p.pid}><td className={cn(TD, "pl-3")}><Program p={p} /></td><td className={TD}>{p.cpu}%</td><td className={TD}>{gib(p.rss)}</td><td className={TD}>{dur(p.elapsed)}</td></tr>
          ))}
        </Fragment>
      ))}</tbody>
    </table></div>
  );
}

function Details({ m, s }: { m: Machine; s: Sample }) {
  const busy = s.processes.filter((p) => p.cpu >= 1 || p.rss >= 100 * 2 ** 20);
  return (
    <>
      <HistoryPart m={m} />
      {!!s.disk_io?.length && (
        <Part title={tr("Disk activity")}>
          <div className={GRID}>{s.disk_io.map((d) => <Cell key={d.device} title={`${d.device}${d.model ? `, ${d.model}` : ""}`} value={d.busy} warn={95}>{(d.busy == null ? tr("read {rate}, write {rate2}, busy –", { rate: rate(d.read), rate2: rate(d.write) }) : tr("read {rate}, write {rate2}, busy {busy}%", { rate: rate(d.read), rate2: rate(d.write), busy: d.busy }))}</Cell>)}</div>
        </Part>
      )}
      {!!s.users?.length && (
        <Part title={tr("People")}>
          <div className="overflow-x-auto"><table className="w-full min-w-[28rem] text-left text-xs">
            <thead className="text-muted-foreground"><tr><th className={TH}>{tr("User")}</th><th className={TH}>{tr("Cards")}</th><th className={TH}>{tr("GPU memory")}</th><th className={TH}>{tr("RAM")}</th><th className={TH}>{tr("CPU, average")}</th></tr></thead>
            <tbody>{s.users.map((u) => <tr key={u.user} className="border-t"><td className={TD}>{u.user}</td><td className={TD}>{u.gpus.join(", ") || "–"}</td><td className={TD}>{u.gpu_mem ? gib(u.gpu_mem) : "–"}</td><td className={TD}>{u.ram ? gib(u.ram) : "–"}</td><td className={TD}>{u.ram ? `${Math.round(u.cpu)}%` : "–"}</td></tr>)}</tbody>
          </table></div>
        </Part>
      )}
      <Part title={tr("Other processes")}>
        {busy.length ? <Processes rows={busy} /> : <p className="text-xs text-muted-foreground">{tr("Only your own processes are listed here. Ask an admin to link your account on this machine.")}</p>}
      </Part>
      {s.logins.length > 0 && <p className="text-xs text-muted-foreground">{tr("Logged in: {logins}", { logins: s.logins.join(", ") })}</p>}
    </>
  );
}

export function MachineCard({ m, onSetUp }: { m: Machine; onSetUp: () => void }) {
  const [open, setOpen] = useState(false);
  const [fill, setFill] = useState<Fill>({});
  const s = m.sample;
  const id = m.id, live = m.status === "active", desktop = m.transport === "client";
  useEffect(() => {
    if (!live) return;
    const load = () => monitorApi.fill(id).then(setFill).catch(() => {});
    load();
    const t = setInterval(load, 1800_000);
    return () => clearInterval(t);
  }, [id, live]);

  const mem = s?.memory ?? {};
  const used = mem.MemTotal != null ? mem.MemTotal - (mem.MemAvailable ?? mem.MemFree ?? 0) : null;
  const swap = mem.SwapTotal ? mem.SwapTotal - (mem.SwapFree ?? 0) : null;
  const down = live && (m.age == null || m.age > 120);
  const free = s && !down && live ? s.gpus.filter(isFree).length : 0;
  const shm = s?.mounts.find((x) => x.mount === "/dev/shm");
  const load = s?.cores && s.load.length ? Math.round((s.load[0] / s.cores) * 100) : null;
  return (
    <article id={`m-${m.id}`} className="scroll-mt-20 rounded-[10px] border border-border bg-card">
      <header className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3">
        <h2 className="text-base font-semibold">{m.name}</h2>
        <StatusChip tone={down || m.status === "key_mismatch" || m.status === "error" ? "bad" : live || desktop ? "ok" : "idle"}>{desktop ? tr("This computer") : down ? tr("No recent data") : tr(STATUS[m.status]) ?? m.status}</StatusChip>
        {live && !down && !!s?.gpus.length && <StatusChip tone={free ? "ok" : "idle"}>{free ? tn("{free} of {n} GPU free", "{free} of {n} GPUs free", s.gpus.length, { free, n: s.gpus.length }) : tr("No GPU free")}</StatusChip>}
        {m.class === "personal" && <StatusChip tone="idle">{m.own ? tr("Yours") : tr("Personal")}</StatusChip>}
        <span className="flex flex-wrap gap-x-3 text-xs text-muted-foreground tabular-nums">
          {[m.host && !desktop && `${m.ssh_user}@${m.host}`, m.age != null && (m.age < 90 ? tr("{max} s ago", { max: Math.max(0, Math.round(m.age)) }) : tr("{dur} ago", { dur: dur(m.age) })), s?.uptime != null && tr("on for {dur}", { dur: dur(s.uptime) }),
            s?.driver && tr("driver {driver}", { driver: s.driver }), s?.cuda && tr("CUDA up to {cuda}", { cuda: s.cuda })].filter(Boolean).map((x) => <span key={String(x)}>{x}</span>)}
        </span>
        {m.manage && !live && !desktop && <Button size="sm" variant="outline" className="ml-auto" onClick={onSetUp}>{tr("Continue setup")}</Button>}
      </header>
      {m.last_error && <p className="px-4 pb-3 text-sm text-destructive">{m.last_error}</p>}
      {m.manage && m.line_old && (
        <div className="mx-4 mb-3 flex flex-wrap items-center gap-3 rounded-md border p-3 text-sm">
          <span>{tr("This machine still runs our older script. Renew its key line to see use per process, driver version, people and directories.")}</span>
          <Button size="sm" variant="outline" onClick={onSetUp}>{tr("Renew")}</Button>
        </div>
      )}
      {s && (
        <div className="flex flex-col gap-4 border-t px-4 py-4">
          {(down || !live) && <p role="status" className="rounded-md bg-muted p-3 text-sm">{(m.at ? tr("Nothing below is current. It is what the machine last reported, on {when}.", { when: new Date(m.at).toLocaleString(locale(), { dateStyle: "medium", timeStyle: "short" }) }) : tr("Nothing below is current. It is what the machine last reported."))}</p>}
          {s.gpus.length === 0 && <p className="text-sm text-muted-foreground">{tr("No GPU was found on this machine.")}</p>}
          {s.gpus.map((g) => <GpuRow key={g.index} g={g} old={down || !live} />)}
          {!!s.servers?.length && (
            <Part title={tr("Models being served")}>
              <ul className="flex flex-col gap-1 text-sm">{s.servers.map((v, i) => (
                <li key={i} className="[overflow-wrap:anywhere]"><span className="font-medium">{v.model || tr("model not named")}</span> <span className="text-muted-foreground">{(v.gpus.length ? tr("{kind}, port {port}, by {user}, GPU {gpus}, for {dur}", { kind: v.kind, port: v.port ?? tr("unknown"), user: v.user, gpus: v.gpus.join(", "), dur: dur(v.elapsed) }) : tr("{kind}, port {port}, by {user}, for {dur}", { kind: v.kind, port: v.port ?? tr("unknown"), user: v.user, dur: dur(v.elapsed) }))}</span></li>
              ))}</ul>
            </Part>
          )}
          <Part title={tr("System")}>
            <div className={GRID}>
              <Cell title={tr("RAM")} value={pct(used, mem.MemTotal)}>{tr("{gib} of {gib2}", { gib: gib(used), gib2: gib(mem.MemTotal) })}</Cell>
              <Cell title={tr("CPU")} value={s.cpu_pct ?? load} warn={101}>{s.cpu_pct != null ? tr("{cpu_pct}% busy", { cpu_pct: s.cpu_pct }) : "–"}{s.iowait_pct != null && tr(", {iowait_pct}% waiting for disk", { iowait_pct: s.iowait_pct })}{s.cpu_temp != null && `, ${Math.round(s.cpu_temp)} °C`}</Cell>
              <Cell title={tr("Load")} value={load} warn={100}>{s.load[0] ?? "–"}{s.cores ? " " + tr("on {cores} cores", { cores: s.cores }) : ""}{load != null && ` (${load}%)`}</Cell>
              {shm && <Cell title={tr("Shared memory, /dev/shm")} value={pct(shm.used, shm.size)}>{tr("{gib} of {gib2}", { gib: gib(shm.used), gib2: gib(shm.size) })}</Cell>}
              {swap != null && <Cell title={tr("Swap")} value={pct(swap, mem.SwapTotal)} warn={50}>{tr("{gib} of {gib2}", { gib: gib(swap), gib2: gib(mem.SwapTotal) })}</Cell>}
              {s.oom_kills != null && <Cell title={tr("Killed for lack of memory")}><span className={s.oom_kills > 0 ? "text-destructive" : ""}>{tr("{oom_kills} since start", { oom_kills: s.oom_kills })}</span></Cell>}
            </div>
          </Part>
          <Part title={tr("Disks")}>
            <div className={GRID}>{s.mounts.filter((x) => x.mount !== "/dev/shm" && (open || x.mount !== "/boot/efi")).map((x) => {
              const f = fill[x.mount], full = diskPct(x), ino = pct(x.inodes_used, x.inodes);
              return <Cell key={x.mount} title={x.mount} value={full}>{(full != null ? (ino != null ? tr("{gib} of {gib2} ({full}%), files {ino}%", { gib: gib(x.used), gib2: gib(x.size), full, ino }) : tr("{gib} of {gib2} ({full}%)", { gib: gib(x.used), gib2: gib(x.size), full })) : (ino != null ? tr("{gib} of {gib2}, files {ino}%", { gib: gib(x.used), gib2: gib(x.size), ino }) : tr("{gib} of {gib2}", { gib: gib(x.used), gib2: gib(x.size) })))}
                {f?.days != null && f.days <= 365 && <span className={f.days < 14 ? "text-destructive" : ""}>{(f.days < 1 ? tr(", full in about a day") : tr(", full in about {n} days", { n: Math.round(f.days) }))}</span>}</Cell>;
            })}</div>
            {s.raid.some((r) => r.degraded) && <p className="text-sm text-destructive">{tr("RAID degraded: {raid}", { raid: s.raid.filter((r) => r.degraded).map((r) => r.array).join(", ") })}</p>}
          </Part>
          {open && <Details m={m} s={s} />}
          <Button size="xs" variant="ghost" className="w-fit" aria-expanded={open} onClick={() => setOpen(!open)}>
            <ChevronDown className={cn("transition-transform", open && "rotate-180")} /> {open ? tr("Less") : tr("History, people and processes")}
          </Button>
        </div>
      )}
    </article>
  );
}
