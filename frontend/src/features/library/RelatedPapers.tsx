import { useQuery } from "@tanstack/react-query";
import { Network } from "lucide-react";

import { api, type RelatedPaper } from "@/api/client";

function why(r: RelatedPaper): string {
  if (r.reason === "author") return `Ortak yazar: ${(r.shared_authors ?? []).join(", ")}`;
  if (r.reason === "similar") return "İçerik olarak benzer";
  return "Benzer bir makale üzerinden bağlı";
}

/** Papers the graph links to this one: a shared author, similar content, or one similar paper in between. */
export function RelatedPapers({ id, onOpen }: { id: number; onOpen?: (id: number) => void }) {
  const related = useQuery({ queryKey: ["related", id], queryFn: () => api.related(id) });
  if (!related.data?.length) return null;
  return (
    <section className="grid gap-2">
      <h3 className="flex items-center gap-1.5 font-semibold"><Network className="size-4" /> İlgili makaleler</h3>
      <ul className="grid gap-1">
        {related.data.map((r) => (
          <li key={r.id}>
            <button onClick={() => onOpen?.(r.id)} disabled={!onOpen}
                    className="hover:bg-accent w-full rounded-md px-3 py-2 text-left disabled:hover:bg-transparent">
              <div className="line-clamp-1 text-sm font-medium">{r.title}</div>
              <div className="text-muted-foreground text-xs">{why(r)}</div>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
