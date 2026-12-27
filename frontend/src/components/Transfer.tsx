import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api } from "../api/client";
import type { ImportReport } from "../api/types";
import { Button, Card, ErrorNote } from "./ui";

/** Admin only: download every recipe, or add the recipes from such a download. */
export function Transfer() {
  const qc = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const run = useMutation({
    mutationFn: (dryRun: boolean) => {
      const form = new FormData();
      form.append("file", file!);
      return api<ImportReport>(`/admin/import?dry_run=${dryRun}`, { method: "POST", body: form });
    },
    onSuccess: (report) => {
      if (!report.dry_run) qc.invalidateQueries();
    },
  });
  const report = run.data;

  return (
    <Card className="p-4">
      <h2 className="mb-1 font-semibold">Export and import</h2>
      <p className="mb-3 text-sm text-muted">
        The export holds every recipe with its ingredients and photo, but not accounts or history.
        Importing only adds: recipes that are already here are skipped.
      </p>
      <a href="/api/admin/export" download className="text-sm text-accent underline">Download all recipes</a>

      <label className="mt-4 block text-sm text-muted">
        Import from an export file
        <input type="file" accept=".zip,application/zip" className="mt-1.5 block w-full text-sm"
          onChange={(e) => { setFile(e.target.files?.[0] ?? null); run.reset(); }} />
      </label>
      {file && !report && (
        <Button className="mt-3" disabled={run.isPending} onClick={() => run.mutate(true)}>
          {run.isPending ? "Reading…" : "Preview"}
        </Button>
      )}
      <div className="mt-3"><ErrorNote error={run.error} /></div>

      {report && (
        <div className="space-y-2 text-sm" aria-live="polite">
          <List title={report.dry_run ? "Will be added" : "Added"} items={report.added} />
          <List title="Skipped" items={report.skipped} />
          <List title="New ingredients" items={report.new_ingredients} />
          <List title="Warnings" items={report.warnings} />
          {report.added.length === 0 && <p className="text-muted">No new recipes in that file.</p>}
          {report.dry_run && report.added.length > 0 && (
            <Button variant="primary" disabled={run.isPending} onClick={() => run.mutate(false)}>
              {run.isPending ? "Importing…" : `Import ${report.added.length} recipe${report.added.length === 1 ? "" : "s"}`}
            </Button>
          )}
        </div>
      )}
    </Card>
  );
}

function List({ title, items }: { title: string; items: string[] }) {
  if (!items.length) return null;
  return (
    <div>
      <p className="font-medium">{title} ({items.length})</p>
      <ul className="max-h-48 list-disc overflow-auto pl-5 text-muted">
        {items.map((item, i) => <li key={i}>{item}</li>)}
      </ul>
    </div>
  );
}
