import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, Lock, Trash2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { toast } from "sonner";

import { api, type Paper, type Sharing } from "@/api/client";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { date } from "@/lib/format";

import { RelatedPapers } from "./RelatedPapers";
import { SharingPicker, VisibilityIcon, visibilityLabel } from "./SharingPicker";

function ShareSection({ p, onSaved }: { p: Paper; onSaved: () => void }) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState<Sharing>({ visibility: p.visibility, group_ids: p.groups.map((g) => g.id) });
  const save = useMutation({
    mutationFn: () => api.share(p.id, value),
    onSuccess: () => {
      setEditing(false);
      toast.success("Kimin göreceği güncellendi");
      onSaved();
    },
    onError: (e: Error) => toast.error(e.message),
  });

  if (!editing) {
    return (
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="inline-flex items-center gap-1.5"><VisibilityIcon v={p.visibility} /> {visibilityLabel(p.visibility)}</span>
        {p.groups.map((g) => <Badge key={g.id} variant="outline">{g.name}</Badge>)}
        {p.mine && <Button variant="link" size="sm" className="h-auto px-0" onClick={() => setEditing(true)}>Değiştir</Button>}
      </div>
    );
  }
  return (
    <div className="bg-muted/40 grid gap-3 rounded-lg border p-3">
      <SharingPicker value={value} onChange={setValue} />
      <div className="flex gap-2">
        <Button size="sm" onClick={() => save.mutate()} disabled={save.isPending}>Kaydet</Button>
        <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>Vazgeç</Button>
      </div>
    </div>
  );
}

export function PaperDetail({ id, onDeleted, onOpen }: { id: number; onDeleted: () => void; onOpen?: (id: number) => void }) {
  const qc = useQueryClient();
  const paper = useQuery({ queryKey: ["paper", id], queryFn: () => api.paper(id) });
  const [body, setBody] = useState("");
  const [page, setPage] = useState("");
  const [onlyMe, setOnlyMe] = useState(false);
  const [confirming, setConfirming] = useState(false);

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["paper", id] });
    qc.invalidateQueries({ queryKey: ["papers"] });
    qc.invalidateQueries({ queryKey: ["group"] });
    qc.invalidateQueries({ queryKey: ["groups"] });
  };
  const addNote = useMutation({
    mutationFn: () => api.addNote(id, body, page ? Number(page) : null, onlyMe ? "private" : "shared"),
    onSuccess: () => {
      setBody("");
      setPage("");
      refresh();
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const delNote = useMutation({ mutationFn: api.deleteNote, onSuccess: refresh,
                                onError: (e: Error) => toast.error(e.message) });
  const delPaper = useMutation({
    mutationFn: () => api.deletePaper(id),
    onSuccess: () => {
      refresh();
      toast.success("Makale silindi");
      onDeleted();
    },
    onError: (e: Error) => toast.error(e.message),
  });

  if (paper.isPending) return <Skeleton className="h-64 w-full" />;
  if (paper.isError) return <p className="text-destructive text-sm">{paper.error.message}</p>;
  const p = paper.data;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (body.trim()) addNote.mutate();
  };

  return (
    <article className="grid gap-5">
      <header className="grid gap-2">
        <h2 className="text-2xl leading-tight font-semibold tracking-tight text-balance">{p.title}</h2>
        {p.authors && <p className="text-muted-foreground text-sm">{p.authors}</p>}
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <Badge variant="secondary">{p.pages} sayfa</Badge>
          <span className="text-muted-foreground">
            {p.mine ? "Siz eklediniz" : `Ekleyen: ${p.owner ?? "eski bir üye"}`}, {date(p.added_at)}
          </span>
          {p.arxiv_id && (
            <a className="text-primary inline-flex items-center gap-1 underline-offset-4 hover:underline"
               href={`https://arxiv.org/abs/${p.arxiv_id}`} target="_blank" rel="noreferrer">
              arXiv:{p.arxiv_id} <ExternalLink className="size-3.5" />
            </a>
          )}
          {p.mine && (confirming ? (
            <span className="ml-auto flex gap-1">
              <Button variant="destructive" size="sm" onClick={() => delPaper.mutate()} disabled={delPaper.isPending}>
                Notlarıyla birlikte sil
              </Button>
              <Button variant="ghost" size="sm" onClick={() => setConfirming(false)}>Vazgeç</Button>
            </span>
          ) : (
            <Button variant="ghost" size="sm" className="text-destructive ml-auto" onClick={() => setConfirming(true)}>
              <Trash2 /> Sil
            </Button>
          ))}
        </div>
        <ShareSection key={`${p.visibility}-${p.groups.map((g) => g.id).join(",")}`} p={p} onSaved={refresh} />
      </header>

      {p.abstract && <p className="max-w-prose text-[15px] leading-relaxed">{p.abstract}</p>}

      <RelatedPapers id={p.id} onOpen={onOpen} />

      <Separator />

      <section className="grid gap-3">
        <h3 className="font-semibold">Notlar <span className="text-muted-foreground font-normal">({p.notes.length})</span></h3>
        <form onSubmit={submit} className="grid gap-2">
          <Textarea value={body} onChange={(e) => setBody(e.target.value)} maxLength={10000}
                    placeholder="Bu makaleye dair bir not. Notlar da aramada ve sorularda kaynak olur." />
          <div className="flex flex-wrap items-center gap-2">
            <Input className="w-28" type="number" min={1} max={p.pages || undefined} value={page}
                   onChange={(e) => setPage(e.target.value)} placeholder="Sayfa" aria-label="Sayfa numarası" />
            <label className="flex items-center gap-1.5 text-sm">
              <input type="checkbox" checked={onlyMe} onChange={(e) => setOnlyMe(e.target.checked)} className="accent-primary" />
              Yalnızca ben göreyim
            </label>
            <Button type="submit" className="ml-auto" disabled={!body.trim() || addNote.isPending}>Notu kaydet</Button>
          </div>
        </form>
        {p.notes.length === 0 ? (
          <p className="text-muted-foreground text-sm">Henüz not yok.</p>
        ) : (
          <ul className="grid gap-2">
            {p.notes.map((n) => (
              <li key={n.id} className="bg-muted/50 rounded-md border px-3 py-2">
                <div className="text-muted-foreground mb-1 flex items-center gap-2 text-xs">
                  <span className="text-foreground font-medium">{n.mine ? "Siz" : n.author ?? "Eski bir üye"}</span>
                  {n.page && <Badge variant="outline">s. {n.page}</Badge>}
                  {n.visibility === "private" && (
                    <span className="inline-flex items-center gap-1"><Lock className="size-3" /> yalnızca siz</span>
                  )}
                  <span>{date(n.created_at)}</span>
                  {(n.mine || p.mine) && (
                    <Button variant="ghost" size="sm" className="ml-auto h-7" onClick={() => delNote.mutate(n.id)}>
                      Sil
                    </Button>
                  )}
                </div>
                <p className="text-sm whitespace-pre-wrap">{n.body}</p>
              </li>
            ))}
          </ul>
        )}
      </section>
    </article>
  );
}
