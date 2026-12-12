import { useQuery } from "@tanstack/react-query";
import { FileText, Search, StickyNote } from "lucide-react";
import { useDeferredValue, useState } from "react";

import { api } from "@/api/client";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

import { AddPaperDialog } from "./AddPaperDialog";
import { PaperDetail } from "./PaperDetail";
import { VisibilityIcon } from "./SharingPicker";

export function LibraryView() {
  const [selected, setSelected] = useState<number | null>(null);
  const [q, setQ] = useState("");
  const query = useDeferredValue(q.trim());

  const papers = useQuery({ queryKey: ["papers"], queryFn: () => api.papers() });
  const hits = useQuery({ queryKey: ["search", query], queryFn: () => api.search(query), enabled: query.length > 1 });
  const current = selected ?? papers.data?.[0]?.id ?? null;

  return (
    <div className="grid gap-6 md:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
      <aside className="grid content-start gap-3">
        <div className="flex items-center justify-between gap-2">
          <h1 className="text-xl font-semibold tracking-tight">Kütüphane</h1>
          <AddPaperDialog onAdded={setSelected} />
        </div>
        <div className="relative">
          <Search className="text-muted-foreground absolute top-2.5 left-2.5 size-4" />
          <Input className="pl-8" value={q} onChange={(e) => setQ(e.target.value)}
                 placeholder="Makalelerde ve notlarda ara" aria-label="Ara" />
        </div>

        {query.length > 1 ? (
          <ul className="grid gap-1.5">
            {hits.isPending && <Skeleton className="h-20" />}
            {hits.data?.length === 0 && <p className="text-muted-foreground text-sm">Sonuç yok.</p>}
            {hits.data?.map((h) => (
              <li key={`${h.kind}-${h.id}`}>
                <button onClick={() => setSelected(h.paper_id)}
                        className="hover:bg-accent w-full rounded-md border px-3 py-2 text-left">
                  <div className="flex items-center gap-1.5 text-sm font-medium">
                    {h.kind === "note" ? <StickyNote className="size-3.5" /> : <FileText className="size-3.5" />}
                    <span className="truncate">{h.title}</span>
                    {h.page && <span className="text-muted-foreground ml-auto shrink-0 text-xs">s. {h.page}</span>}
                  </div>
                  <p className="text-muted-foreground mt-1 line-clamp-2 text-xs">{h.text}</p>
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <ul className="grid gap-1">
            {papers.isPending && Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="h-14" />)}
            {papers.isError && <p className="text-destructive text-sm">Sunucuya ulaşılamadı: {papers.error.message}</p>}
            {papers.data?.map((p) => (
              <li key={p.id}>
                <button onClick={() => setSelected(p.id)}
                        className={cn("w-full rounded-md px-3 py-2 text-left transition-colors hover:bg-accent",
                                      current === p.id && "bg-accent")}>
                  <div className="line-clamp-2 text-sm font-medium">{p.title}</div>
                  <div className="text-muted-foreground mt-0.5 flex items-center gap-2 text-xs">
                    <VisibilityIcon v={p.visibility} className="size-3" />
                    {!p.mine && p.owner && <span className="truncate">{p.owner}</span>}
                    <span className="shrink-0">{p.pages} sayfa</span>
                    {p.notes > 0 && <span className="shrink-0">{p.notes} not</span>}
                    {p.arxiv_id && <span>arXiv</span>}
                  </div>
                </button>
              </li>
            ))}
          </ul>
        )}
      </aside>

      <Card className="min-h-80">
        <CardContent>
          {current != null ? (
            <PaperDetail key={current} id={current} onDeleted={() => setSelected(null)} onOpen={setSelected} />
          ) : papers.isSuccess ? (
            <div className="grid place-items-center gap-2 py-16 text-center">
              <FileText className="text-muted-foreground size-8" />
              <p className="font-medium">Kütüphane boş</p>
              <p className="text-muted-foreground max-w-xs text-sm">
                arXiv kimliğiyle ya da PDF yükleyerek ilk makaleyi ekle. Sonra notlarına ve sorularına kaynak olur.
              </p>
            </div>
          ) : null}
        </CardContent>
      </Card>
    </div>
  );
}
