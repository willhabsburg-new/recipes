import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { del, get, patch, post } from "../api/client";
import { useIsAdmin, useMe, useModerationQueue } from "../api/hooks";
import type { User } from "../api/types";
import { Transfer } from "../components/Transfer";
import { Button, Card, cx, ErrorNote, Field, IconButton, Input, PageHeader, Toggle } from "../components/ui";
import { clearOfflineData } from "../lib/offline";
import { applyTheme, getThemeChoice, type ThemeChoice } from "../lib/theme";

export function SettingsPage() {
  const me = useMe();
  const qc = useQueryClient();
  const [theme, setTheme] = useState<ThemeChoice>(getThemeChoice);
  const logout = useMutation({
    mutationFn: () => post("/auth/logout"),
    onSuccess: async () => {
      await clearOfflineData();
      qc.resetQueries();
    },
  });
  const isAdmin = useIsAdmin();

  return (
    <div className="space-y-5">
      <PageHeader title="Settings">
        <Button variant="ghost" icon="logout" onClick={() => logout.mutate()}>Sign out</Button>
      </PageHeader>

      <Card className="p-4">
        <p className="font-semibold">{me.name}</p>
        <p className="text-sm text-muted">{me.email}{me.is_admin && " · admin"}</p>
      </Card>

      <Card className="p-4">
        <h2 className="mb-3 font-semibold">Appearance</h2>
        <div className="inline-flex rounded-xl bg-surface-2 p-1" role="radiogroup" aria-label="Theme">
          {(["dark", "light", "system"] as const).map((t) => (
            <button
              key={t}
              role="radio"
              aria-checked={theme === t}
              onClick={() => { setTheme(t); applyTheme(t); }}
              className={cx("min-h-10 rounded-lg px-4 text-sm capitalize", theme === t ? "bg-surface text-text shadow" : "text-muted")}
            >
              {t}
            </button>
          ))}
        </div>
      </Card>

      {me.has_password && <ChangePassword />}
      {me.is_admin && <TwoFactor />}
      {isAdmin && (
        <Card className="p-4">
          <h2 className="mb-1 font-semibold">Recipe history</h2>
          <p className="mb-3 text-sm text-muted">See old versions, bring back deleted recipes, or undo one person's changes.</p>
          <Link to="/history" className="text-sm text-accent underline">Open recipe history</Link>
        </Card>
      )}
      {isAdmin && <Transfer />}
      {isAdmin && <Review />}
      {isAdmin && <People />}
      <p className="text-center text-xs text-muted">
        <Link to="/privacy" className="underline">Privacy and rules</Link>
      </p>
    </div>
  );
}

function Review() {
  const queue = useModerationQueue(true);
  const waiting = queue.data ? queue.data.recipes.length + queue.data.ingredients.length : 0;
  return (
    <Card className="p-4">
      <h2 className="mb-1 font-semibold">Review</h2>
      <p className="mb-3 text-sm text-muted">Hidden and reported recipes, and ingredient names people have added.</p>
      <Link to="/moderation" className="text-sm text-accent underline">
        Open review{waiting > 0 && ` (${waiting} waiting)`}
      </Link>
    </Card>
  );
}

function ChangePassword() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [done, setDone] = useState(false);
  const change = useMutation({
    mutationFn: () => post("/auth/password", { current_password: current, new_password: next }),
    onSuccess: () => { setCurrent(""); setNext(""); setDone(true); },
  });

  return (
    <Card className="p-4">
      <h2 className="mb-3 font-semibold">Change password</h2>
      <form className="grid gap-3 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); setDone(false); change.mutate(); }}>
        <Field label="Current password">
          <Input type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} required />
        </Field>
        <Field label="New password" hint="At least 12 characters.">
          <Input type="password" autoComplete="new-password" minLength={12} value={next} onChange={(e) => setNext(e.target.value)} required />
        </Field>
        <div className="sm:col-span-2">
          <ErrorNote error={change.error} />
          {done && <p className="text-sm text-ok">Password changed.</p>}
          <Button type="submit" className="mt-2" disabled={change.isPending}>Change password</Button>
        </div>
      </form>
    </Card>
  );
}

function People() {
  const me = useMe();
  const qc = useQueryClient();
  const users = useQuery({ queryKey: ["users"], queryFn: () => get<User[]>("/users") });
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [isAdmin, setIsAdmin] = useState(false);

  const run = useMutation({
    mutationFn: (fn: () => Promise<unknown>) => fn(),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["users"] }),
  });

  function add(e: FormEvent) {
    e.preventDefault();
    run.mutate(() =>
      post("/users", { name, email, password, is_admin: isAdmin }).then(() => {
        setName(""); setEmail(""); setPassword(""); setIsAdmin(false);
      }),
    );
  }

  function rename(u: User) {
    const name = prompt(`Name shown for ${u.email}:`, u.name)?.trim();
    if (name) run.mutate(() => patch(`/users/${u.id}`, { name }));
  }

  function resetPassword(u: User) {
    const pw = prompt(`New password for ${u.name} (at least 12 characters):`);
    if (pw) run.mutate(() => patch(`/users/${u.id}`, { password: pw }));
  }

  return (
    <Card className="p-4">
      <h2 className="mb-1 font-semibold">People</h2>
      <p className="mb-3 text-sm text-muted">Everyone can add recipes and change their own. Turn off uploads to stop someone adding pictures and files. Banning signs them out and hides their recipes.</p>
      <ErrorNote error={run.error} />
      <ul className="mb-4 divide-y divide-border">
        {users.data?.map((u) => (
          <li key={u.id} className="flex flex-wrap items-center gap-2 py-2">
            <span className="min-w-0 flex-1">
              <span className="font-medium">{u.name}</span>
              <span className="block text-xs text-muted">
                {u.email}{u.google && " · Google"}{!u.is_active && " · banned"}{u.two_factor_enabled && " · two-factor on"}
                {u.name_flagged && <span className="text-warn"> · check this name</span>}
              </span>
            </span>
            <Toggle
              checked={u.is_admin}
              onChange={(v) => u.id !== me.id && run.mutate(() => patch(`/users/${u.id}`, { is_admin: v }))}
              label="Admin"
            />
            <Toggle
              checked={u.can_upload}
              onChange={(v) => run.mutate(() => patch(`/users/${u.id}`, { can_upload: v }))}
              label="Uploads"
            />
            <Button variant="ghost" onClick={() => rename(u)}>Rename</Button>
            <Button variant="ghost" onClick={() => resetPassword(u)}>{u.has_password ? "Reset password" : "Set password"}</Button>
            {u.two_factor_enabled && u.id !== me.id && (
              <Button variant="ghost" onClick={() => confirm(`Reset two-factor codes for ${u.name}?`)
                && run.mutate(() => patch(`/users/${u.id}`, { reset_two_factor: true }))}>
                Reset codes
              </Button>
            )}
            {u.id !== me.id && (
              <Button variant="ghost" onClick={() => (!u.is_active || confirm(`Ban ${u.name}? Their recipes will be hidden.`))
                && run.mutate(() => patch(`/users/${u.id}`, { is_active: !u.is_active }))}>
                {u.is_active ? "Ban" : "Unban"}
              </Button>
            )}
            {u.id !== me.id && !u.is_active && (
              <Button variant="ghost" onClick={() => confirm(`Delete every recipe by ${u.name}? You can restore them from history.`)
                && run.mutate(() => post(`/admin/moderation/users/${u.id}/delete-recipes`))}>
                Delete their recipes
              </Button>
            )}
            {u.id !== me.id && u.is_active && !u.google && (
              <IconButton icon="trash" label={`Remove ${u.name}`}
                onClick={() => confirm(`Remove ${u.name}? Their recipes stay.`) && run.mutate(() => del(`/users/${u.id}`))} />
            )}
          </li>
        ))}
      </ul>
      <form onSubmit={add} className="grid gap-3 rounded-xl bg-surface-2/50 p-3 sm:grid-cols-3">
        <Field label="Name"><Input value={name} onChange={(e) => setName(e.target.value)} required /></Field>
        <Field label="Email">
          <Input type="text" inputMode="email" autoCapitalize="none" value={email} onChange={(e) => setEmail(e.target.value)} required />
        </Field>
        <Field label="Password">
          <Input type="password" autoComplete="new-password" minLength={12} value={password} onChange={(e) => setPassword(e.target.value)} required />
        </Field>
        <div className="flex flex-wrap items-center justify-between gap-2 sm:col-span-3">
          <Toggle checked={isAdmin} onChange={setIsAdmin} label="Admin" />
          <Button type="submit" variant="primary" icon="plus" disabled={run.isPending}>Add person</Button>
        </div>
      </form>
    </Card>
  );
}

function TwoFactor() {
  const me = useMe();
  const qc = useQueryClient();
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const start = useMutation({
    mutationFn: () => post<{ secret: string; uri: string; qr: string }>("/auth/2fa/start", { password }),
    onSuccess: () => setPassword(""),
  });
  const confirmCode = useMutation({
    mutationFn: () => post("/auth/2fa/confirm", { code }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["auth"] }),
  });

  return (
    <Card className="p-4">
      <h2 className="mb-1 font-semibold">Two-factor codes</h2>
      {me.two_factor_enabled ? (
        <p className="text-sm text-muted">On. Signing in asks for a code from your authenticator app.</p>
      ) : (
        <>
          <p className={cx("mb-3 text-sm", me.needs_two_factor ? "text-warn" : "text-muted")}>
            {me.needs_two_factor
              ? "Set these up to use your admin features."
              : "Ask for a code from an authenticator app when you sign in."}
          </p>
          {!start.data ? (
            <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); start.mutate(); }}>
              <Field label="Your password">
                <Input type="password" autoComplete="current-password" required value={password}
                  onChange={(e) => setPassword(e.target.value)} />
              </Field>
              <Button type="submit" disabled={start.isPending}>Set up</Button>
            </form>
          ) : (
            <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); confirmCode.mutate(); }}>
              <p className="text-sm text-muted">
                Scan this with your authenticator app, or <a href={start.data.uri} className="text-accent underline">open it on this phone</a>.
              </p>
              <img src={start.data.qr} alt="QR code for your authenticator app" className="rounded-lg" />
              <p className="text-xs break-all text-muted">Or type in this key: {start.data.secret}</p>
              <Field label="6-digit code from the app">
                <Input inputMode="numeric" autoComplete="one-time-code" required maxLength={12} value={code}
                  onChange={(e) => setCode(e.target.value)} />
              </Field>
              <Button type="submit" variant="primary" disabled={confirmCode.isPending}>Turn on</Button>
            </form>
          )}
          <ErrorNote error={start.error ?? confirmCode.error} />
        </>
      )}
    </Card>
  );
}
