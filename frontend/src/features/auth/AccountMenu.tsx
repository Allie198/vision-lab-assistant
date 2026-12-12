import { useMutation } from "@tanstack/react-query";
import { Check, Copy, KeyRound, LogOut, UserPlus, UserRound } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { toast } from "sonner";

import { api, type Invite } from "@/api/client";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { date } from "@/lib/format";

import { useSession } from "./session";

/** Fired by the Machines page when the monitoring service wants a password typed in the last few minutes. */
export const REAUTH = "vla:reauth";

function InviteDialog({ invite, onClose }: { invite: Invite | null; onClose: () => void }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    if (!invite) return;
    await navigator.clipboard.writeText(invite.code);
    setCopied(true);
  };
  return (
    <Dialog open={invite != null} onOpenChange={(o) => { if (!o) { setCopied(false); onClose(); } }}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Davet kodu</DialogTitle>
          <DialogDescription>
            Bu kodu davet ettiğiniz kişiye iletin. Bir kez kullanılabilir ve {invite ? date(invite.expires_at) : ""} tarihine
            kadar geçerlidir. Kod bir daha gösterilmez.
          </DialogDescription>
        </DialogHeader>
        <div className="flex gap-2">
          <Input readOnly value={invite?.code ?? ""} className="font-mono text-xs" onFocus={(e) => e.target.select()} />
          <Button variant="outline" onClick={copy} aria-label="Kopyala">{copied ? <Check /> : <Copy />}</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function PasswordDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const change = useMutation({
    mutationFn: (f: FormData) => api.changePassword(String(f.get("old")), String(f.get("new"))),
    onSuccess: () => {
      toast.success("Şifre değişti. Diğer cihazlardaki oturumlar kapatıldı.");
      onClose();
    },
  });
  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    change.mutate(new FormData(e.currentTarget));
  };
  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) { change.reset(); onClose(); } }}>
      <DialogContent className="sm:max-w-sm">
        <DialogHeader><DialogTitle>Şifreyi değiştir</DialogTitle></DialogHeader>
        <form onSubmit={submit} className="grid gap-3">
          <div className="grid gap-1.5">
            <Label htmlFor="old">Şu anki şifre</Label>
            <Input id="old" name="old" type="password" autoComplete="current-password" required />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="new">Yeni şifre</Label>
            <Input id="new" name="new" type="password" autoComplete="new-password" minLength={10} required />
          </div>
          {change.isError && <p className="text-destructive text-sm" role="alert">{change.error.message}</p>}
          <DialogFooter><Button type="submit" disabled={change.isPending}>Değiştir</Button></DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/** Asks for the password again when the monitoring service needs a recent sign-in (adding a machine). */
function ReauthDialog() {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const on = () => setOpen(true);
    window.addEventListener(REAUTH, on);
    return () => window.removeEventListener(REAUTH, on);
  }, []);
  const confirm = useMutation({
    mutationFn: (f: FormData) => api.confirm(String(f.get("password"))),
    onSuccess: () => {
      setOpen(false);
      toast.success("Onaylandı. İşlemi tekrar deneyin.");
    },
  });
  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    confirm.mutate(new FormData(e.currentTarget));
  };
  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) confirm.reset(); setOpen(o); }}>
      <DialogContent className="sm:max-w-sm">
        <DialogHeader>
          <DialogTitle>Şifrenizi tekrar girin</DialogTitle>
          <DialogDescription>Makine eklemek ve anahtarları değiştirmek son 5 dakikada girilmiş bir şifre ister.</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="grid gap-3">
          <Input name="password" type="password" autoComplete="current-password" aria-label="Şifre" required autoFocus />
          {confirm.isError && <p className="text-destructive text-sm" role="alert">{confirm.error.message}</p>}
          <DialogFooter><Button type="submit" disabled={confirm.isPending}>Onayla</Button></DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function AccountMenu() {
  const { user, signOut } = useSession();
  const [invite, setInvite] = useState<Invite | null>(null);
  const [password, setPassword] = useState(false);
  const makeInvite = useMutation({ mutationFn: api.invite, onSuccess: setInvite,
                                   onError: (e: Error) => toast.error(e.message) });

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" size="sm" className="max-w-48 gap-1.5">
            <UserRound /> <span className="truncate">{user.display_name}</span>
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-56">
          <div className="px-2 py-1.5 text-sm">
            <div className="truncate font-medium">{user.display_name}</div>
            <div className="text-muted-foreground truncate text-xs">
              @{user.username}{user.is_admin ? " · yönetici" : ""}
            </div>
          </div>
          {user.is_admin && (
            <DropdownMenuItem onSelect={() => makeInvite.mutate()}><UserPlus /> Davet kodu oluştur</DropdownMenuItem>
          )}
          <DropdownMenuItem onSelect={() => setPassword(true)}><KeyRound /> Şifreyi değiştir</DropdownMenuItem>
          <DropdownMenuItem onSelect={() => void signOut()}><LogOut /> Çıkış yap</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <InviteDialog invite={invite} onClose={() => setInvite(null)} />
      <PasswordDialog open={password} onClose={() => setPassword(false)} />
      <ReauthDialog />
    </>
  );
}
