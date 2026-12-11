import { useCallback, useEffect, useState } from "react";
import { BellOff, TriangleAlert } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { dur } from "@/features/machines/components/machine-card";
import { monitorApi, type AlertKind, type Alerts, type MachineAlert } from "@/features/machines/monitor";
import { locale, msg, t as tr } from "@/features/machines/lib/i18n";
import { StatusChip } from "@/features/machines/lib/shell";

const KIND: Record<AlertKind, string> = { down: msg("machines not answering"), disk: msg("full disks"), hot: msg("hot GPUs"), idle: msg("idle GPU memory") };

function words(a: MachineAlert, over = false) {
  if (a.kind === "down") return over ? tr("did not answer") : tr("is not answering");
  if (a.kind === "disk") return (over ? (a.value != null ? tr("disk {subject} was almost full ({value}%)", { subject: a.subject, value: a.value }) : tr("disk {subject} was almost full", { subject: a.subject })) : (a.value != null ? tr("disk {subject} is almost full ({value}%)", { subject: a.subject, value: a.value }) : tr("disk {subject} is almost full", { subject: a.subject })));
  if (a.kind === "hot") return (over ? (a.value != null ? tr("GPU {subject} was too hot ({value} °C)", { subject: a.subject, value: a.value }) : tr("GPU {subject} was too hot", { subject: a.subject })) : (a.value != null ? tr("GPU {subject} is too hot ({value} °C)", { subject: a.subject, value: a.value }) : tr("GPU {subject} is too hot", { subject: a.subject })));
  return (over ? (a.value != null ? tr("GPU {subject} had memory taken but was not computing, for over {value} h", { subject: a.subject, value: a.value }) : tr("GPU {subject} had memory taken but was not computing", { subject: a.subject })) : (a.value != null ? tr("GPU {subject} has memory taken but is not computing, for over {value} h", { subject: a.subject, value: a.value }) : tr("GPU {subject} has memory taken but is not computing", { subject: a.subject })));
}
const when = (t: string) => new Date(t).toLocaleString(locale(), { dateStyle: "medium", timeStyle: "short" });

/** What is wrong right now on the machines this member can see. It only tells; it never does anything to a machine. */
export function MachineAlerts() {
  const [data, setData] = useState<Alerts | null>(null);
  const [failed, setFailed] = useState(false);
  const load = useCallback(() => monitorApi.alerts().then((r) => { setData(r); setFailed(false); }).catch(() => setFailed(true)), []);
  useEffect(() => { load(); const t = setInterval(load, 30_000); return () => clearInterval(t); }, [load]);

  const mute = (target: { host_id: string } | { kind: AlertKind }, muted: boolean) =>
    monitorApi.mute(target, muted).then(load).catch((e) => toast.error(e instanceof Error ? e.message : tr("That did not work.")));
  const open = data?.open.filter((a) => !a.muted) ?? [];
  // a machine that is silent says nothing about its disks or cards: what is listed for them is the last thing known
  const silent = new Set(data?.open.filter((a) => a.kind === "down").map((a) => a.host_id));
  const old = (a: MachineAlert) => a.kind !== "down" && silent.has(a.host_id);
  const hidden = (data?.open.length ?? 0) - open.length;
  if (!data) return failed ? <p role="status" className="text-sm text-muted-foreground">{tr("Alerts could not be loaded. Trying again every 30 seconds.")}</p> : null;

  return (
    <section aria-labelledby="alerts-title" className="rounded-[10px] border border-border">
      <div className="flex flex-wrap items-center gap-2 px-4 py-3">
        <h2 id="alerts-title" className="text-base font-semibold">{tr("Alerts")}</h2>
        <span role="status"><StatusChip tone={open.length ? "bad" : "ok"}>{open.length ? tr("{n} open", { n: open.length }) : tr("None open")}</StatusChip></span>
        {hidden > 0 && <span className="text-xs text-muted-foreground">{tr("{hidden} muted", { hidden })}</span>}
        {failed && <span className="text-xs text-muted-foreground">{tr("Could not refresh. This list may be old.")}</span>}
      </div>
      {open.length > 0 && (
        <ul className="border-t">{open.map((a) => (
          <li key={a.id} className="flex items-start gap-3 border-b px-4 py-3 text-sm last:border-0">
            <TriangleAlert className="mt-0.5 size-4 shrink-0 text-destructive" aria-hidden />
            <div className="min-w-0 flex-1">
              <p className="[overflow-wrap:anywhere]"><a href={`#m-${a.host_id}`} className="font-medium underline-offset-4 hover:underline">{a.host}</a>: {words(a, old(a))}{old(a) && " " + tr("when it last answered")}{!!a.also?.length && tr(". The same disk on {also}", { also: a.also.join(", ") })}</p>
              <p className="text-xs text-muted-foreground">{(a.times > 1 ? tr("Open for {dur}, since {when}. {times} times in the last 7 days", { dur: dur(a.lasted), when: when(a.opened_at), times: a.times }) : tr("Open for {dur}, since {when}", { dur: dur(a.lasted), when: when(a.opened_at) }))}</p>
            </div>
            <DropdownMenu>
              <DropdownMenuTrigger asChild><Button variant="ghost" size="icon-sm" aria-label={tr("Mute: {host} {words}", { host: a.host, words: words(a) })}><BellOff /></Button></DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-auto max-w-[calc(100vw-2rem)] min-w-56">
                <DropdownMenuItem onClick={() => mute({ host_id: a.host_id }, true)}>{tr("Mute all alerts of {host}", { host: a.host })}</DropdownMenuItem>
                <DropdownMenuItem onClick={() => mute({ kind: a.kind }, true)}>{tr("Mute {KIND} everywhere", { KIND: tr(KIND[a.kind]) })}</DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </li>
        ))}</ul>
      )}
      {data.mutes.length > 0 && (
        <details className="border-t px-4 py-3 text-sm">
          <summary className="cursor-pointer text-muted-foreground">{tr("Muted by you ({n})", { n: data.mutes.length })}</summary>
          <ul className="flex flex-col gap-2 pt-2">{data.mutes.map((m) => (
            <li key={m.host_id ?? m.kind} className="flex flex-wrap items-center justify-between gap-2">
              <span className="min-w-0 [overflow-wrap:anywhere]">{m.kind ? tr("All machines: {KIND}", { KIND: tr(KIND[m.kind]) }) : m.host}</span>
              <Button size="xs" variant="outline" aria-label={tr("Unmute {KIND}", { KIND: m.kind ? tr(KIND[m.kind]) : m.host })}
                      onClick={() => mute(m.kind ? { kind: m.kind } : { host_id: m.host_id! }, false)}>{tr("Unmute")}</Button>
            </li>
          ))}</ul>
        </details>
      )}
      {data.resolved.length > 0 && (
        <details className="border-t px-4 py-3 text-sm">
          <summary className="cursor-pointer text-muted-foreground">{tr("Ended in the last 7 days ({n})", { n: data.resolved.length })}</summary>
          <ul className="flex flex-col gap-2 pt-2">{data.resolved.map((a) => (
            <li key={a.id} className="[overflow-wrap:anywhere]">{a.host}: {words(a, true)} <span className="block text-xs text-muted-foreground">{(a.times > 1 ? tr("Open for {dur}, ended {when}. {times} times in the last 7 days; this was the last", { dur: dur(a.lasted), when: when(a.resolved_at!), times: a.times }) : tr("Open for {dur}, ended {when}", { dur: dur(a.lasted), when: when(a.resolved_at!) }))}</span></li>
          ))}</ul>
        </details>
      )}
    </section>
  );
}
