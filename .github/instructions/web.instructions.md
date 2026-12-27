---
applyTo: "web/src/**"
description: Conventions for the React web UI.
---

# Web UI

- `web/src/api.ts` mirrors the report built by `src/airx/report/json.py`. Change
  both together. `tsc` checks the UI against these types, not against Python, so
  a field renamed only in the backend still compiles and fails at runtime.
- Treat `null` scores as "not scored", never as zero. Format them with
  `formatScore` and `formatDelta` from `web/src/format.ts`, which print a dash.
- Use the color tokens in `web/tailwind.config.ts` and the `card` and
  `focus-ring` classes in `web/src/styles.css` instead of new hex values.
- Give every light color its `dark:` counterpart, because the theme is a class
  on `<html>` and nothing is inverted automatically.
- Label icon-only buttons with `aria-label` and hide decorative SVGs with
  `aria-hidden="true"`.
- Call the server only through `web/src/api.ts`, so that every failure arrives
  as an `ApiError` the error screen can show.

There is no frontend test runner. Check a change with `npm run build` in `web/`,
then look at it in both themes: `npm run dev` proxies `/api` to a server on
port 8000.
