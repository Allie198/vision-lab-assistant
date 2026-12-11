import type { Gpu, Machine, Mount } from "./monitor";

/** Ages grow while the page waits for the next answer, so a failed refresh never leaves old numbers looking new. */
export const aged = (m: Machine, seconds: number): Machine => (m.age == null ? m : { ...m, age: m.age + Math.max(0, seconds) });

/** The rule of "Find a free GPU": nobody holds it and nothing small computes on it. */
export const isFree = (g: Gpu) => g.state === "free" && (g.util == null || g.util < 5);

/** As df and the alerts count it: space kept for root is not free. */
export function diskPct(x: Pick<Mount, "used" | "size" | "avail">): number | null {
  if (x.used == null) return null;
  const total = x.avail != null ? x.used + Math.max(x.avail, 0) : x.size;
  return total ? Math.round((100 * x.used) / total) : null;
}
