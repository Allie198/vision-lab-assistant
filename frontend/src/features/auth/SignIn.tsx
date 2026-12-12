import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { api } from "@/api/client";
import { ThemeToggle } from "@/components/theme";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

type Mode = "login" | "register";

function Field({ id, label, hint, ...props }: { id: string; label: string; hint?: string } & React.ComponentProps<"input">) {
  return (
    <div className="grid gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      <Input id={id} name={id} {...props} />
      {hint && <p className="text-muted-foreground text-xs">{hint}</p>}
    </div>
  );
}

/** Sign in, or open an account. With no accounts yet, the first one is opened here and becomes the admin. */
export function SignIn({ needsInvite, onSignedIn }: { needsInvite: boolean; onSignedIn: () => void }) {
  const firstRun = !needsInvite;
  const [mode, setMode] = useState<Mode>(firstRun ? "register" : "login");

  const submit = useMutation({
    mutationFn: async (form: FormData) => {
      const v = (k: string) => String(form.get(k) ?? "");
      if (mode === "login") return api.login(v("username"), v("password"));
      return api.register({ username: v("username"), display_name: v("display_name"), password: v("password"),
                            invite: firstRun ? null : v("invite") });
    },
    onSuccess: onSignedIn,
  });

  const onSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    submit.mutate(new FormData(e.currentTarget));
  };
  const switchTo = (m: Mode) => {
    submit.reset();
    setMode(m);
  };

  return (
    <div className="bg-muted/30 grid min-h-screen place-items-center px-4 py-10">
      <div className="absolute top-3 right-3"><ThemeToggle /></div>
      <Card className="w-full max-w-sm">
        <CardHeader>
          <CardTitle className="text-xl">İTÜ Vision Lab Assistant</CardTitle>
          <CardDescription>
            {firstRun ? "Kurulum: ilk hesabı açın. Bu hesap laboratuvarın yöneticisi olur ve diğer üyeleri davet eder."
              : mode === "login" ? "Lab hesabınızla giriş yapın."
              : "Yöneticinin verdiği davet koduyla hesap açın."}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={onSubmit} className="grid gap-4" key={mode}>
            <Field id="username" label="Kullanıcı adı" autoComplete="username" required autoFocus
                   autoCapitalize="none" spellCheck={false} maxLength={32} />
            {mode === "register" && (
              <Field id="display_name" label="Adınız" autoComplete="name" maxLength={80}
                     hint="Gruplarda ve notlarda bu ad görünür." />
            )}
            <Field id="password" label="Şifre" type="password" required maxLength={200}
                   autoComplete={mode === "login" ? "current-password" : "new-password"}
                   minLength={mode === "register" ? 10 : undefined}
                   hint={mode === "register" ? "En az 10 karakter." : undefined} />
            {mode === "register" && !firstRun && (
              <Field id="invite" label="Davet kodu" required autoComplete="off" spellCheck={false} />
            )}
            {submit.isError && <p className="text-destructive text-sm" role="alert">{submit.error.message}</p>}
            <Button type="submit" disabled={submit.isPending}>
              {mode === "login" ? "Giriş yap" : firstRun ? "Yönetici hesabını aç" : "Hesap aç"}
            </Button>
            {!firstRun && (
              <p className="text-muted-foreground text-center text-sm">
                {mode === "login" ? "Davet kodunuz mu var? " : "Hesabınız var mı? "}
                <button type="button" className="text-foreground font-medium underline-offset-4 hover:underline"
                        onClick={() => switchTo(mode === "login" ? "register" : "login")}>
                  {mode === "login" ? "Hesap açın" : "Giriş yapın"}
                </button>
              </p>
            )}
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
