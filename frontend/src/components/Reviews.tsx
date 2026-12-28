import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { del, get, post, put } from "../api/client";
import type { Comment, Reviews as ReviewData } from "../api/types";
import { nameList } from "../lib/names";
import { Icon } from "./Icon";
import { Button, cx, ErrorNote, Loading, Textarea } from "./ui";

/** Thumbs and comments under a recipe. */
export function Reviews({ recipeId }: { recipeId: number }) {
  const qc = useQueryClient();
  const key = ["reviews", recipeId];
  const reviews = useQuery({ queryKey: key, queryFn: () => get<ReviewData>(`/recipes/${recipeId}/reviews`) });
  const [draft, setDraft] = useState("");
  const [everyone, setEveryone] = useState(false);

  // the counts on the recipe and in the lists are out of date after any change here
  function changed(data?: ReviewData) {
    if (data) qc.setQueryData(key, data);
    else qc.invalidateQueries({ queryKey: key });
    qc.invalidateQueries({ queryKey: ["recipe", String(recipeId)] });
    qc.invalidateQueries({ queryKey: ["recipes"] });
    qc.invalidateQueries({ queryKey: ["search"] });
  }

  const rate = useMutation({
    mutationFn: (value: number) => put<ReviewData>(`/recipes/${recipeId}/rating`, { value }),
    onSuccess: changed,
  });
  const add = useMutation({
    mutationFn: (body: string) => post<ReviewData>(`/recipes/${recipeId}/comments`, { body }),
    onSuccess: (data) => {
      setDraft("");
      changed(data);
    },
  });
  const remove = useMutation({ mutationFn: (id: number) => del(`/comments/${id}`), onSuccess: () => changed() });

  if (reviews.isPending) return <Loading />;
  if (reviews.error) return <ErrorNote error={reviews.error} />;
  const { my_rating, liked_by, disliked_by, comments } = reviews.data;
  const likers = my_rating === 1 ? ["You", ...liked_by] : liked_by;
  const dislikers = my_rating === -1 ? ["You", ...disliked_by] : disliked_by;

  function submit(e: FormEvent) {
    e.preventDefault();
    if (draft.trim()) add.mutate(draft);
  }

  return (
    <section className="mt-10 border-t border-border pt-6">
      <h2 className="mb-3 text-lg font-semibold">Reviews</h2>
      <div className="flex gap-2">
        {([[1, "thumbUp", "Thumbs up", likers.length], [-1, "thumbDown", "Thumbs down", dislikers.length]] as const).map(
          ([value, icon, label, count]) => (
            <button
              key={value}
              type="button"
              aria-label={label}
              aria-pressed={my_rating === value}
              disabled={rate.isPending}
              onClick={() => rate.mutate(my_rating === value ? 0 : value)}
              className={cx(
                "inline-flex min-h-11 items-center gap-2 rounded-xl border px-4 text-sm disabled:opacity-60",
                my_rating === value ? "border-accent bg-accent/15 text-accent" : "border-border text-muted hover:text-text",
              )}
            >
              <Icon name={icon} className="size-5" filled={my_rating === value} />
              {count}
            </button>
          ),
        )}
      </div>
      <ErrorNote error={rate.error} />

      {(likers.length > 0 || dislikers.length > 0) && (
        <button type="button" onClick={() => setEveryone(!everyone)} aria-expanded={everyone}
          className="mt-2 block min-h-9 text-left text-sm text-muted hover:text-text">
          {likers.length > 0 && <span className="block">Liked by {everyone ? likers.join(", ") : nameList(likers)}</span>}
          {dislikers.length > 0 && (
            <span className="block">Thumbs down from {everyone ? dislikers.join(", ") : nameList(dislikers)}</span>
          )}
        </button>
      )}

      <ul className="mt-4 divide-y divide-border">
        {comments.map((c) => (
          <CommentRow key={c.id} comment={c} onDelete={() => remove.mutate(c.id)} />
        ))}
      </ul>
      <ErrorNote error={remove.error} />

      <form onSubmit={submit} className="mt-3 space-y-2">
        <Textarea value={draft} onChange={(e) => setDraft(e.target.value)} rows={3} maxLength={1000}
          aria-label="Your comment" placeholder="How did it turn out? Did you change anything?" />
        <ErrorNote error={add.error} />
        <Button type="submit" variant="primary" disabled={!draft.trim() || add.isPending}>Post comment</Button>
      </form>
    </section>
  );
}

function CommentRow({ comment: c, onDelete }: { comment: Comment; onDelete: () => void }) {
  const report = useMutation({ mutationFn: () => post(`/comments/${c.id}/report`) });
  const link = "min-h-9 px-1 text-xs text-muted underline hover:text-text disabled:no-underline";
  return (
    <li className="py-3">
      <div className="flex flex-wrap items-center gap-x-2">
        <span className="text-sm font-medium">{c.by}</span>
        <span className="text-xs text-muted">{new Date(c.at).toLocaleDateString()}</span>
        <span className="ml-auto flex gap-2">
          {!c.mine && (
            <button type="button" className={link} disabled={report.isPending || report.isSuccess}
              onClick={() => confirm("Ask an admin to look at this comment?") && report.mutate()}>
              {report.isSuccess ? "Reported" : "Report"}
            </button>
          )}
          {c.can_delete && (
            <button type="button" className={link} onClick={() => confirm("Delete this comment?") && onDelete()}>
              Delete
            </button>
          )}
        </span>
      </div>
      <p className="text-sm break-words whitespace-pre-wrap">{c.body}</p>
      {c.hidden && (
        <p className="mt-1 text-xs text-warn">
          Hidden from others until an admin has looked at it.{c.hidden_reason && ` ${c.hidden_reason}.`}
        </p>
      )}
      <ErrorNote error={report.error} />
    </li>
  );
}
