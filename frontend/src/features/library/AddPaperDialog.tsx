import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FileUp, Plus } from "lucide-react";
import { useState, type FormEvent } from "react";
import { toast } from "sonner";

import { api, type AddedPaper, type Sharing } from "@/api/client";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

import { SharingPicker } from "./SharingPicker";

function describe(r: AddedPaper): string {
  const missing = r.chunks - r.embedded;
  if (r.no_text) return `"${r.title}" eklendi ama PDF'te metin bulunamadı (taranmış olabilir).`;
  const base = `"${r.title}" eklendi: ${r.pages} sayfa, ${r.chunks} parça.`;
  return missing ? `${base} Model kapalıydı; ${missing} parça şimdilik sadece kelime aramasında.` : base;
}

export function AddPaperDialog({ onAdded }: { onAdded: (id: number) => void }) {
  const [open, setOpen] = useState(false);
  const [sharing, setSharing] = useState<Sharing>({ visibility: "lab", group_ids: [] });
  const qc = useQueryClient();

  const done = (r: AddedPaper) => {
    qc.invalidateQueries({ queryKey: ["papers"] });
    toast.success(describe(r));
    setOpen(false);
    onAdded(r.id);
  };
  const fail = (e: Error) => toast.error(e.message);

  const arxiv = useMutation({ mutationFn: (id: string) => api.addArxiv(id, sharing), onSuccess: done, onError: fail });
  const upload = useMutation({ mutationFn: api.uploadPdf, onSuccess: done, onError: fail });
  const busy = arxiv.isPending || upload.isPending;

  const submitArxiv = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    arxiv.mutate(String(new FormData(e.currentTarget).get("arxiv_id") ?? ""));
  };
  const submitPdf = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    form.set("visibility", sharing.visibility);
    sharing.group_ids.forEach((g) => form.append("group_ids", String(g)));
    upload.mutate(form);
  };

  return (
    <Dialog open={open} onOpenChange={(o) => !busy && setOpen(o)}>
      <DialogTrigger asChild>
        <Button size="sm"><Plus /> Makale ekle</Button>
      </DialogTrigger>
      <DialogContent className="max-h-[90svh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Makale ekle</DialogTitle>
          <DialogDescription>arXiv kimliğiyle ya da PDF yükleyerek. Metin parçalanır ve aranabilir olur.</DialogDescription>
        </DialogHeader>
        <SharingPicker value={sharing} onChange={setSharing} />
        <Tabs defaultValue="arxiv">
          <TabsList className="w-full">
            <TabsTrigger value="arxiv">arXiv</TabsTrigger>
            <TabsTrigger value="pdf">PDF</TabsTrigger>
          </TabsList>
          <TabsContent value="arxiv">
            <form onSubmit={submitArxiv} className="grid gap-3 pt-2">
              <div className="grid gap-1.5">
                <Label htmlFor="arxiv_id">arXiv kimliği ya da bağlantısı</Label>
                <Input id="arxiv_id" name="arxiv_id" placeholder="2401.01234" required autoFocus />
              </div>
              <DialogFooter>
                <Button type="submit" disabled={busy}>{arxiv.isPending ? "İndiriliyor…" : "Ekle"}</Button>
              </DialogFooter>
            </form>
          </TabsContent>
          <TabsContent value="pdf">
            <form onSubmit={submitPdf} className="grid gap-3 pt-2">
              <div className="grid gap-1.5">
                <Label htmlFor="file">PDF dosyası (en fazla 50 MB)</Label>
                <Input id="file" name="file" type="file" accept="application/pdf" required />
              </div>
              <div className="grid gap-1.5">
                <Label htmlFor="title">Başlık</Label>
                <Input id="title" name="title" placeholder="Boş bırakılırsa dosya adı kullanılır" />
              </div>
              <div className="grid gap-1.5">
                <Label htmlFor="authors">Yazarlar</Label>
                <Input id="authors" name="authors" />
              </div>
              <DialogFooter>
                <Button type="submit" disabled={busy}>
                  <FileUp /> {upload.isPending ? "Yükleniyor…" : "Yükle"}
                </Button>
              </DialogFooter>
            </form>
          </TabsContent>
        </Tabs>
      </DialogContent>
    </Dialog>
  );
}
