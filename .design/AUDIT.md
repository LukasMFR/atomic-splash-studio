# Design & performance audit

Skills applied: Anthropic `frontend-design` (visual direction), Vercel `web-design-guidelines` (a11y/interaction/performance). Source rules inspected before build and audited after.

## Checks performed

- Semantic HTML (`aside`, `main`, `nav`, `button`, `form`, `dialog`) and screen reader labels for icon-only controls; skip link present.
- Visible `:focus-visible` ring; navigation and sidebar work by keyboard; Escape closes overlays.
- User content read with `textContent` and escaped/sanitized Markdown (`mistune` + `bleach`) before HTML injection; external links receive `rel=noopener noreferrer`.
- Color scheme dark/light/system; browser native form controls inherit the mode; reduced-motion support; mobile safe-area padding.
- Mobile viewport 390×844 tested in Chromium, no horizontal overflow. Desktop viewport 1512×940 tested in Chromium.
- Animation limited to stream cursor, status pulse, open/close drawers; none continuously decorative.
- No UI framework or remote asset runtime; code styles local Prism; MathJax bundled and loaded only for math.
- Batch token updates through requestAnimationFrame; long chat messages have `content-visibility:auto`; API paginates at 100 messages.
- 9 backend unit tests verified including mock streaming events/SQLite persistence, auth, Markdown sanitization, origin restriction. Browser smoke test of sidebar/settings/mobile produced no JS exceptions.

## Intentional limitations

- Browser test uses a mock API; real Splash stream performance remains to be verified on the user's Mac.
- Mobile access over LAN is not enabled by default for security; mobile layout can be tested using device emulation. Secure reverse proxy access requires deliberate setup.
- `reasoning_effort` / `thinking_token_budget` support varies by backend and proxy; no guarantee that the engine honors the requested values.
