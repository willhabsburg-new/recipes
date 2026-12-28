import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import { useAuth } from "../api/hooks";

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-2">
      <h2 className="text-lg font-semibold">{title}</h2>
      {children}
    </section>
  );
}

/** Keep this true: if the app starts storing or sending anything new, say so here. */
export function PrivacyPage() {
  const contact = useAuth().data?.contact;
  return (
    <main className="mx-auto max-w-2xl space-y-6 px-4 py-8 leading-relaxed">
      <Link to="/" className="text-sm text-accent underline">Back to Will's Recipes</Link>
      <h1 className="text-2xl font-bold">Privacy and rules</h1>
      <p>
        Will's Recipes is a personal, non-commercial project for sharing recipes. It sends no emails, shows no
        ads, uses no analytics or tracking, and never sells or rents anything about you.
      </p>

      <Section title="What is kept">
        <ul className="list-disc space-y-1 pl-5">
          <li>Your name and email address. With Google sign-in these come from your Google account, along with
            Google's ID number for it. The app never sees your Google password.</li>
          <li>If you were given a password account, a scrambled (hashed) form of the password.</li>
          <li>The recipes, photos, ingredient names and reports you add, including earlier versions of recipes.
            Deleting a recipe hides it, but it stays in the history. Location data is removed from photos.</li>
          <li>A cookie that keeps you signed in, and a record of failed password sign-ins with the internet (IP)
            address, kept to block password guessing.</li>
          <li>Recipes you have opened are also saved on your own device so they work offline.</li>
        </ul>
      </Section>

      <Section title="Who sees it">
        <p>
          Your <strong>name</strong> is shown with your recipes to everyone who is signed in. Your{" "}
          <strong>email address</strong> is visible only to the people who run the site.
        </p>
      </Section>

      <Section title="Other services involved">
        <ul className="list-disc space-y-1 pl-5">
          <li>Render hosts the site and keeps its own request logs, which include IP addresses.</li>
          <li>Supabase hosts the database.</li>
          <li>Google handles sign-in, if you use it.</li>
          <li>OpenAI's moderation service checks recipe text and photos for abusive or explicit content. Your name
            and email address are not sent with them.</li>
        </ul>
      </Section>

      <Section title="Rules">
        <p>
          Be decent. Only add recipes and photos you have the right to share. No abusive, hateful or explicit
          content, and no advertising. The people who run the site may hide or remove anything and ban accounts.
          Some content is hidden automatically until someone has looked at it.
        </p>
      </Section>

      <Section title="Removing your information">
        <p>
          You can ask for your recipes and photos to be erased. Backup copies may keep them for a few weeks
          longer. The site keeps your email address if your account was banned, so the ban holds.
        </p>
        <p>
          {contact ? <>To ask, or with any question, contact <strong>{contact}</strong>.</>
            : "To ask, use the Report button on one of your recipes and say what you want."}
        </p>
      </Section>
    </main>
  );
}
