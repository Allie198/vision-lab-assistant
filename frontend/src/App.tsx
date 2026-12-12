import { BookOpen, Cpu, MessageSquareText, Users } from "lucide-react";
import { useEffect, useState } from "react";

import { ThemeToggle } from "@/components/theme";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { AskView } from "@/features/ask/AskView";
import { AccountMenu } from "@/features/auth/AccountMenu";
import { SessionGate } from "@/features/auth/session";
import { GroupsView } from "@/features/groups/GroupsView";
import { LibraryView } from "@/features/library/LibraryView";
import { MachinesView } from "@/features/machines/MachinesView";

const VIEWS = ["library", "groups", "ask", "machines"] as const;
type View = (typeof VIEWS)[number];

function viewFromHash(): View {
  const h = window.location.hash.slice(1);
  return (VIEWS as readonly string[]).includes(h) ? (h as View) : "library";
}

export default function App() {
  return <SessionGate><Shell /></SessionGate>;
}

function Shell() {
  const [view, setView] = useState<View>(viewFromHash);

  useEffect(() => {
    const on = () => setView(viewFromHash());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);

  const go = (v: string) => {
    window.location.hash = v;
    setView(v as View);
  };

  return (
    <Tabs value={view} onValueChange={go} className="min-h-svh gap-0">
      <header className="sticky top-0 z-10 border-b bg-background/90 backdrop-blur">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
          <div className="mr-auto leading-tight">
            <div className="font-semibold tracking-tight">Vision Lab Assistant</div>
            <div className="text-muted-foreground text-xs">İTÜ Vision Lab</div>
          </div>
          <TabsList className="order-3 w-full sm:order-none sm:w-auto max-sm:[&_svg]:hidden">
            <TabsTrigger value="library"><BookOpen /> Kütüphane</TabsTrigger>
            <TabsTrigger value="groups"><Users /> Gruplar</TabsTrigger>
            <TabsTrigger value="ask"><MessageSquareText /> Soru sor</TabsTrigger>
            <TabsTrigger value="machines"><Cpu /> Makineler</TabsTrigger>
          </TabsList>
          <div className="flex items-center gap-1">
            <AccountMenu />
            <ThemeToggle />
          </div>
        </div>
      </header>
      <main className="mx-auto w-full max-w-6xl px-4 py-6">
        <TabsContent value="library"><LibraryView /></TabsContent>
        <TabsContent value="groups"><GroupsView /></TabsContent>
        <TabsContent value="ask"><AskView /></TabsContent>
        <TabsContent value="machines"><MachinesView /></TabsContent>
      </main>
    </Tabs>
  );
}
