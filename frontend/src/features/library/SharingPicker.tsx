import { useQuery } from "@tanstack/react-query";
import { Globe, Lock, Users } from "lucide-react";

import { api, type PaperVisibility, type Sharing } from "@/api/client";
import { cn } from "@/lib/utils";

const OPTIONS: { value: PaperVisibility; label: string; hint: string; Icon: typeof Globe }[] = [
  { value: "lab", label: "Tüm lab", hint: "Her lab üyesi görür.", Icon: Globe },
  { value: "groups", label: "Seçtiğim gruplar", hint: "Yalnızca seçilen grupların üyeleri görür.", Icon: Users },
  { value: "private", label: "Yalnızca ben", hint: "Aramada ve sorularda sadece size çıkar.", Icon: Lock },
];

export function visibilityLabel(v: PaperVisibility): string {
  return OPTIONS.find((o) => o.value === v)?.label ?? v;
}

export function VisibilityIcon({ v, className }: { v: PaperVisibility; className?: string }) {
  const Icon = OPTIONS.find((o) => o.value === v)?.Icon ?? Globe;
  return <Icon className={cn("size-3.5", className)} aria-label={visibilityLabel(v)} />;
}

/** Who sees a paper, and which groups' feeds it is posted to. */
export function SharingPicker({ value, onChange }: { value: Sharing; onChange: (s: Sharing) => void }) {
  const groups = useQuery({ queryKey: ["groups"], queryFn: api.groups });
  const toggle = (id: number) => onChange({
    ...value,
    group_ids: value.group_ids.includes(id) ? value.group_ids.filter((g) => g !== id) : [...value.group_ids, id],
  });
  const pick = (v: PaperVisibility) => onChange({ visibility: v, group_ids: v === "private" ? [] : value.group_ids });

  return (
    <fieldset className="grid gap-2">
      <legend className="mb-1.5 text-sm font-medium">Kim görür</legend>
      <div className="grid gap-1.5 sm:grid-cols-3">
        {OPTIONS.map(({ value: v, label, Icon }) => (
          <label key={v} className={cn(
            "flex cursor-pointer items-center gap-2 rounded-md border px-3 py-2 text-sm transition-colors",
            "has-[:focus-visible]:ring-ring/50 has-[:focus-visible]:ring-[3px]",
            value.visibility === v ? "border-primary bg-primary/5 font-medium" : "hover:bg-accent",
          )}>
            <input type="radio" name="visibility" value={v} checked={value.visibility === v}
                   onChange={() => pick(v)} className="sr-only" />
            <Icon className="size-4 shrink-0" /> {label}
          </label>
        ))}
      </div>
      <p className="text-muted-foreground text-xs">{OPTIONS.find((o) => o.value === value.visibility)?.hint}</p>

      {value.visibility !== "private" && (
        <div className="grid gap-1.5 pt-1">
          <p className="text-sm">
            {value.visibility === "groups" ? "Hangi gruplar görsün" : "Ayrıca şu grupların akışına gönder"}
          </p>
          {groups.data?.length === 0 && (
            <p className="text-muted-foreground text-xs">Üyesi olduğunuz bir grup yok. Gruplar sekmesinden kurabilirsiniz.</p>
          )}
          <div className="flex flex-wrap gap-1.5">
            {groups.data?.map((g) => (
              <label key={g.id} className={cn(
                "flex cursor-pointer items-center gap-1.5 rounded-md border px-2.5 py-1 text-sm",
                "has-[:focus-visible]:ring-ring/50 has-[:focus-visible]:ring-[3px]",
                value.group_ids.includes(g.id) ? "border-primary bg-primary/5" : "hover:bg-accent",
              )}>
                <input type="checkbox" checked={value.group_ids.includes(g.id)} onChange={() => toggle(g.id)}
                       className="accent-primary" />
                {g.name}
              </label>
            ))}
          </div>
        </div>
      )}
    </fieldset>
  );
}
