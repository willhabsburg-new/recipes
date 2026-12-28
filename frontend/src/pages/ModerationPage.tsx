import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, Navigate } from "react-router-dom";

import { del, post } from "../api/client";
import { useIsAdmin, useModerationQueue } from "../api/hooks";
import { Button, Card, ErrorNote, Loading, PageHeader } from "../components/ui";

export function ModerationPage() {
  const isAdmin = useIsAdmin();
  const qc = useQueryClient();
  const queue = useModerationQueue(isAdmin);
  const run = useMutation({
    mutationFn: (fn: () => Promise<unknown>) => fn(),
    onSuccess: () => qc.invalidateQueries(),
  });

  if (!isAdmin) return <Navigate to="/settings" replace />;
  if (queue.isPending) return <Loading />;
  if (queue.error) return <ErrorNote error={queue.error} />;
  const { recipes, ingredients, comments } = queue.data;

  return (
    <div className="space-y-5">
      <PageHeader title="Review" />
      <ErrorNote error={run.error} />

      <Card className="p-4">
        <h2 className="mb-1 font-semibold">Hidden and reported recipes</h2>
        {recipes.length === 0 && <p className="text-sm text-muted">Nothing waiting.</p>}
        <ul className="divide-y divide-border">
          {recipes.map((r) => (
            <li key={r.id} className="space-y-2 py-3">
              <p>
                <Link to={`/recipes/${r.id}`} className="font-medium text-accent underline">{r.title}</Link>
                <span className="text-sm text-muted"> by {r.author ?? "nobody"}{r.hidden && " · hidden"}</span>
              </p>
              {r.hidden_reason && <p className="text-sm text-warn">{r.hidden_reason}</p>}
              {r.reports.map((report) => (
                <p key={report.by + report.at} className="text-sm text-muted">
                  Reported by {report.by}{report.reason && `: ${report.reason}`}
                </p>
              ))}
              <div className="flex flex-wrap gap-2">
                <Button icon="check" onClick={() => run.mutate(() => post(`/admin/moderation/recipes/${r.id}/approve`))}>
                  Approve
                </Button>
                {!r.hidden && (
                  <Button onClick={() => run.mutate(() => post(`/admin/moderation/recipes/${r.id}/hide`))}>Hide</Button>
                )}
                <Button variant="danger" icon="trash"
                  onClick={() => confirm(`Delete “${r.title}”?`) && run.mutate(() => del(`/recipes/${r.id}`))}>
                  Delete
                </Button>
              </div>
            </li>
          ))}
        </ul>
      </Card>

      <Card className="p-4">
        <h2 className="mb-1 font-semibold">Hidden and reported comments</h2>
        {comments.length === 0 && <p className="text-sm text-muted">Nothing waiting.</p>}
        <ul className="divide-y divide-border">
          {comments.map((c) => (
            <li key={c.id} className="space-y-2 py-3">
              <p className="text-sm text-muted">
                {c.by} on{" "}
                <Link to={`/recipes/${c.recipe_id}`} className="text-accent underline">{c.recipe_title}</Link>
              </p>
              <p className="break-words whitespace-pre-wrap">{c.body}</p>
              {c.hidden_reason && <p className="text-sm text-warn">{c.hidden_reason}</p>}
              {c.reported_by.length > 0 && <p className="text-sm text-muted">Reported by {c.reported_by.join(", ")}</p>}
              <div className="flex flex-wrap gap-2">
                <Button icon="check" onClick={() => run.mutate(() => post(`/admin/moderation/comments/${c.id}/approve`))}>
                  Approve
                </Button>
                <Button variant="danger" icon="trash"
                  onClick={() => confirm("Delete this comment?") && run.mutate(() => del(`/comments/${c.id}`))}>
                  Delete
                </Button>
              </div>
            </li>
          ))}
        </ul>
      </Card>

      <Card className="p-4">
        <h2 className="mb-1 font-semibold">New ingredient names</h2>
        <p className="mb-2 text-sm text-muted">
          Added by other people. To remove or fix one, use the <Link to="/ingredients" className="text-accent underline">Ingredients</Link> page.
        </p>
        {ingredients.length === 0 && <p className="text-sm text-muted">Nothing new.</p>}
        <ul className="divide-y divide-border">
          {ingredients.map((i) => (
            <li key={i.id} className="flex items-center gap-3 py-2">
              <span className="min-w-0 flex-1">
                {i.name} <span className="text-sm text-muted">added by {i.added_by ?? "a removed user"}</span>
              </span>
              <Button variant="ghost" onClick={() => run.mutate(() => post(`/admin/moderation/ingredients/${i.id}/ok`))}>
                Looks fine
              </Button>
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
