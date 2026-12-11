import { Monitor, Moon, Sun } from "lucide-react";
import { ThemeProvider as NextThemes, useTheme } from "next-themes";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";

export function ThemeProvider({ children }: { children: ReactNode }) {
  return (
    <NextThemes attribute="class" defaultTheme="system" enableSystem disableTransitionOnChange>
      {children}
    </NextThemes>
  );
}

const NEXT = { light: "dark", dark: "system", system: "light" } as const;
const LABEL = { light: "Açık tema", dark: "Koyu tema", system: "Sistem teması" } as const;

export function ThemeToggle() {
  const { theme = "system", setTheme } = useTheme();
  const t = (theme in NEXT ? theme : "system") as keyof typeof NEXT;
  const Icon = t === "light" ? Sun : t === "dark" ? Moon : Monitor;
  return (
    <Button variant="ghost" size="icon" aria-label={LABEL[t]} title={LABEL[t]} onClick={() => setTheme(NEXT[t])}>
      <Icon />
    </Button>
  );
}
