import { useCallback, useEffect, useState } from "react";
import { Copy, Loader2, Plus, Server } from "lucide-react";
import { toast } from "sonner";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { FindGpu } from "@/features/machines/components/find-gpu";
import { MachineAlerts } from "@/features/machines/components/machine-alerts";
import { MachineCard } from "@/features/machines/components/machine-card";
import { aged } from "@/features/machines/machine-state";
import { monitorApi, type Machine, type NewMachine } from "@/features/machines/monitor";
import { cn } from "@/lib/utils";
import { locale, rich, serverText, t as tr } from "@/features/machines/lib/i18n";
import { PageHead } from "@/features/machines/lib/shell";

const EMPTY: NewMachine = { class: "personal", name: "", host: "", port: 22, ssh_user: "" };

/** Add a machine: details, the key line, the connection test, the host key, first sample. A password is optional, used once, never stored (ADR 0043). */
function Wizard({ start, admin, onClose }: { start: Machine | null; admin: boolean; onClose: () => void }) {
  const [f, setF] = useState<NewMachine>(EMPTY);
  const [id, setId] = useState(start?.id ?? "");
  const [line, setLine] = useState("");
  const [fp, setFp] = useState("");
  const [withPassword, setWithPassword] = useState(false);
  const [password, setPassword] = useState("");
  const [confirmed, setConfirmed] = useState(!!start?.confirmed_fp && start.status !== "key_mismatch");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  useEffect(() => {
    if (!id) return;
    monitorApi.keyLine(id).then((r) => { setLine(r.key_line); setWithPassword(r.password_setup); }).catch((e) => setError(e.message));
    if (!start) { monitorApi.test(id).then((j) => j.status === "failed" && setError(serverText(j.error))).then(() => monitorApi.list())
      .then((l) => { const m = l.find((x) => x.id === id); if (m?.observed_fp && !m.confirmed_fp) setFp(m.observed_fp); }).catch((e) => setError(e.message)); return; }
    if (start.observed_fp && start.observed_fp !== start.confirmed_fp) setFp(start.observed_fp);
  }, [start, id]);

  async function run(fn: () => Promise<void>) {
    setBusy(true); setError("");
    try { await fn(); } catch (e) {
      setError(e instanceof Error ? e.message : tr("That did not work."));
    } finally { setBusy(false); }
  }
  const add = () => run(async () => { const r = await monitorApi.add({ ...f, port: Number(f.port) }); setId(r.id); setLine(r.key_line); });
  async function testNow() {
    const j = await monitorApi.test(id);
    if (j.status === "failed") throw new Error(serverText(j.error) || tr("The test failed."));
    const m = (await monitorApi.list()).find((x) => x.id === id);
    if (m?.status === "active" && !m.line_old) { setDone(true); setFp(""); }
    else if (m?.line_old) throw new Error(tr("The machine still has the old line. Replace it with the line above, or log in with the password."));
    else if (m?.observed_fp && m.observed_fp !== m.confirmed_fp) setFp(m.observed_fp);
  }
  const confirm = () => run(async () => { await monitorApi.confirm(id, fp); setFp(""); setConfirmed(true); if (!withPassword) await testNow(); });
  const login = () => run(async () => {
    const p = password;
    setPassword("");
    await monitorApi.installKey(id, p);
    await testNow();
  });
  const set = (k: keyof NewMachine) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value });

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90svh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{done ? tr("Connected") : start?.line_old ? tr("Renew the key line") : id ? tr("Connect the machine") : tr("Add a machine")}</DialogTitle>
          <DialogDescription>
            {done ? tr("The first measurements are in. They refresh every 15 seconds.")
              : id ? tr("Check that it is the right machine, then let our monitoring key in.") : tr("Monitoring only: the key we add can read measurements and nothing else.")}
          </DialogDescription>
        </DialogHeader>

        {!id && (
          <form className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); add(); }}>
            <div className="flex flex-col gap-1.5"><Label htmlFor="m-name">{tr("Name")}</Label><Input id="m-name" required value={f.name} onChange={set("name")} placeholder={"vision-gpu-1"} /></div>
            <div className="grid gap-4 sm:grid-cols-[1fr_6rem]">
              <div className="flex flex-col gap-1.5"><Label htmlFor="m-host">{tr("Address")}</Label><Input id="m-host" required value={f.host} onChange={set("host")} placeholder="160.75.52.87" autoComplete="off" /></div>
              <div className="flex flex-col gap-1.5"><Label htmlFor="m-port">{tr("Port")}</Label><Input id="m-port" required type="number" min={1} max={65535} value={f.port} onChange={set("port")} /></div>
            </div>
            <div className="flex flex-col gap-1.5"><Label htmlFor="m-user">{tr("User on that machine")}</Label><Input id="m-user" required value={f.ssh_user} onChange={set("ssh_user")} autoComplete="off" /></div>
            {admin && (
              <fieldset className="flex flex-col gap-1.5 text-sm"><legend className="mb-1.5 font-medium">{tr("Who sees it")}</legend>
                {([["personal", tr("Only me and admins")], ["pool", tr("Everyone in the lab")]] as const).map(([v, l]) => (
                  <label key={v} className="flex items-center gap-2"><input type="radio" name="class" checked={f.class === v} onChange={() => setF({ ...f, class: v })} /> {l}</label>
                ))}
              </fieldset>
            )}
            <Button type="submit" disabled={busy} className="w-fit">{busy && <Loader2 className="animate-spin" />} {tr("Make a key")}</Button>
          </form>
        )}

        {id && !done && (
          <div className="flex min-w-0 flex-col gap-4 text-sm">
            {withPassword && confirmed && !fp && (
              <form className="flex flex-col gap-2" onSubmit={(e) => { e.preventDefault(); login(); }}>
                <Label htmlFor="m-pass">{tr("Password of {ssh_user} on that machine", { ssh_user: start?.ssh_user ?? f.ssh_user })}</Label>
                <Input id="m-pass" type="password" required maxLength={256} autoComplete="off" value={password} onChange={(e) => setPassword(e.target.value)} />
                <p className="text-xs text-muted-foreground">{tr("Used once, now, to add our key. It is not stored.")}</p>
                <Button type="submit" className="w-fit" disabled={busy || !password}>{busy && <Loader2 className="animate-spin" />} {tr("Log in and connect")}</Button>
              </form>
            )}
            <details open={!withPassword} className="flex min-w-0 flex-col gap-2">
              <summary className={cn("cursor-pointer text-muted-foreground", !withPassword && "hidden")}>{tr("Add the key yourself instead")}</summary>
              <p>{(start?.line_old ? rich("On the machine, replace our old line (it ends in lab-monitor) with this one in {code}. The key can only run our read-only measurement script.", { code: <code>~/.ssh/authorized_keys</code> }) : rich("On the machine, add this one line to {code}. The key can only run our read-only measurement script.", { code: <code>~/.ssh/authorized_keys</code> }))}</p>
              <pre className="max-h-40 overflow-auto rounded-md bg-muted p-3 text-xs break-all whitespace-pre-wrap">{line || "…"}</pre>
              <Button size="sm" variant="outline" className="w-fit" disabled={!line}
                      onClick={() => navigator.clipboard.writeText(line).then(() => toast.success(tr("Copied")), () => toast.error(tr("Could not copy")))}><Copy /> {tr("Copy the line")}</Button>
            </details>
            {fp ? (
              <div className="flex flex-col gap-2 rounded-md border p-3">
                <p>{tr("The machine identified itself as:")}</p>
                <code className="text-xs break-all">{fp}</code>
                <p className="text-muted-foreground">{rich("Ask whoever runs the machine whether this is right, or run {code} on it. If it differs, stop here.", { code: <code>ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub</code> })}</p>
                <Button className="w-fit" disabled={busy} onClick={confirm}>{busy && <Loader2 className="animate-spin" />} {withPassword ? tr("It matches") : tr("It matches, connect")}</Button>
              </div>
            ) : (
              <Button className="w-fit" variant={withPassword ? "outline" : "default"} disabled={busy} onClick={() => run(testNow)}>{busy && <Loader2 className="animate-spin" />} {tr("Test the connection")}</Button>
            )}
          </div>
        )}

        {done && <Button className="w-fit" onClick={onClose}>{tr("See its measurements")}</Button>}
        {error && <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert>}
        {start && start.status === "new" && !done && (
          <Button size="sm" variant="ghost" className="w-fit text-destructive" disabled={busy}
                  onClick={() => run(async () => { await monitorApi.discard(start.id); onClose(); })}>{tr("Remove this machine")}</Button>
        )}
      </DialogContent>
    </Dialog>
  );
}

/** No accounts yet: the one person on this computer is the admin (backend/app/adapters/outbound/monitor_service.py). */
export function MachinesView() {
  const admin = true;
  const [rows, setRows] = useState<Machine[] | null>(null);
  const [error, setError] = useState("");
  const [got, setGot] = useState(0);       // when the rows arrived
  const [now, setNow] = useState(0);
  const [wizard, setWizard] = useState<{ start: Machine | null } | null>(null);
  const [enabled, setEnabled] = useState<boolean | null>(null);
  useEffect(() => { monitorApi.enabled().then((r) => setEnabled(r.enabled)).catch(() => setEnabled(true)); }, []);

  const load = useCallback(() => monitorApi.list().then((r) => { setRows(r); setGot(Date.now()); setError(""); })
    .catch((e) => setError(e instanceof Error ? e.message : tr("Could not load")))
    .finally(() => setNow(Date.now())), []);
  useEffect(() => { load(); const t = setInterval(load, 15_000), n = setInterval(() => setNow(Date.now()), 5_000); return () => { clearInterval(t); clearInterval(n); }; }, [load]);

  const groups = [
    { title: tr("Lab machines"), rows: (rows ?? []).filter((m) => m.class === "pool" || (m.shared && !m.own)) },
    { title: tr("My machines"), rows: (rows ?? []).filter((m) => m.class === "personal" && m.own) },
    { title: tr("Members' machines"), rows: (rows ?? []).filter((m) => m.class === "personal" && !m.own && !m.shared) },
  ].filter((g) => g.rows.length);

  if (enabled === false) return (
    <Empty><EmptyHeader><EmptyMedia variant="icon"><Server /></EmptyMedia><EmptyTitle>İzleme kurulmamış</EmptyTitle>
      <EmptyDescription>Bir kez <code>python monitor/make_env.py --ranges &lt;lab ağı&gt;</code> çalıştırıp <code>docker compose up -d</code> ile yeniden başlatın. Ayrıntı README'de.</EmptyDescription></EmptyHeader></Empty>
  );

  return (
    <div className="flex flex-col gap-6">
      <PageHead title={tr("Machines")} lead={tr("Which GPUs are free, and who is using the rest.")}
                action={<Button onClick={() => setWizard({ start: null })}><Plus /> {tr("Add a machine")}</Button>} />
      {error && <Alert variant="destructive"><AlertDescription>{error}{rows && " " + tr("What is shown was loaded at {when}. Trying again every 15 seconds.", { when: new Date(got).toLocaleTimeString(locale(), { timeStyle: "short" }) })}</AlertDescription></Alert>}
      {!rows && !error && <Loader2 className="size-4 animate-spin" aria-label={tr("Loading")} />}
      {rows?.length === 0 && (
        <Empty><EmptyHeader><EmptyMedia variant="icon"><Server /></EmptyMedia><EmptyTitle>{tr("No machines yet")}</EmptyTitle>
          <EmptyDescription>{tr("Add one to see its GPUs, memory and disks here.")}</EmptyDescription></EmptyHeader>
          <EmptyContent><Button onClick={() => setWizard({ start: null })}><Plus /> {tr("Add a machine")}</Button></EmptyContent></Empty>
      )}
      {!!rows?.length && <MachineAlerts />}
      {!!rows?.length && <FindGpu />}
      {groups.map((g) => (
        <div key={g.title} className="flex flex-col gap-3">
          <h2 className="text-base font-semibold">{g.title}</h2>
          {g.rows.map((m) => <MachineCard key={m.id} m={aged(m, (now - got) / 1000)} onSetUp={() => setWizard({ start: m })} />)}
        </div>
      ))}
      {wizard && <Wizard start={wizard.start} admin={admin} onClose={() => { setWizard(null); load(); }} />}
    </div>
  );
}
