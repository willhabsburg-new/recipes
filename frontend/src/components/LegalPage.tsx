import type { ReactNode } from "react";
import { Link } from "react-router-dom";

/** The layout of the pages anyone can read without signing in. */
export function LegalPage({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main className="mx-auto max-w-2xl space-y-6 px-4 py-8 leading-relaxed">
      <Link to="/" className="text-sm text-accent underline">Back to Will's Recipes</Link>
      <h1 className="text-2xl font-bold">{title}</h1>
      {children}
    </main>
  );
}

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-2">
      <h2 className="text-lg font-semibold">{title}</h2>
      {children}
    </section>
  );
}

export function LegalLinks() {
  return (
    <p className="text-center text-xs text-muted">
      <Link to="/terms" className="underline">Terms of service</Link>
      {" · "}
      <Link to="/privacy" className="underline">Privacy policy</Link>
    </p>
  );
}
