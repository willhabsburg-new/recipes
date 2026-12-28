export interface User {
  id: number;
  name: string;
  email: string;
  is_admin: boolean;
  is_active: boolean;
  two_factor_enabled: boolean;
  /** An admin who has no admin powers until they set up two-factor codes. */
  needs_two_factor: boolean;
  /** Approved to upload pictures and files. */
  can_upload: boolean;
  has_password: boolean;
  /** Signs in with Google. */
  google: boolean;
  name_flagged: boolean;
}

export interface AuthStatus {
  needs_setup: boolean;
  user: User | null;
  google: boolean;
  contact: string;
}

export interface Ingredient {
  id: number;
  name: string;
  canonical_name: string;
  category: string | null;
  is_staple: boolean;
}

export interface IngredientDetail extends Ingredient {
  aliases: { id: number; alias: string }[];
  recipe_count: number;
}

export interface Suggestion {
  ingredient: Ingredient;
  matched: string;
  kind: "exact" | "prefix" | "fuzzy" | "partial";
  score: number;
}

export interface CheckResult {
  normalized: string;
  exact: Ingredient | null;
  suggestions: Suggestion[];
}

export interface ParsedLine {
  raw: string;
  quantity: number | null;
  unit: string | null;
  name: string;
  note: string;
  optional: boolean;
  ingredient: Ingredient | null;
  suggestions: Suggestion[];
}

export interface DuplicatePair {
  a: Ingredient;
  b: Ingredient;
  score: number;
}

export interface RecipeLine {
  id: number;
  ingredient: Ingredient;
  quantity: number | null;
  unit: string | null;
  note: string;
  optional: boolean;
}

export interface RecipeSummary {
  id: number;
  title: string;
  description: string;
  servings: number | null;
  total_minutes: number | null;
  photo_url: string | null;
  tags: string[];
  ingredient_count: number;
  updated_at: string;
  created_by: string | null;
  hidden: boolean;
}

export interface Recipe extends RecipeSummary {
  instructions: string;
  prep_minutes: number | null;
  cook_minutes: number | null;
  source_url: string | null;
  lines: RecipeLine[];
  can_edit: boolean;
  hidden_reason: string | null;
}

export interface RecipeInput {
  title: string;
  description: string;
  instructions: string;
  servings: number | null;
  prep_minutes: number | null;
  cook_minutes: number | null;
  source_url: string | null;
  tags: string[];
  lines: {
    ingredient_id: number;
    quantity: number | null;
    unit: string | null;
    note: string;
    optional: boolean;
  }[];
}

export interface Tag {
  id: number;
  name: string;
  count: number;
}

export interface SearchResult {
  recipe: RecipeSummary;
  required: number;
  matched: number;
  missing: Ingredient[];
}

export interface Units {
  units: string[];
  categories: string[];
}

export interface ImportDraft {
  title: string;
  description: string;
  servings: number | null;
  prep_minutes: number | null;
  cook_minutes: number | null;
  instructions: string;
  tags: string[];
  source_url: string | null;
  image_url: string | null;
  lines: ParsedLine[];
  method: "structured" | "headings" | "ai";
  /** Which AI engine read it, e.g. "llama.cpp on WillPC". */
  engine: string | null;
  warnings: string[];
}

export interface ImportStatus {
  ai_available: boolean;
  ocr_available: boolean;
  /** The engine that would be used right now. */
  ai_model: string | null;
  /** Every configured engine, in the order they're tried. */
  engines: { name: string; available: boolean }[];
}

export interface HistoryRecipe {
  id: number;
  title: string;
  owner: string | null;
  deleted: boolean;
  versions: number;
  last_changed_by: string;
  last_changed_at: string;
}

export interface VersionSummary {
  number: number;
  action: string;
  actor_id: number | null;
  actor_name: string;
  at: string;
  title: string;
  changed: string[];
}

export interface Version extends VersionSummary {
  description: string;
  instructions: string;
  servings: number | null;
  prep_minutes: number | null;
  cook_minutes: number | null;
  source_url: string | null;
  tags: string[];
  lines: { name: string; quantity: number | null; unit: string | null; note: string; optional: boolean }[];
  photo_url: string | null;
  deleted: boolean;
}

export interface RollbackItem {
  recipe_id: number;
  title: string;
  action: "restore" | "delete";
  to_version: number | null;
  also_undoes: string[];
}

export interface ModerationQueue {
  recipes: {
    id: number;
    title: string;
    author: string | null;
    hidden: boolean;
    hidden_reason: string | null;
    reports: { by: string; reason: string; at: string }[];
  }[];
  ingredients: { id: number; name: string; added_by: string | null }[];
}

export interface ImportReport {
  added: string[];
  skipped: string[];
  new_ingredients: string[];
  warnings: string[];
  dry_run: boolean;
}
