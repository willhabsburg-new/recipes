import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";

import { get, post } from "../api/client";
import { useIsAdmin } from "../api/hooks";
import type { HistoryRecipe, RollbackItem, User, Version, VersionSummary } from "../api/types";
import { Button, Card, cx, Empty, ErrorNote, Field, Input, Loading, PageHeader, Select } from "../components/ui";
import { formatQuantity, formatUnit } from "../lib/quantity";

const when = (iso: string) => new Date(iso).toLocaleString();

const ACTIONS: Record<string, string> = {
  create: "Created", edit: "Edited", delete: "Deleted", photo: "Photo changed", restore: "Restored",
  merge: "Ingredients merged", import: "Imported",
};

/** Admin only: every recipe, deleted ones included, and undoing one person's changes. */
export function HistoryPage() {
  const isAdmin = useIsAdmin();
  const recipes = useQuery({ queryKey: ["history"], queryFn: () => get<HistoryRecipe[]>("/admin/history"), enabled: isAdmin });

  if (!isAdmin) return <ErrorNote error="Admins only." />;
  return (
    <div className="space-y-5">
      <PageHeader title="Recipe history" />
      <Rollback />
      {recipes.isPending ? (
        <Loading />
      ) : recipes.error ? (
        <ErrorNote error={recipes.error} />
      ) : recipes.data.length === 0 ? (
        <Empty icon="book" title="No recipes yet" />
      ) : (
        <ul className="divide-y divide-border rounded-2xl border border-border bg-surface">
          {recipes.data.map((r) => (
            <li key={r.id}>
              <Link to={`/history/${r.id}`} className="flex flex-wrap items-center gap-x-3 px-4 py-3 hover:bg-surface-2">
                <span className="min-w-0 flex-1">
                  <span className="font-medium">{r.title}</span>
                  {r.deleted && <span className="ml-2 rounded bg-danger/15 px-1.5 text-xs text-danger">deleted</span>}
                  <span className="block text-xs text-muted">
                    {r.owner ?? "No owner"} · changed by {r.last_changed_by}, {when(r.last_changed_at)}
                  </span>
                </span>
                <span className="text-xs text-muted">{r.versions} version{r.versions === 1 ? "" : "s"}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Rollback() {
  const qc = useQueryClient();
  const users = useQuery({ queryKey: ["users"], queryFn: () => get<User[]>("/users") });
  const [userId, setUserId] = useState("");
  const [since, setSince] = useState("");
  const body = () => ({ user_id: Number(userId), since: new Date(since).toISOString() });
  const preview = useMutation({ mutationFn: () => post<RollbackItem[]>("/admin/rollback", body()) });
  const apply = useMutation({
    mutationFn: () => post<RollbackItem[]>("/admin/rollback", { ...body(), dry_run: false }),
    onSuccess: () => {
      preview.reset();
      qc.invalidateQueries();
    },
  });
  const changed = () => { preview.reset(); apply.reset(); };

  return (
    <Card className="p-4">
      <h2 className="mb-1 font-semibold">Undo one person's changes</h2>
      <p className="mb-3 text-sm text-muted">
        For a misused account: disable it in Settings first, then put back every recipe it changed.
      </p>
      <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); apply.reset(); preview.mutate(); }}>
        <Field label="Person">
          <Select value={userId} required onChange={(e) => { setUserId(e.target.value); changed(); }}>
            <option value="">Choose…</option>
            {users.data?.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
          </Select>
        </Field>
        <Field label="Changes since">
          <Input type="datetime-local" required value={since} onChange={(e) => { setSince(e.target.value); changed(); }} />
        </Field>
        <Button type="submit" disabled={preview.isPending}>Preview</Button>
      </form>
      <ErrorNote error={preview.error ?? apply.error} />
      {preview.data && (preview.data.length === 0 ? (
        <p className="mt-3 text-sm text-muted">Nothing to undo.</p>
      ) : (
        <div className="mt-3 space-y-2">
          <ul className="space-y-1 text-sm">
            {preview.data.map((p) => (
              <li key={p.recipe_id}>
                <Link to={`/history/${p.recipe_id}`} className="underline">{p.title}</Link>:{" "}
                {p.action === "delete" ? "delete (they added it)" : `back to version ${p.to_version}`}
                {p.also_undoes.length > 0 && (
                  <span className="text-warn"> · also undoes later changes by {p.also_undoes.join(", ")}</span>
                )}
              </li>
            ))}
          </ul>
          <Button variant="danger" disabled={apply.isPending} onClick={() => apply.mutate()}>
            Undo these changes
          </Button>
        </div>
      ))}
      {apply.data && <p className="mt-3 text-sm text-ok">Undone: {apply.data.length} recipe(s).</p>}
    </Card>
  );
}

export function RecipeHistoryPage() {
  const { id } = useParams();
  const isAdmin = useIsAdmin();
  const [open, setOpen] = useState<number | null>(null);
  const versions = useQuery({
    queryKey: ["history", id],
    queryFn: () => get<VersionSummary[]>(`/admin/recipes/${id}/versions`),
    enabled: isAdmin,
  });

  if (!isAdmin) return <ErrorNote error="Admins only." />;
  if (versions.isPending) return <Loading />;
  if (versions.error) return <ErrorNote error={versions.error} />;
  const latest = versions.data[0];

  return (
    <div>
      <PageHeader title={`History: ${latest.title}`}>
        <Link to="/history" className="text-sm text-accent underline">All recipes</Link>
      </PageHeader>
      <ul className="space-y-3">
        {versions.data.map((v) => (
          <li key={v.number}>
            <Card className="p-4">
              <button type="button" className="w-full text-left" aria-expanded={open === v.number}
                onClick={() => setOpen(open === v.number ? null : v.number)}>
                <span className="font-medium">
                  {v.number}. {ACTIONS[v.action] ?? v.action}
                  {v === latest && <span className="ml-2 rounded bg-surface-2 px-1.5 text-xs text-muted">current</span>}
                </span>
                <span className="block text-xs text-muted">{v.actor_name}, {when(v.at)}</span>
                {v.changed.length > 0 && <span className="block text-xs text-muted">Changed: {v.changed.join(", ")}</span>}
              </button>
              {open === v.number && <VersionDetail recipeId={id!} number={v.number} current={v === latest} />}
            </Card>
          </li>
        ))}
      </ul>
    </div>
  );
}

function VersionDetail({ recipeId, number, current }: { recipeId: string; number: number; current: boolean }) {
  const qc = useQueryClient();
  const base = `/admin/recipes/${recipeId}/versions/${number}`;
  const version = useQuery({ queryKey: ["history", recipeId, number], queryFn: () => get<Version>(base) });
  const restore = useMutation({
    mutationFn: () => post(`${base}/restore`),
    onSuccess: () => qc.invalidateQueries(),
  });

  if (version.isPending) return <Loading />;
  if (version.error) return <ErrorNote error={version.error} />;
  const v = version.data;
  const facts = [
    v.servings && `${v.servings} servings`, v.prep_minutes && `prep ${v.prep_minutes} min`,
    v.cook_minutes && `cook ${v.cook_minutes} min`, v.tags.join(", "), v.source_url,
  ].filter(Boolean);

  return (
    <div className="mt-3 space-y-3 border-t border-border pt-3 text-sm">
      {v.deleted && <p className="text-danger">The recipe was deleted at this point.</p>}
      {v.photo_url && <img src={v.photo_url} alt="" className="max-h-48 rounded-xl" />}
      <h3 className="text-lg font-semibold">{v.title}</h3>
      {v.description && <p className="text-muted">{v.description}</p>}
      {facts.length > 0 && <p className="break-all text-muted">{facts.join(" · ")}</p>}
      <ul className="list-disc pl-5">
        {v.lines.map((ln, i) => (
          <li key={i}>
            {[formatQuantity(ln.quantity), ln.unit && formatUnit(ln.unit, ln.quantity), ln.name].filter(Boolean).join(" ")}
            {ln.note && `, ${ln.note}`}{ln.optional && " (optional)"}
          </li>
        ))}
      </ul>
      {/* as plain text: a vandalised version shouldn't get to render links or pictures */}
      <p className="whitespace-pre-wrap">{v.instructions}</p>
      <ErrorNote error={restore.error} />
      <Button variant="primary" className={cx(current && !v.deleted && "hidden")} disabled={restore.isPending}
        onClick={() => confirm(`Restore version ${v.number}? The current one stays in the history.`) && restore.mutate()}>
        Restore this version
      </Button>
    </div>
  );
}
