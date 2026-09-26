# Tunnilo design handoff

- `DECISIONS.md` — product and design decisions. Read first. Its last section says which board to build each screen from.
- `FRONTEND.md` — start-from-scratch instructions, the exact templates/static folder structure, and composition rules.
- `boards/*.dc.html` — the design boards. Page markup is inside `<x-dc>…</x-dc>`; every style is inline, so sizes, colors and spacing are exact. Ignore the `support.js` include and the `text/x-dc` script.
- `screenshots/*.png` — each board rendered at 1440×900, for visual comparison.
- `design-tokens.json`, `tokens.css`, `tailwind-theme.css` — colors, type scale, spacing and radii (Tailwind v4 `@theme`; v3 users copy the values into `theme.extend`).
