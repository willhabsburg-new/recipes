import { Link } from "react-router-dom";

import { useAuth } from "../api/hooks";
import { LegalPage, Section } from "../components/LegalPage";

export function TermsPage() {
  const contact = useAuth().data?.contact;
  return (
    <LegalPage title="Terms of service">
      <p>
        Will's Recipes is a free, personal, non-commercial community project for sharing recipes. By using it
        you agree to these terms. If you don't agree, please don't use it.
      </p>

      <Section title="Your account">
        <p>
          You must be at least 13 years old. You are responsible for what is done with your account. How your
          information is handled is described in the{" "}
          <Link to="/privacy" className="text-accent underline">privacy policy</Link>.
        </p>
      </Section>

      <Section title="What you add">
        <p>
          What you write and photograph stays yours. By adding it you allow the site to store, copy, resize and
          show it, with your name, to other people who use the site, and you allow them to cook from it and keep
          copies for their own personal use. Only add recipes and photos you have the right to share.
        </p>
      </Section>

      <Section title="Rules">
        <p>
          Be decent. No abusive, hateful, illegal or explicit content, no advertising, and nothing that
          interferes with the site or gets around its limits.
        </p>
        <p>
          The people who run the site may hide, change or remove anything and ban any account. Some content is
          hidden automatically until someone has looked at it.
        </p>
      </Section>

      <Section title="Cooking at your own risk">
        <p>
          Recipes come from members and are not tested or checked for safety. Check allergens, cooking
          temperatures and food safety yourself.
        </p>
      </Section>

      <Section title="No guarantees">
        <p>
          The site is provided as is, without any warranty. It may change, be unavailable, lose data or close
          at any time, so keep your own copy of anything you care about. As far as the law allows, the people
          who run it are not liable for any loss or harm from using it.
        </p>
      </Section>

      <Section title="Changes and questions">
        <p>
          These terms may change; the current version is always on this page. Using the site after a change
          means you accept it.
          {contact && <> Questions go to <strong>{contact}</strong>.</>}
        </p>
      </Section>
    </LegalPage>
  );
}
