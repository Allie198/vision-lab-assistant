import { useQuery } from "@tanstack/react-query";
import { CircleAlert, HardDrive, MemoryStick, Thermometer } from "lucide-react";

import { api, type GpuStatus, type MachineStatus } from "@/api/client";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ago, bytes, gb } from "@/lib/format";
import { cn } from "@/lib/utils";

const REFRESH_MS = 15_000;

function Meter({ value, className }: { value: number; className?: string }) {
  return (
    <div className="bg-muted h-2 overflow-hidden rounded-full" role="presentation">
      <div className={cn("h-full rounded-full transition-[width]", className)} style={{ width: `${Math.min(100, value)}%` }} />
    </div>
  );
}

function GpuRow({ g }: { g: GpuStatus }) {
  const memPct = (g.mem_used_mb / Math.max(1, g.mem_total_mb)) * 100;
  return (
    <li className={cn("grid gap-1.5 rounded-md border px-3 py-2", g.free && "border-emerald-500/50 bg-emerald-500/5")}>
      <div className="flex items-center gap-2 text-sm">
        <span className="font-medium tabular-nums">GPU {g.index}</span>
        <span className="text-muted-foreground truncate">{g.name}</span>
        {g.free ? <Badge className="ml-auto bg-emerald-600 text-white">Boş</Badge>
          : <Badge variant="secondary" className="ml-auto">Kullanımda</Badge>}
      </div>
      <div className="grid grid-cols-[4.5rem_minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1 text-xs">
        <span className="text-muted-foreground">Kullanım</span>
        <Meter value={g.util} className={g.util > 80 ? "bg-amber-500" : "bg-primary"} />
        <span className="w-24 text-right tabular-nums">%{g.util}</span>
        <span className="text-muted-foreground">Bellek</span>
        <Meter value={memPct} className={memPct > 90 ? "bg-amber-500" : "bg-primary"} />
        <span className="w-24 text-right tabular-nums">{gb(g.mem_used_mb)} / {gb(g.mem_total_mb)}</span>
      </div>
      <div className={cn("text-muted-foreground flex items-center gap-1 text-xs", g.temp >= 85 && "text-destructive")}>
        <Thermometer className="size-3.5" /> {g.temp} °C
      </div>
    </li>
  );
}

function MachineCard({ m }: { m: MachineStatus }) {
  const memUsed = m.mem_total && m.mem_available != null ? m.mem_total - m.mem_available : null;
  return (
    <Card className={cn("gap-3", m.state === "down" && "border-destructive/50")}>
      <CardHeader className="flex flex-row items-center gap-2">
        <CardTitle className="text-base">{m.name}</CardTitle>
        <span className={cn("size-2 rounded-full", m.state === "ok" ? "bg-emerald-500"
          : m.state === "down" ? "bg-destructive" : "bg-muted-foreground")} />
        <span className="text-muted-foreground ml-auto text-xs">{ago(m.seen_ago)}</span>
      </CardHeader>
      <CardContent className="grid gap-3">
        {m.state === "down" && (
          <p className="text-destructive flex items-start gap-1.5 text-sm">
            <CircleAlert className="mt-0.5 size-4 shrink-0" />
            Cevap vermiyor{m.error ? `: ${m.error}` : ""}
          </p>
        )}
        {m.state === "waiting" && <p className="text-muted-foreground text-sm">İlk ölçüm bekleniyor…</p>}
        {m.state === "ok" && m.gpus.length === 0 && <p className="text-muted-foreground text-sm">GPU bulunamadı.</p>}
        {m.gpus.length > 0 && <ul className="grid gap-2">{m.gpus.map((g) => <GpuRow key={g.index} g={g} />)}</ul>}
        {(m.mem_total || m.disk_total) && (
          <div className="text-muted-foreground flex flex-wrap gap-x-4 gap-y-1 text-xs">
            {m.mem_total && <span className="flex items-center gap-1"><MemoryStick className="size-3.5" />
              RAM {bytes(memUsed)} / {bytes(m.mem_total)}</span>}
            {m.disk_total && <span className="flex items-center gap-1"><HardDrive className="size-3.5" />
              Disk boş {bytes(m.disk_free)} / {bytes(m.disk_total)}</span>}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export function MachinesView() {
  const machines = useQuery({ queryKey: ["machines"], queryFn: api.machines, refetchInterval: REFRESH_MS });
  const free = useQuery({ queryKey: ["free-gpus"], queryFn: api.freeGpus, refetchInterval: REFRESH_MS });

  return (
    <div className="grid gap-6">
      <div className="flex flex-wrap items-end gap-x-6 gap-y-3">
        <div className="mr-auto">
          <h1 className="text-xl font-semibold tracking-tight">Makineler</h1>
          <p className="text-muted-foreground text-sm">Her 15 saniyede yenilenir. Makinelere sadece salt-okunur ölçüm gider.</p>
        </div>
        <div className="text-right">
          <div className="text-4xl leading-none font-semibold tabular-nums">{free.data?.length ?? "–"}</div>
          <div className="text-muted-foreground text-sm">boş GPU</div>
        </div>
      </div>

      {free.data && free.data.length > 0 && (
        <div className="flex flex-wrap gap-2" aria-label="Boş GPU'lar, küçük kart önce">
          {free.data.map((g) => (
            <Badge key={`${g.machine}-${g.index}`} variant="outline" className="border-emerald-500/50 px-2.5 py-1 text-sm">
              {g.machine} · GPU {g.index} · {g.name} · {gb(g.mem_total_mb)}
            </Badge>
          ))}
        </div>
      )}

      {machines.isPending && <div className="grid gap-4 md:grid-cols-2"><Skeleton className="h-56" /><Skeleton className="h-56" /></div>}
      {machines.isError && <p className="text-destructive text-sm">Sunucuya ulaşılamadı: {machines.error.message}</p>}
      <div className="grid gap-4 md:grid-cols-2">
        {machines.data?.map((m) => <MachineCard key={m.name} m={m} />)}
      </div>
    </div>
  );
}
