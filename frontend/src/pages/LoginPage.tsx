import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { post } from "../api/client";
import { useAuth } from "../api/hooks";
import { Button, ErrorNote, Field, Input } from "../components/ui";
import { clearOfflineData } from "../lib/offline";

function AuthShell({ title, subtitle, children }: { title: string; subtitle: string; children: ReactNode }) {
  return (
    <div className="flex min-h-dvh items-center justify-center px-4 py-10">
      <div className="w-full max-w-sm">
        <img src="/pwa-192.png" alt="" className="mx-auto mb-5 size-16 rounded-2xl" />
        <h1 className="text-center text-2xl font-bold">{title}</h1>
        <p className="mt-1 mb-6 text-center text-sm text-muted">{subtitle}</p>
        {children}
      </div>
    </div>
  );
}

// the codes /api/auth/google/callback sends back
const SIGN_IN_PROBLEMS: Record<string, string> = {
  failed: "Google sign-in didn't work. Try again.",
  banned: "This account has been banned.",
  password: "Sign in with your password for this account.",
};

export function LoginPage() {
  const qc = useQueryClient();
  const auth = useAuth();
  const [params] = useSearchParams();
  const problem = SIGN_IN_PROBLEMS[params.get("signin") ?? ""];
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [needsCode, setNeedsCode] = useState(false);
  const login = useMutation({
    mutationFn: () => post("/auth/login", { email, password, code: code || null }),
    onSuccess: async () => {
      await clearOfflineData();
      qc.resetQueries();
    },
    onError: (e) => {
      if (e.message.includes("authenticator")) setNeedsCode(true);
    },
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    login.mutate();
  }

  return (
    <AuthShell title="Will's Recipes" subtitle="A community recipe collection">
      {auth.data?.google && (
        <div className="mb-5 space-y-3">
          {problem && <ErrorNote error={problem} />}
          <Button variant="primary" className="w-full" onClick={async () => {
            await clearOfflineData(); // someone else may have used this device
            window.location.assign("/api/auth/google/start");
          }}>
            Sign in with Google
          </Button>
          <p className="text-center text-xs text-muted">or with a password</p>
        </div>
      )}
      <form onSubmit={submit} className="space-y-4">
        <Field label="Email">
          <Input type="text" inputMode="email" autoComplete="username" autoCapitalize="none" required
            value={email} onChange={(e) => setEmail(e.target.value)} />
        </Field>
        <Field label="Password">
          <Input type="password" autoComplete="current-password" required
            value={password} onChange={(e) => setPassword(e.target.value)} />
        </Field>
        {needsCode && (
          <Field label="6-digit code">
            <Input inputMode="numeric" autoComplete="one-time-code" autoFocus required maxLength={12}
              value={code} onChange={(e) => setCode(e.target.value)} />
          </Field>
        )}
        <ErrorNote error={login.error} />
        <Button type="submit" variant="primary" className="w-full" disabled={login.isPending}>
          Sign in
        </Button>
      </form>
      <p className="mt-6 text-center text-xs text-muted">
        <Link to="/privacy" className="underline">Privacy and rules</Link>
      </p>
    </AuthShell>
  );
}

export function SetupPage() {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const setup = useMutation({
    mutationFn: () => post("/auth/setup", { name, email, password }),
    onSuccess: () => qc.resetQueries(),
  });

  return (
    <AuthShell title="Welcome to Will's Recipes" subtitle="Create the first account. You can add more people afterwards.">
      <form onSubmit={(e) => { e.preventDefault(); setup.mutate(); }} className="space-y-4">
        <Field label="Your name">
          <Input required autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label="Email" hint="Used to sign in. Doesn't need to be a real address, e.g. will@home.">
          <Input type="text" inputMode="email" autoComplete="username" autoCapitalize="none" required
            value={email} onChange={(e) => setEmail(e.target.value)} />
        </Field>
        <Field label="Password" hint="At least 12 characters.">
          <Input type="password" autoComplete="new-password" minLength={12} required
            value={password} onChange={(e) => setPassword(e.target.value)} />
        </Field>
        <ErrorNote error={setup.error} />
        <Button type="submit" variant="primary" className="w-full" disabled={setup.isPending}>
          Create account
        </Button>
      </form>
    </AuthShell>
  );
}
