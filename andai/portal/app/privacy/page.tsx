import type { Metadata } from "next";

import { Wordmark } from "@/components/brand/wordmark";
import { ThemeSwitcher } from "@/components/theme/theme";
import { PRIVACY_CONTACT, PRIVACY_INTRO, PRIVACY_SECTIONS, PRIVACY_STATUS } from "@/content/privacy";

export const metadata: Metadata = { title: "Privacy notice" };

// Public: meeting participants open it from the bot's chat notice without an account. It sits
// outside the (app) and (auth) groups and makes no API call, so nothing redirects a signed-out
// visitor to sign-in.
export default function PrivacyPage() {
  return (
    <div className="relative flex min-h-dvh flex-col overflow-x-clip">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 top-0 -z-10 h-80 bg-[radial-gradient(60%_100%_at_50%_0%,color-mix(in_oklch,var(--ink-bright)_14%,transparent),transparent)]"
      />
      <main className="flex flex-1 flex-col items-center px-4 pt-14 pb-10 sm:pt-20">
        <Wordmark size="md" />
        <article className="mt-10 w-full max-w-2xl">
          <p className="text-xs font-medium text-muted-foreground">{PRIVACY_STATUS}</p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight">Privacy notice</h1>
          <p className="mt-4 text-sm leading-6">{PRIVACY_INTRO}</p>
          {PRIVACY_SECTIONS.map((section) => (
            <section key={section.heading} className="mt-8">
              <h2 className="text-base font-semibold">{section.heading}</h2>
              {section.paragraphs.map((paragraph) => (
                <p key={paragraph} className="mt-2 text-sm leading-6 text-muted-foreground">
                  {paragraph}
                </p>
              ))}
              {section.items ? (
                <ul className="mt-2 list-disc space-y-1 pl-5 text-sm leading-6 text-muted-foreground">
                  {section.items.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              ) : null}
            </section>
          ))}
          <section className="mt-8">
            <h2 className="text-base font-semibold">Contact</h2>
            <p data-testid="privacy-contact" className="mt-2 text-sm leading-6 text-muted-foreground">
              {PRIVACY_CONTACT}
            </p>
          </section>
        </article>
      </main>
      <footer className="flex items-center justify-between gap-4 px-4 py-4 text-xs text-muted-foreground sm:px-6">
        <span>munshi.ai</span>
        <ThemeSwitcher />
      </footer>
    </div>
  );
}
