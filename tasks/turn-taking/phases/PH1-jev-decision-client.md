# PH1 — Jev decision client

Part of `tasks/turn-taking/plan.md` (PH1); spec design piece 0. This
file lists the phase's tasks in general — detailed directives live in
the task files under `task/`.

**Why first**: both stages (EOU endpointing, barge-in) and the Spike C
evaluation all talk to the same decision endpoint. One client, pinned
against a mock and smoked against the live plane, means every later
phase trusts the wire and focuses on its own logic.

## Tasks (in order)

- [x] **PH1TSK1 — mock `/v1/tasks/run` route**: controllable `p_true`,
  recorded request bodies, the unknown-option 400 trap — the offline
  test seam for the client and everything downstream.
- [x] **PH1TSK2 — `jev_client` transport + tests**: encode/POST/parse
  against the mock; wire format pinned by tests; errors raise.
- [x] **PH1TSK3 — config accessors + live wire smoke**: `eou()` /
  `barge_in()` (default OFF); one real cls decision through the plane
  (`-m live`) to pin the wire against the actual server.

## Phase exit criteria (met 2026-12-16)

- The client produces a parsed decision from the mock route and from
  the live plane; wire details (model key placement, base64 encoding,
  options-as-strings, response path) are pinned by offline tests.
- Error paths (unreachable, bad schema, timeout) raise cleanly.
- Accessors exist, default OFF, documented in the config module
  docstring.
- The full suite is green (`uv run pytest`: 223 passed, 3 live
  deselected by default; `-m live`: 3 passed).
