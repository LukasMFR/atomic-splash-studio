# Interface decision record — Atomic Splash Studio

Guidance reviewed: Anthropic `frontend-design` (https://github.com/anthropics/skills/tree/main/skills/frontend-design) and Vercel `web-design-guidelines` (https://github.com/vercel-labs/agent-skills/tree/main/skills/web-design-guidelines).

## Product, audience, primary job
A serious local inference workbench for a technical user on Apple Silicon. The primary job is to observe a model thinking, measure generation, and keep a reproducible record without leaking credentials to the browser or a remote server.

## Design tokens
Dark ink #0c1219; dark surface #131c26; second surface #192532; border #2b3a49; text #e9f0f3; accent mineral teal #64c4b8; reasoning iris #b5a4dd; warning ochre #e2b474. Light base #f1f5f7, surface #ffffff, text #1c2a35, teal #1e8076.

## Type
System San Francisco / -apple-system for comfortable dense reading, SF Mono / ui-monospace for data and code only. Typical body 14px/1.6; interface chrome 12–13px. Do not pepper headings with all-caps eyebrows.

## Structure
Large: left navigation (264px), center conversation and composer (minmax 0, 1fr), right inspector (290px). Middle message body max 840px, readable <80ch. Narrow: drawer nav and inspector; composer respects safe area. System theme respected, user override persisted.

## Identity / design point of view
The distinguishing visual is the vertical reasoning rail inside each generated reply and the instrument-style telemetry row. Rest is quiet and flat. No decorative gradients, random icons, fake social proof, shadow-heavy cards, emojis, or repetitive badged headings. Strong spacing and typography, neutral chrome.

## Decisions from critique
Avoided neon terminal-green/cyberpunk aesthetic (too cliché). Avoided purple dashboard cards and a big hero; the main product is the transcript and run inspector, not a landing page. Use restrained teal for actions and violet only for reasoning. Dense numeric settings in the inspector, not floating panels. Clear empty state with a prepared cryptography prompt.

## Performance plan
No React hydration/build chain; native DOM modules. SQLite WAL, bounded queries, streaming NDJSON, batched token display via requestAnimationFrame, syntax highlighting deferred until messages settle. Static assets cached with hashing/mtime, MathJax only when math found. Browser never stores API credentials.

## Accessibility plan
Semantic buttons/inputs, keyboard escape/drawer, skip link, focus-visible outlines, aria-live status, contrast, reduced motion, responsive 360px+, 44px touch targets for mobile, no hover-only critical actions. User text rendered server-side escaped/sanitized.
