import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";

import { api, get, post } from "../api/client";
import { useCanUpload } from "../api/hooks";
import type { ImportDraft, ImportStatus } from "../api/types";
import { Icon } from "../components/Icon";
import { Button, Card, cx, ErrorNote, Input, PageHeader, Spinner, Textarea } from "../components/ui";

type Source = "link" | "file" | "text";

const TABS: { id: Source; label: string }[] = [
  { id: "link", label: "Web link" },
  { id: "file", label: "File or photo" },
  { id: "text", label: "Paste text" },
];

export function ImportPage() {
  const navigate = useNavigate();
  const canUpload = useCanUpload();
  // links and files are for approved people; anyone can paste text
  const tabs = canUpload ? TABS : TABS.filter((t) => t.id === "text");
  const [source, setSource] = useState<Source>(canUpload ? "link" : "text");
  const [url, setUrl] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [text, setText] = useState("");
  const status = useQuery({ queryKey: ["import-status"], queryFn: () => get<ImportStatus>("/import/status") });

  const run = useMutation({
    mutationFn: (): Promise<ImportDraft> => {
      if (source === "link") return post("/import/url", { url });
      if (source === "text") return post("/import/text", { text });
      const form = new FormData();
      form.append("file", file!);
      return api("/import/file", { method: "POST", body: form });
    },
    onSuccess: (draft) => navigate("/recipes/new", { state: { draft } }),
  });

  const ready = source === "link" ? url.trim().length > 3 : source === "file" ? Boolean(file) : text.trim().length > 20;

  function submit(e: FormEvent) {
    e.preventDefault();
    if (ready && !run.isPending) run.mutate();
  }

  return (
    <div className="mx-auto max-w-2xl">
      <PageHeader title="Import a recipe">
        <Link to="/recipes/new">
          <Button variant="ghost">Type it in instead</Button>
        </Link>
      </PageHeader>

      <div className="mb-4 inline-flex rounded-xl bg-surface-2 p-1" role="tablist">
        {tabs.map((t) => (
          <button
            key={t.id}
            role="tab"
            aria-selected={source === t.id}
            onClick={() => { setSource(t.id); run.reset(); }}
            className={cx("min-h-10 rounded-lg px-4 text-sm", source === t.id ? "bg-surface text-text shadow" : "text-muted")}
          >
            {t.label}
          </button>
        ))}
      </div>

      <form onSubmit={submit}>
        <Card className="space-y-4 p-4">
          {source === "link" && (
            <>
              <Input
                type="url"
                inputMode="url"
                autoCapitalize="none"
                autoFocus
                placeholder="https://www.example.com/recipes/lemon-bars"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                aria-label="Recipe web address"
              />
              <p className="text-sm text-muted">
                Most recipe sites include their recipe in a form that imports instantly and exactly, photo included.
              </p>
            </>
          )}

          {source === "file" && (
            <>
              <label
                className={cx(
                  "flex min-h-32 cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed p-6 text-center",
                  file ? "border-accent/60 bg-accent/5" : "border-border hover:border-accent/40",
                )}
              >
                <Icon name="clipboard" className="size-7 text-muted" />
                {file ? (
                  <span className="font-medium break-all">{file.name}</span>
                ) : (
                  <span>Choose a PDF, Word (.docx) file or photo</span>
                )}
                <span className="text-xs text-muted">Saved web pages (Print → Save as PDF) work well</span>
                <input
                  type="file"
                  accept=".pdf,.docx,.txt,.html,.htm,image/*,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                  className="sr-only"
                  onChange={(e) => { setFile(e.target.files?.[0] ?? null); run.reset(); }}
                />
              </label>
              <p className="text-sm text-muted">
                Photos and scans need printed text, not handwriting. Old .doc files need saving as .docx first.
              </p>
            </>
          )}

          {source === "text" && (
            <>
              <Textarea
                rows={12}
                autoFocus
                placeholder={"Grandma's Lemon Bars\nServes 16\n\nIngredients\n1 cup butter\n…\n\nInstructions\nPreheat the oven…"}
                value={text}
                onChange={(e) => setText(e.target.value)}
                aria-label="Recipe text"
              />
              <p className="text-sm text-muted">
                Paste a whole recipe from an email or note. “Ingredients” and “Instructions” headings make it instant.
              </p>
            </>
          )}

          {status.data && !status.data.ai_available && (
            <p className="flex items-start gap-2 rounded-xl bg-surface-2 px-3 py-2.5 text-sm text-muted">
              <Icon name="alert" className="mt-0.5 size-4 shrink-0 text-warn" />
              The AI helper isn't available, so only web pages with recipe data and documents with clear
              “Ingredients” / “Instructions” headings can be imported.
            </p>
          )}
          {status.data && !status.data.ocr_available && source === "file" && (
            <p className="flex items-start gap-2 rounded-xl bg-surface-2 px-3 py-2.5 text-sm text-muted">
              <Icon name="alert" className="mt-0.5 size-4 shrink-0 text-warn" />
              Photos and scans can't be read on this server.
            </p>
          )}
          {status.data?.ai_available && status.data.engines.length > 1 && (
            <p className="text-xs text-muted">
              AI helper: {status.data.ai_model}
              {status.data.engines
                .filter((e) => !e.available)
                .map((e) => ` · ${e.name} isn't answering`)
                .join("")}
            </p>
          )}

          <ErrorNote error={run.error} />

          <Button type="submit" variant="primary" className="w-full sm:w-auto sm:px-8" disabled={!ready || run.isPending}>
            {run.isPending ? (
              <>
                <Spinner className="size-4 border-accent-fg/30 border-t-accent-fg" /> Reading the recipe…
              </>
            ) : (
              "Import"
            )}
          </Button>
          {run.isPending && (
            <p className="text-sm text-muted" aria-live="polite">
              {source === "link" ? "Most pages take a few seconds. " : ""}
              If the AI helper is needed it can take a minute or so. You'll be able to check everything before saving.
            </p>
          )}
        </Card>
      </form>
    </div>
  );
}
