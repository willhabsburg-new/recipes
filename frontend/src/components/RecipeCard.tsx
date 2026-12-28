import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import type { RecipeSummary } from "../api/types";
import { nameList } from "../lib/names";
import { formatMinutes } from "../lib/quantity";
import { Icon } from "./Icon";

function Reactions({ recipe }: { recipe: RecipeSummary }) {
  const names = recipe.my_rating === 1 ? ["you", ...recipe.liked_by] : recipe.liked_by;
  return (
    <div className="mt-2 flex items-center gap-x-3 text-xs text-muted">
      {recipe.likes > 0 && (
        <span className="flex min-w-0 items-center gap-1">
          <Icon name="thumbUp" className="size-3.5 shrink-0" filled={recipe.my_rating === 1} />
          <span className="truncate">Liked by {nameList(names, recipe.likes)}</span>
        </span>
      )}
      {recipe.dislikes > 0 && (
        <span className="flex items-center gap-1">
          <Icon name="thumbDown" className="size-3.5" filled={recipe.my_rating === -1} />
          {recipe.dislikes}
          <span className="sr-only">thumbs-down</span>
        </span>
      )}
      {recipe.comments > 0 && (
        <span className="flex items-center gap-1">
          <Icon name="comment" className="size-3.5" />
          {recipe.comments}
          <span className="sr-only">comments</span>
        </span>
      )}
    </div>
  );
}

export function RecipeCard({ recipe, children }: { recipe: RecipeSummary; children?: ReactNode }) {
  return (
    <Link
      to={`/recipes/${recipe.id}`}
      className="group flex overflow-hidden rounded-2xl border border-border bg-surface transition-colors hover:border-accent/50 focus-visible:outline-2 focus-visible:outline-accent"
    >
      <div className="relative w-24 shrink-0 bg-surface-2 sm:w-32">
        {recipe.photo_url ? (
          <img src={recipe.photo_url} alt="" loading="lazy" className="absolute inset-0 size-full object-cover" />
        ) : (
          <div className="absolute inset-0 flex items-center justify-center text-muted/40">
            <Icon name="book" className="size-8" />
          </div>
        )}
      </div>
      <div className="min-w-0 flex-1 p-3.5">
        <div className="flex items-center gap-2">
          <h3 className="min-w-0 flex-1 truncate font-semibold group-hover:text-accent">{recipe.title}</h3>
          {recipe.favorite && (
            <>
              <Icon name="star" filled className="size-4 shrink-0 text-accent" />
              <span className="sr-only">Favorite</span>
            </>
          )}
        </div>
        {recipe.description && <p className="mt-0.5 line-clamp-2 text-sm text-muted">{recipe.description}</p>}
        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted">
          {recipe.total_minutes ? (
            <span className="flex items-center gap-1">
              <Icon name="clock" className="size-3.5" />
              {formatMinutes(recipe.total_minutes)}
            </span>
          ) : null}
          <span>{recipe.ingredient_count} ingredients</span>
          {recipe.created_by && <span>by {recipe.created_by}</span>}
          {recipe.hidden && <span className="text-warn">Hidden</span>}
          {recipe.tags.slice(0, 3).map((t) => (
            <span key={t} className="rounded-md bg-surface-2 px-1.5 py-0.5">
              {t}
            </span>
          ))}
        </div>
        {(recipe.likes > 0 || recipe.dislikes > 0 || recipe.comments > 0) && <Reactions recipe={recipe} />}
        {children}
      </div>
    </Link>
  );
}
