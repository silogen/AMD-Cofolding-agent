<!--
Copyright Advanced Micro Devices, Inc.
SPDX-License-Identifier: MIT
-->

# Web user interface

The browser app for the cofolding agent: saved conversations, a 3D structure
viewer (Mol*), molecule drawings (RDKit.js), a sketcher (Ketcher), and the
REINVENT, Boltz and ADMET results each prompt produced.

```
browser ── Vite (laptop) ──forwarded port──▶ dd-web (compute node) ─┬─ dd-mcp: REINVENT, jobs
                 adds the access token                              └─ Boltz, ADMET, … over HTTP
```

`dd-web` (`reinvent4_agent/web/`) is the gateway; it runs the same agent as
the terminal client. The app talks to it only through `/api`.

## Run it

- **With Docker Compose:** `docker compose --profile ui up -d dd-web ui` on the
  compute node, then `ssh -L 8080:localhost:8080 <compute-node>` and open
  <http://localhost:8080>. This path has not been tested with the current UI.
- **On a Slurm cluster:** start the gateway with the Apptainer scripts under
  `services/singularity/`, forward its port to your machine, and serve the UI
  with `VITE_PROXY_TARGET` pointing at it.

## Develop

Node 20.19+ or 22.12+. Point the dev server at a running gateway with
`VITE_PROXY_TARGET` (and `VITE_PROXY_TOKEN` if it was started with
`REINVENT4_WEB_TOKEN`) before `npm run dev`, and it reloads on every save.
`mock/mock_gateway.py` answers the chat only; the side panels need a real
gateway.

The event and API shapes are in `frontend/src/types/api.ts` and
`reinvent4_agent/web/events.py`; change them together.

Checks, from `services/ui/frontend`:

```bash
npx tsc -b && npx eslint src && npx vitest run && npx vite build
```

The gateway tests are `tests/test_web_*.py` at the repository root.

## Conventions

- Colours come from the semantic tokens in `src/index.css` (`bg-raised`,
  `text-muted`, …), never raw values.
- The layout is mobile first; `lg:` adds the side-by-side view. Touch targets
  use the `touch:` variant (`pointer: coarse`), not a width breakpoint.
- `package-lock.json` is committed; the image build runs `npm ci`.
