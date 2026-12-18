# Writing the narrative

The reader is a manager presenting to their leadership. They need three things: a number
they can say out loud, proof that it is real, and what to do next.

## Headline

One sentence, the biggest true outcome, in their terms.

- Good: "Nudgebee investigated 1,200 alerts in 14 days — a root cause ready about 3 minutes after each alert, 700 of them outside office hours."
- Good: "450 engineer-hours of alert investigation handled by Nudgebee this period, about $27,000 at your rate."
- Bad: "Nudgebee leverages AI to transform incident response." (no number, a feature)

## Summary bullets (3–5)

Each: number → what it means. Order: time given back, speed, coverage, noise, next value.

- "18,000 alerts came in; Nudgebee condensed them to 6,000 distinct issues and 600 incidents."
- "An SOP from your knowledge base was found and followed in 800 investigations — typically within 10 seconds."
- "Fixes were proposed for 500 investigations; 90 actions already carry the exact command, a check and a rollback."

Good extra angles when the data supports them: the week-by-week trend (SOP-followed or
fix share rising), the off-hours share ("65% of investigations ran outside office hours"),
the alert types where it is strongest, and how many people use it directly.

## Highlights (2–3)

From `metrics.examples`. Title = what broke, in plain words. Meta = class · priority ·
time to root cause (`rc_seconds`). Body = what Nudgebee found and the fix, 2–3 sentences,
keeping the real resource names. Choose ones a manager would recognise as a real save:
an outage-class alert, a non-obvious cause, a concrete fix.

## Recommendations (3–4)

Each is the next step, with its number:

1. **Act on the proposed fixes behind approval** — "root cause is ready in ~3 min and the alert then stays open ~12 min more; N fixes are ready to run with a rollback." Don't promise the whole gap goes away: some alerts clear on their own.
2. **Apply the alert-tuning suggestions** — "N rules, about M fewer alerts a period."
3. **Add SOPs for the top unexplained alert classes** — from `recurring.top` where `explained` is false, or the `alerts.top_classes` with few SOPs.
4. **Rate investigations** — only if `feedback` has fewer than 20 ratings: "so accuracy can be reported next time".

## Caveats

Only what changes how a number reads: a section missing on this version, pick-up time
covering a subset, the default engineer rate used, a short period.
