import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText, StickyNote, UserMinus, X } from "lucide-react";
import { useState, type FormEvent } from "react";
import { toast } from "sonner";

import { api, type FeedItem } from "@/api/client";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { useSession } from "@/features/auth/session";
import { PaperDetail } from "@/features/library/PaperDetail";
import { date } from "@/lib/format";

function FeedLine({ item, open }: { item: FeedItem; open: (id: number) => void }) {
  const who = item.actor ?? "Eski bir üye";
  return (
    <li className="flex gap-3">
      <span className="bg-muted mt-0.5 grid size-7 shrink-0 place-items-center rounded-full">
        {item.kind === "paper" ? <FileText className="size-3.5" /> : <StickyNote className="size-3.5" />}
      </span>
      <div className="min-w-0 text-sm">
        <p>
          <span className="font-medium">{who}</span>{" "}
          {item.kind === "paper" ? "bir makale paylaştı: " : "bir not yazdı: "}
          <button className="text-primary text-left underline-offset-4 hover:underline" onClick={() => open(item.paper_id)}>
            {item.title}
          </button>
        </p>
        {item.excerpt && <p className="text-muted-foreground mt-0.5 line-clamp-2">{item.excerpt}</p>}
        <p className="text-muted-foreground mt-0.5 text-xs">{date(item.at)}</p>
      </div>
    </li>
  );
}

export function GroupDetail({ id, onGone }: { id: number; onGone: () => void }) {
  const { user } = useSession();
  const qc = useQueryClient();
  const group = useQuery({ queryKey: ["group", id], queryFn: () => api.group(id) });
  const papers = useQuery({ queryKey: ["papers", { group: id }], queryFn: () => api.papers(id) });
  const people = useQuery({ queryKey: ["people"], queryFn: api.people });
  const [paper, setPaper] = useState<number | null>(null);
  const [confirming, setConfirming] = useState(false);

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["group", id] });
    qc.invalidateQueries({ queryKey: ["groups"] });
  };
  const fail = (e: Error) => toast.error(e.message);
  const add = useMutation({ mutationFn: (username: string) => api.addMember(id, username), onSuccess: refresh, onError: fail });
  const remove = useMutation({
    mutationFn: (userId: number) => api.removeMember(id, userId),
    onSuccess: (_, userId) => {
      if (userId === user.id) {
        qc.invalidateQueries({ queryKey: ["groups"] });
        toast.success("Gruptan çıktınız");
        onGone();
      } else refresh();
    },
    onError: fail,
  });
  const del = useMutation({
    mutationFn: () => api.deleteGroup(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["groups"] });
      toast.success("Grup silindi");
      onGone();
    },
    onError: fail,
  });

  if (group.isPending) return <Skeleton className="h-64 w-full" />;
  if (group.isError) return <p className="text-destructive text-sm">{group.error.message}</p>;
  const g = group.data;
  const owner = g.owner_id === user.id;
  const outside = (people.data ?? []).filter((p) => !g.members.some((m) => m.id === p.id));

  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const username = String(new FormData(e.currentTarget).get("username") ?? "");
    if (username) add.mutate(username);
  };

  return (
    <article className="grid gap-5">
      <header className="flex flex-wrap items-start gap-2">
        <div className="mr-auto min-w-0">
          <h2 className="text-2xl leading-tight font-semibold tracking-tight text-balance">{g.name}</h2>
          <p className="text-muted-foreground text-sm">Kuruldu: {date(g.created_at)}</p>
        </div>
        {owner ? (
          confirming ? (
            <span className="flex gap-1">
              <Button variant="destructive" size="sm" onClick={() => del.mutate()} disabled={del.isPending}>Grubu sil</Button>
              <Button variant="ghost" size="sm" onClick={() => setConfirming(false)}>Vazgeç</Button>
            </span>
          ) : (
            <Button variant="ghost" size="sm" className="text-destructive" onClick={() => setConfirming(true)}>Sil</Button>
          )
        ) : (
          <Button variant="ghost" size="sm" onClick={() => remove.mutate(user.id)} disabled={remove.isPending}>
            <UserMinus /> Gruptan çık
          </Button>
        )}
      </header>

      <section className="grid gap-2">
        <h3 className="font-semibold">Üyeler <span className="text-muted-foreground font-normal">({g.members.length})</span></h3>
        <ul className="flex flex-wrap gap-1.5">
          {g.members.map((m) => (
            <li key={m.id}>
              <Badge variant="secondary" className="gap-1 py-1 pr-1 text-sm font-normal">
                {m.display_name}
                {m.id === g.owner_id && <span className="text-muted-foreground text-xs">· sahibi</span>}
                {owner && m.id !== g.owner_id && (
                  <button className="hover:bg-background rounded-sm p-0.5" aria-label={`${m.display_name} adlı üyeyi çıkar`}
                          onClick={() => remove.mutate(m.id)}>
                    <X className="size-3.5" />
                  </button>
                )}
              </Badge>
            </li>
          ))}
        </ul>
        {owner && (
          <form onSubmit={submit} className="flex gap-2">
            <select name="username" aria-label="Eklenecek üye" defaultValue=""
                    className="border-input bg-background h-9 min-w-0 flex-1 rounded-md border px-3 text-sm">
              <option value="" disabled>
                {outside.length ? "Lab üyesi seçin" : "Eklenecek başka lab üyesi yok"}
              </option>
              {outside.map((p) => <option key={p.id} value={p.username}>{p.display_name} (@{p.username})</option>)}
            </select>
            <Button type="submit" variant="outline" disabled={!outside.length || add.isPending}>Ekle</Button>
          </form>
        )}
      </section>

      <Separator />

      <section className="grid gap-2">
        <h3 className="font-semibold">Gruptaki makaleler <span className="text-muted-foreground font-normal">({papers.data?.length ?? 0})</span></h3>
        {papers.data?.length === 0 && (
          <p className="text-muted-foreground text-sm">
            Henüz makale yok. Kütüphanede bir makaleyi açıp "Kim görür" kısmından bu gruba gönderebilirsiniz.
          </p>
        )}
        <ul className="grid gap-1">
          {papers.data?.map((p) => (
            <li key={p.id}>
              <button onClick={() => setPaper(p.id)} className="hover:bg-accent w-full rounded-md px-3 py-2 text-left">
                <div className="line-clamp-1 text-sm font-medium">{p.title}</div>
                <div className="text-muted-foreground text-xs">{p.owner ?? "Eski bir üye"} · {date(p.added_at)}</div>
              </button>
            </li>
          ))}
        </ul>
      </section>

      <Separator />

      <section className="grid gap-3">
        <h3 className="font-semibold">Son hareketler</h3>
        {g.feed.length === 0 ? (
          <p className="text-muted-foreground text-sm">Gruba gönderilen makaleler ve yazılan notlar burada görünür.</p>
        ) : (
          <ul className="grid gap-3">
            {g.feed.map((f, i) => <FeedLine key={`${f.kind}-${f.paper_id}-${i}`} item={f} open={setPaper} />)}
          </ul>
        )}
      </section>

      <Dialog open={paper != null} onOpenChange={(o) => !o && setPaper(null)}>
        <DialogContent className="max-h-[90svh] overflow-y-auto sm:max-w-3xl">
          <DialogTitle className="sr-only">Makale</DialogTitle>
          {paper != null && <PaperDetail key={paper} id={paper} onDeleted={() => { setPaper(null); refresh(); }} onOpen={setPaper} />}
        </DialogContent>
      </Dialog>
    </article>
  );
}
