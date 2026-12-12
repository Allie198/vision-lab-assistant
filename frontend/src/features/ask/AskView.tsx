import { useMutation } from "@tanstack/react-query";
import { FileText, Network, SendHorizontal, StickyNote } from "lucide-react";
import { Fragment, useState, type FormEvent, type ReactNode } from "react";

import { api, type Answer, type Hit } from "@/api/client";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";

const EXAMPLES = [
  "Kütüphanedeki makalelerde hangi segmentasyon yöntemleri karşılaştırılıyor?",
  "Notlarımda tekrar denenecek olarak işaretlediğim deneyler neler?",
];

// Turns "[1]" and "[2][3]" in the answer into links that jump to the source card.
function withCitations(text: string): ReactNode[] {
  return text.split(/(\[\d+\])/g).map((part, i) => {
    const m = part.match(/^\[(\d+)\]$/);
    if (!m) return <Fragment key={i}>{part}</Fragment>;
    return (
      <a key={i} href={`#source-${m[1]}`} onClick={(e) => {
        e.preventDefault();
        document.getElementById(`source-${m[1]}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }} className="bg-primary/10 text-primary mx-0.5 rounded px-1 text-xs font-semibold no-underline align-[1px]">
        {m[1]}
      </a>
    );
  });
}

// why a source came from the paper graph rather than from the search itself
const GRAPH_WHY: Record<string, string> = {
  author: "en iyi kaynaklardan biriyle ortak yazarı var",
  similar: "en iyi kaynaklardan birine içerikçe benziyor",
  neighbour: "benzer bir makale üzerinden bağlı",
};

function SourceCard({ hit, n }: { hit: Hit; n: number }) {
  return (
    <li id={`source-${n}`} className="scroll-mt-24 rounded-md border px-3 py-2">
      <div className="flex items-center gap-2 text-sm font-medium">
        <span className="bg-primary text-primary-foreground grid size-5 shrink-0 place-items-center rounded text-xs">
          {n}
        </span>
        {hit.kind === "note" ? <StickyNote className="size-3.5 shrink-0" /> : <FileText className="size-3.5 shrink-0" />}
        <span className="truncate">{hit.title}</span>
        {hit.page && <Badge variant="outline" className="ml-auto shrink-0">s. {hit.page}</Badge>}
      </div>
      {hit.via === "graph" && (
        <p className="text-muted-foreground mt-1 flex items-center gap-1 text-xs">
          <Network className="size-3" /> İlgili makale olarak eklendi: {GRAPH_WHY[hit.why ?? ""] ?? "grafikten"}
        </p>
      )}
      <p className="text-muted-foreground mt-1.5 line-clamp-4 text-sm">{hit.text}</p>
    </li>
  );
}

function Fallback({ a }: { a: Answer }) {
  if (a.fallback === "no_sources")
    return <p className="text-sm">Kütüphanede bu soruyla ilgili bir şey bulunamadı. Önce ilgili makaleyi ekle.</p>;
  return (
    <p className="text-sm">
      Dil modeline şu an ulaşılamıyor, o yüzden cevap yazılamadı. İlgili kaynaklar aşağıda; Ollama açılınca tekrar dene.
    </p>
  );
}

export function AskView() {
  const [question, setQuestion] = useState("");
  const ask = useMutation({ mutationFn: api.ask });

  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    if (question.trim()) ask.mutate(question.trim());
  };

  return (
    <div className="mx-auto grid max-w-3xl gap-5">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Kütüphaneye soru sor</h1>
        <p className="text-muted-foreground text-sm">
          Cevap yalnızca kütüphanedeki makalelerden ve notlardan yazılır; her iddia kaynağına bağlanır.
          Model yerelde çalışır, soru lab dışına çıkmaz.
        </p>
      </div>

      <form onSubmit={submit} className="grid gap-2">
        <Textarea value={question} onChange={(e) => setQuestion(e.target.value)} maxLength={2000} rows={3}
                  placeholder="Sorunu yaz…" aria-label="Soru"
                  onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) submit(); }} />
        <div className="flex flex-wrap items-center gap-2">
          {!ask.data && EXAMPLES.map((ex) => (
            <button key={ex} type="button" onClick={() => setQuestion(ex)}
                    className="text-muted-foreground hover:text-foreground rounded-full border px-3 py-1 text-xs">
              {ex}
            </button>
          ))}
          <Button type="submit" className="ml-auto" disabled={!question.trim() || ask.isPending}>
            <SendHorizontal /> {ask.isPending ? "Düşünüyor…" : "Sor"}
          </Button>
        </div>
      </form>

      {ask.isPending && <Skeleton className="h-40" />}
      {ask.isError && <p className="text-destructive text-sm">{ask.error.message}</p>}
      {ask.data && (
        <>
          <Card>
            <CardHeader><CardTitle className="text-base">Cevap</CardTitle></CardHeader>
            <CardContent className="leading-relaxed">
              {ask.data.answer ? <p className="whitespace-pre-wrap">{withCitations(ask.data.answer)}</p>
                : <Fallback a={ask.data} />}
            </CardContent>
          </Card>
          {ask.data.sources.length > 0 && (
            <section className="grid gap-2">
              <h2 className="text-sm font-semibold">Kaynaklar</h2>
              <ol className="grid gap-2">
                {ask.data.sources.map((h, i) => <SourceCard key={`${h.kind}-${h.id}`} hit={h} n={i + 1} />)}
              </ol>
            </section>
          )}
        </>
      )}
    </div>
  );
}
