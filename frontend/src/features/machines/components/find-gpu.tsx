import { useState } from "react";
import { Loader2, Search } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { dur, gib } from "@/features/machines/components/machine-card";
import { monitorApi, type FreeGpus } from "@/features/machines/monitor";
import { locale, t, tn } from "@/features/machines/lib/i18n";
import { StatusChip } from "@/features/machines/lib/shell";

const ago = (s: number) => (s < 90 ? t("{max} s", { max: Math.max(0, Math.round(s)) }) : dur(s));

/** Which cards are free right now. It reserves nothing. */
export function FindGpu() {
  const [memory, setMemory] = useState("16");
  const [count, setCount] = useState("1");
  const [result, setResult] = useState<{ r: FreeGpus; at: string; memory: number; n: number } | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function find(e: React.FormEvent) {
    e.preventDefault();
    const gb = Number(memory), n = Number(count);
    setBusy(true); setError(""); setResult(null);
    try { setResult({ r: await monitorApi.freeGpus(gb, n), memory: gb, n, at: new Date().toLocaleTimeString(locale(), { timeStyle: "short" }) }); }
    catch (x) { setError(x instanceof Error ? x.message : t("Could not load")); } finally { setBusy(false); }
  }
  return (
    <section aria-labelledby="find-title" className="flex flex-col gap-4 rounded-[10px] border border-border px-4 py-4">
      <div><h2 id="find-title" className="text-base font-semibold">{t("Find a free GPU")}</h2>
        <p className="text-sm text-muted-foreground">{t("Looks at lab machines and your own. It reserves nothing: someone else can start a job a moment later.")}</p></div>
      <form onSubmit={find} className="flex flex-wrap items-end gap-3">
        <div className="flex flex-col gap-1.5"><Label htmlFor="fg-mem">{t("Memory per GPU (GB)")}</Label>
          <Input id="fg-mem" type="number" inputMode="decimal" required min={0} max={1000} step={0.5} value={memory} onChange={(e) => setMemory(e.target.value)} className="w-36" /></div>
        <div className="flex flex-col gap-1.5"><Label htmlFor="fg-n">{t("GPUs on one machine")}</Label>
          <Input id="fg-n" type="number" inputMode="numeric" required min={1} max={16} step={1} value={count} onChange={(e) => setCount(e.target.value)} className="w-36" /></div>
        <Button type="submit" disabled={busy}>{busy ? <Loader2 className="animate-spin" /> : <Search />} {t("Find")}</Button>
      </form>
      <div aria-live="polite" className="flex flex-col gap-3 text-sm empty:hidden">
        {error && <p className="text-destructive">{error}</p>}
        {result && result.r.machines.length === 0 && <p>{tn("No machine you can use has a free GPU with {memory} GB right now.", "No machine you can use has {n} free GPUs with {memory} GB right now.", result.n, { n: result.n, memory: result.memory })}</p>}
        {result && result.r.close.length > 0 && (
          <div><p className="text-muted-foreground">{t("Closest, free right now:")}</p>
            <ul className="flex flex-col gap-1 pt-1">{result.r.close.map((m) => (
              <li key={m.host_id} className="[overflow-wrap:anywhere]"><a href={`#m-${m.host_id}`} className="font-medium underline-offset-4 hover:underline">{m.name}</a>: {m.fit > 0
                ? t("{fit} of the {n} GPUs you need", { fit: m.fit, n: result.n }) : tn("{free} free GPU, with {gib} free", "{free} free GPUs, the largest with {gib} free", m.free, { free: m.free, gib: gib(m.largest) })}</li>
            ))}</ul></div>
        )}
        {result && result.r.machines.length > 0 && (
          <>
            <p className="text-muted-foreground">{t("Best fit first, as of {at}. Nobody was using these at the last measurement.", { at: result.at })}</p>
            <ol className="flex flex-col gap-2">{result.r.machines.map((m) => (
              <li key={m.host_id} className="rounded-md border p-3">
                <p className="flex flex-wrap items-center gap-x-3 gap-y-1"><a href={`#m-${m.host_id}`} className="font-medium underline-offset-4 [overflow-wrap:anywhere] hover:underline">{m.name}</a>
                  {m.own && <StatusChip tone="idle">{t("Yours")}</StatusChip>}<span className="text-xs text-muted-foreground">{t("measured {ago} ago", { ago: ago(m.age) })}</span></p>
                <ul className="flex flex-col gap-1 pt-1">{m.gpus.map((g, i) => (
                  <li key={g.index} className="flex flex-wrap items-center gap-x-2 gap-y-0.5 tabular-nums">
                    <span>{t("GPU {index}", { index: g.index })}</span><span className="text-muted-foreground [overflow-wrap:anywhere]">{g.name}</span>
                    <span>{(g.free_for == null || g.free_for < 60 ? t("{gib} of {gib2} free, just seen free", { gib: gib(g.free), gib2: gib(g.total) }) : t("{gib} of {gib2} free, for at least {dur}", { gib: gib(g.free), gib2: gib(g.total), dur: dur(g.free_for) }))}</span>
                    {i < result.n && m.gpus.length > result.n && <StatusChip tone="info">{t("Best fit")}</StatusChip>}
                  </li>
                ))}</ul>
              </li>
            ))}</ol>
          </>
        )}
        {result && result.r.silent.length > 0 && (
          <p className="text-xs text-muted-foreground [overflow-wrap:anywhere]">{t("Not counted, because there is no recent measurement: {silent}.", { silent: result.r.silent.map((s) => (s.age == null ? s.name : t("{name} (last one {ago} ago)", { name: s.name, ago: ago(s.age) }))).join(", ") })}</p>
        )}
      </div>
    </section>
  );
}
