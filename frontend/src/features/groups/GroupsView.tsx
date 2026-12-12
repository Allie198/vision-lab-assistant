import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Users } from "lucide-react";
import { useState, type FormEvent } from "react";
import { toast } from "sonner";

import { api } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

import { GroupDetail } from "./GroupDetail";

function NewGroupDialog({ onCreated }: { onCreated: (id: number) => void }) {
  const [open, setOpen] = useState(false);
  const qc = useQueryClient();
  const create = useMutation({
    mutationFn: api.createGroup,
    onSuccess: (g) => {
      qc.invalidateQueries({ queryKey: ["groups"] });
      setOpen(false);
      onCreated(g.id);
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    create.mutate(String(new FormData(e.currentTarget).get("name") ?? ""));
  };
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild><Button size="sm"><Plus /> Grup kur</Button></DialogTrigger>
      <DialogContent className="sm:max-w-sm">
        <DialogHeader>
          <DialogTitle>Grup kur</DialogTitle>
          <DialogDescription>Kurduktan sonra lab üyelerini ekleyin. Gruba gönderilen makaleleri ve notları üyeler görür.</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="grid gap-3">
          <Input name="name" placeholder="Örn. Segmentasyon okuma grubu" maxLength={80} required autoFocus
                 aria-label="Grup adı" />
          <DialogFooter><Button type="submit" disabled={create.isPending}>Kur</Button></DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function GroupsView() {
  const [selected, setSelected] = useState<number | null>(null);
  const groups = useQuery({ queryKey: ["groups"], queryFn: api.groups });
  const current = selected != null && groups.data?.some((g) => g.id === selected)
    ? selected : groups.data?.[0]?.id ?? null;

  return (
    <div className="grid gap-6 md:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
      <aside className="grid content-start gap-3">
        <div className="flex items-center justify-between gap-2">
          <h1 className="text-xl font-semibold tracking-tight">Gruplar</h1>
          <NewGroupDialog onCreated={setSelected} />
        </div>
        <ul className="grid gap-1">
          {groups.isPending && Array.from({ length: 3 }, (_, i) => <Skeleton key={i} className="h-14" />)}
          {groups.isError && <p className="text-destructive text-sm">{groups.error.message}</p>}
          {groups.data?.map((g) => (
            <li key={g.id}>
              <button onClick={() => setSelected(g.id)}
                      className={cn("w-full rounded-md px-3 py-2 text-left transition-colors hover:bg-accent",
                                    current === g.id && "bg-accent")}>
                <div className="truncate text-sm font-medium">{g.name}</div>
                <div className="text-muted-foreground mt-0.5 flex gap-2 text-xs">
                  <span>{g.members} üye</span>
                  <span>{g.papers} makale</span>
                </div>
              </button>
            </li>
          ))}
        </ul>
      </aside>

      <Card className="min-h-80">
        <CardContent>
          {current != null ? (
            <GroupDetail key={current} id={current} onGone={() => setSelected(null)} />
          ) : groups.isSuccess ? (
            <div className="grid place-items-center gap-2 py-16 text-center">
              <Users className="text-muted-foreground size-8" />
              <p className="font-medium">Henüz bir grubunuz yok</p>
              <p className="text-muted-foreground max-w-xs text-sm">
                Bir grup kurun ve lab üyelerini ekleyin. Gruba gönderdiğiniz makaleleri ve notları üyeler görür.
              </p>
            </div>
          ) : null}
        </CardContent>
      </Card>
    </div>
  );
}
