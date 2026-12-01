# web

The TheNewLayer web app: Vite, React, TypeScript. `tnl serve` serves `web/dist` at `/` when it exists.

## Commands

Run them in `web/`. Node 24 and npm 11.

- `npm install`: installs the packages from `package-lock.json`.
- `npm run dev`: Vite dev server; `/api` is proxied to `http://127.0.0.1:8600` (start `uv run tnl serve --no-worker` in `server/` first).
- `npm run build`: type-checks and writes `web/dist`.
- `npm run api`: regenerates the typed client in `src/api/generated/` from `../server/openapi.json` with Orval. Never edit the generated files by hand.
- `npm run check`: `tsc --noEmit`, `biome check`, `vitest run`. Must be clean before a commit.

After the server's API changes: `cd server && uv run tnl openapi` (writes `openapi.json`), then `npm run api`.

## Layout

- `src/design/tokens.css`: the only file with a colour, a font, a size or a spacing value. **Provisional in step 1**; the design pass replaces it.
- `src/design/ui/`: the primitives (`AppShell`, `Panel`, `DataTable`, `Badge`, and so on). Typed components, no data fetching. They are the only code that uses `react-aria-components` and Tailwind.
- `src/features/`, `src/routes/`: screens. They compose primitives and pass data and semantic props (`tone`, `density`, `gap`). No `className`, no `style`, no colour. `src/design/boundary.test.ts` enforces this.
- `src/api/generated/`: Orval output, committed. Hooks are named after the operation ids (`useGetHealth`, `useListItems`, ...).
- `src/api/events.ts`: the root route renders `EventStreamProvider`, which owns the one `EventSource` on `/api/events`. Views call `useEventStream(handlers)` to register handlers; they never open a stream. On `reset` every query is invalidated once, then the handlers run.
- `src/routeTree.gen.ts`: written by the TanStack Router plugin from `src/routes/`; committed.

## Versions

The versions `npm create vite@latest` and `npm install` resolved on 2026-12-01: Vite 8.4.0, React 19.3.1, TypeScript 7.0.2, Orval 8.51.0, Tailwind 4.3.5, `@rolldown/plugin-babel` 0.3.2, `babel-plugin-react-compiler` 1.0.0. Orval declares no TypeScript peer dependency and runs on TypeScript 7, so TypeScript is not pinned.

The React Compiler runs through `@rolldown/plugin-babel` with `reactCompilerPreset()`. Licence comments are kept in the build, which also leaves `react-compiler-runtime` visible in `dist/assets`.
