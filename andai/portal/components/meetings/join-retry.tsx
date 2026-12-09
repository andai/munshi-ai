import { RotateCw } from "lucide-react";

import { retryCopy } from "@/components/meetings/display";
import type { JoinAttempt } from "@/lib/meetings";

// The bot is trying the join again (its retry notice from the live stream): which attempt, why the
// last one failed, and when the next one starts.

export function JoinRetry({ attempt, platform }: { attempt: JoinAttempt; platform: string }) {
  const copy = retryCopy(attempt, platform);
  return (
    <section
      aria-labelledby="join-retry-title"
      aria-live="polite"
      data-testid="join-retry"
      data-attempt={attempt.attempt}
      data-cause={attempt.cause}
      className="relative flex gap-3 overflow-hidden rounded-xl border border-border bg-secondary/60 p-4 pl-5"
    >
      <span aria-hidden="true" className="absolute inset-y-0 left-0 w-1 bg-saffron" />
      <RotateCw aria-hidden="true" className="mt-0.5 size-5 shrink-0 text-primary" />
      <div className="grid min-w-0 gap-1">
        <h2 id="join-retry-title" className="text-sm font-semibold">
          {copy.title}
        </h2>
        <p className="text-sm text-foreground">{copy.text}</p>
      </div>
    </section>
  );
}
