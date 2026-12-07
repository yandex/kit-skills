# kit-storefront-constructor

**First read** parent [../../AGENTS.md](../../AGENTS.md).

**Contract:** [kit-storefront-constructor SKILL](./SKILL.md) — full rules.
Routes, projections, and exit codes: [./references/api.md](./references/api.md).

## Safety

- Never add a route that is not already exposed by `./scripts/kit.py`. No generic HTTP
  client, no UI scraping, no browser automation, no alternate transport.
- Never add a mutating code path without an explicit, per-operation `--confirm` gate.
  Dry runs and unconfirmed mutations must perform no token load and no network call.
- The content write transport is the compact full-replace `PUT /constructor` behind
  `content push`. No partial section write, no alternate write route.
  The push gates in `scripts/kitlib/write.py` run locally before confirmation, token,
  and network; never weaken or bypass a gate, and never write a body assembled outside
  the workspace commands.
- Write invariants: read-before-write (`content pull`), CAS through `base_version_id`,
  one reread on 409, no automatic retry of any mutation, and a workspace rebase onto the
  reported `active_version_id` after every successful push.
- The no-publish mode (`content push --no-publish`, body field `activate: false`) is
  server-side and atomic. Its safety rests on **verifying the response**, not the request:
  an old server silently ignores `activate` and publishes. Never weaken the guard that
  treats a missing `active_version_id` as "the edit is live" (loud message, exit 4), and
  never let any code path claim a preview happened without that field.
- Response validators tolerate unknown extra fields. Never add a "no extra fields" check
  to a response validator or an eval assert — the contract grows (`active_version_id` and
  the template `script` did), and such a check turns a server rollout into a client failure
  after a successful mutation.
- A template `alias` is stored unchecked by the server, and `""` is stored as a set alias,
  not as none. It no longer decides whether a section can be hidden — the server accepts
  `hidden` on any Mystique section. `YandexKit.Header` / `YandexKit.Footer` make the
  template the store-wide header or footer; the storefront renders sections on
  `YandexKit.Header` / `YandexKit.AnnouncementBar` templates in the header area and on
  `YandexKit.Footer` in the footer area; an alias naming another native widget is the
  cabinet's «Заменить» feature. Keep the local policy: `""` is dropped from the create body, the
  chrome alias is set only by `--chrome-slot` with the store-wide warning in the plan, and
  everything else is refused (a skill policy, not a server rule — say so in messages).
  Keep chrome templates out of `usual` sections. A section placed onto a
  `YandexKit.AnnouncementBar` template (a cabinet-made one may exist) is allowed with a
  warning in the command report and the push plan, never silently. Keep the composite-copy gate comparing
  widget, `template_id` and settings — the server stores all three once per section id,
  from the parent copy. Switching a slot between the built-in widget and a template is
  `section set --widget` on the slot only: every page copy at once, a template only with the
  slot's own alias, the built-in widget only the slot's own, settings validated against the
  new widget or template, a store-wide warning in the report and the plan — and the same
  command with the other widget is the way back. Keep all of that together.
- Section templates live outside content versions: the write does not carry them and no
  version revert touches them. The push gate refusing a workspace with modified
  `section_templates` is a safety boundary — do not remove it. Markup previews go through
  a temporary template plus a `template_id` rebind. A reviewed update then targets the original ID
  with `base_updated_at`; shared fragments are not versioned.
  `content templates-sync` (and `templates create --work`) only ever adds templates the
  snapshot lacks, to the working copy and the base alike, refreshing the base digest and
  never the base version; a known template that changed on the server is reported, never
  replaced, and nothing edits one side alone. `templates create --work` validates with
  the content snapshot's fragment catalog and recorded storefront address, supplementing
  dependencies from `--fragments-file`. A conflicting storefront flag or environment
  variable must fail locally before confirmation, token loading or network access.
- `POST /constructor-api/migrate` may only ever be sent with strictly empty settings
  (`schema widget-version`). On real data migrate overwrites content with placeholders —
  never add a code path that sends live settings to it.
- Template/fragment deletion uses fixed routes and an explicit per-operation confirmation.
  Preserve unused-vs-explicit-ID semantics, atomic failures, and historical-deletion warnings.
  Media deletion and product/collection page attachment remain unavailable.
- Pages have no endpoint of their own: they travel only inside the full-replace body.
  The page rules in `scripts/kitlib/pages.py` are of five kinds, named as in its module
  docstring and labelled where they are checked: server refusals mirrored (an unknown alias,
  an empty or malformed custom address, a `~` route on a custom page, two pages on one
  pattern, two default pages per alias, `hidden` on an alias that may not be hidden, SEO
  meta on a dynamic pattern, the removal of a default page with an alias); rules that differ between backend versions — the pattern of an
  aliased page: an older backend refuses anything but its own entry, a newer one writes its
  canonical pattern — so it is sent as read and never rewritten from the client's table;
  server rewrites refused — a custom page on a whole canonical pattern, which the server
  makes that system page (silently when the store lacks it, with 400 when the store has
  it); client policy stricter than the server (a custom page on a route of a system page
  the store has; variant/exact derivation; the aliases `page add` does not create); and
  plan warnings. A page a menu item links to cannot be removed — the server refuses the
  whole write with 400 — and `page remove` works on the workspace without reading the
  menus, so it names the check instead of predicting a cascade. Keep the tables in sync with the
  backend by hand — the suite pins them to a snapshot and cannot see the backend change —
  and never weaken the protected-page removal refusal.
  `section status` and the hidden-status push gate mirror the server's table of widgets that
  may be stored `hidden` (`HIDEABLE_SECTION_WIDGETS`); keep it in sync by hand like the
  alias tables. `section remove --page` keeps the server's composite rule — one parent per
  section id — by promoting a remaining copy, and never takes a header or footer slot off
  one page.
  The custom-address character rule is newer than some serving backends: an address the
  edit introduces blocks, a stored one is a plan warning. Turn the warning into a gate only
  once every contour the skill talks to is known to have the rule.
  `variant_type` and `exact` are derived values: never add a code path that lets a caller
  set them by hand. Assigning productCard/categoryAndCollection variants to specific
  products or collections is a separate entity and stays out of this skill — but removing
  an alternative variant clears its assignments on the server, and no revert or
  no-publish write restores them, so `page remove` and the push plan keep saying so.
- Template deletion removes current and historical placements and template versions. Unused
  templates are determined by the latest constructor, hidden sections included. Fragment unused
  considers every saved template and transitive imports. Never silently force-delete a previously
  unused ID, auto-retry a mutation, or claim a content revert restores deleted code. Fresh content
  workspaces are required after template/fragment mutations. Dry runs stay completely offline.
- Custom settings must resolve partials only against the template's direct `used_fragments`
  and their transitive `imports`, selected by UUID, and native definitions against the store's
  frontend schema. Unrelated fragment schemas or function names must not affect the check.
  Content pull snapshots the bindings; editing and push dry-runs stay offline. A workspace
  with fragments but missing bindings requires a fresh pull rather than guessed dependencies.
  Structurally check the template and every selected fragment before validating settings,
  including optional fields without values. Never replace a partial reference with an
  unconstrained schema.
  A fragment upsert is checked against its own import graph; it does not implicitly bind
  that fragment to the template or make it available to unrelated upserts. Saved schema
  strings remain readable/exportable for repair; strictly validate the resulting write.
  Detect schema cycles that revisit the same value without progress; allow recursive
  object schemas over finite values. Enforce string/array length bounds and array uniqueness;
  reject unsupported constraints rather than silently accepting values.
  Keep schema failures separate from inherited value drift: unresolved schemas always block
  the checked edit and push, even if the base settings produce the same schema failure.
  Inherited value drift is compared even for self-contained custom schemas without BFF.
  Binding reads use at most four concurrent requests, preserve catalog order, and must all
  succeed before a content pull writes any workspace files.
- Creating a `SectionTemplate` does not attach it to a page and does not make it visible on
  the storefront. Never report a create as visible.
- Upload only a local file path supplied by the user. Never fetch media from a URL.
- Never print, log, commit, or pass `$KIT_TOKEN` as a process argument. The same applies to
  eval artifacts: they carry sanitized metadata, never bearer values, multipart bytes, or
  full constructor payloads.
- `token web` (`scripts/kitlib/tokenweb.py`) is the only server this skill ever runs, and it
  exists so a token never has to travel through a chat. Every one of its guards is load-bearing:
  loopback bind, loopback peer **and** `Host` header (that pair is what stops DNS rebinding),
  a one-time URL secret compared with `compare_digest` and capped at a wrong-guess count,
  `log_message` silenced, the token accepted only in a POST body, a body-size cap, a CSP with
  no external origin, one successful save then exit, and a deadline. Do not bind another
  interface, do not accept the token in a query string, do not keep the server alive after a
  save, and do not add a route that reads the token back out. The page never calls the API:
  it validates through the same `_token_problem` rule as the CLI and writes the same 600 file.
- The reachability preflight (`unreachable_reason`) is part of that safety, not a convenience.
  A hosted client that prints a loopback link the user cannot open teaches them to look for
  another way to hand over a secret, and the obvious other way is the chat. Refuse instead, and
  say where the token belongs in that environment. The fix for «the page did not open» is never
  binding a non-loopback address or proxying the page — `--force` covers the only legitimate
  case, a port the user forwards themselves.
- That refusal must always name a way forward. A hosted session has two routes: the session's
  environment or secret settings, and the token sent in the conversation as text or file. Keep
  both, in that order, and keep the revoke reminder on the second — its only cost is that the
  value stays in the history. A dead end is not the safe choice; the expected user is a merchant,
  not a developer, and one who cannot proceed invents something worse.
- The built-in base URL is production. Never hardcode a non-production host; other contours
  are reachable only through `KIT_API_BASE_URL` / `--base-url`, and the storefront BFF only
  through `KIT_BFF_BASE_URL` / `--bff-url` (unauthenticated — never send the token to it).
- Telemetry is headers and nothing else — no event endpoint, no install report,
  no background call. Do not add one back.
- Self-update (`scripts/kitlib/selfupdate.py`) is the **one** exception to «never add
  a transport»: it reads `X-Skill-Version` off responses the client already receives and,
  when this copy is older, downloads `github.com/yandex/kit-skills`. That download is the only
  connection in this skill that does not go to the Kit API or the storefront BFF, and it
  carries nothing about the user. Do not widen it: no other host, no manifest endpoint, no
  request whose only purpose is to ask about versions. Its guards are load-bearing —
  `SKILL_VERSION` compared numerically (an unparsable version means «not newer»), a
  stop-latch that never retries the same target twice, archive members checked for
  traversal and links before extraction (the `filter=` argument of `extractall` needs 3.12
  and the floor here is 3.9), installation handed to a **separate process** because this
  one is running from the files being replaced, and a hard skip when the skill directory
  is a symlink or sits inside a checkout. It runs after the command and may never change
  its exit code: a working command must not start failing because a mirror was down.
- Every request identifies the skill. `X-Skill` travels on both transports —
  `request_json` for the API and `http_json` for the BFF — and `--skill-prompt` /
  `--skill-session-id` are threaded into every `request_json` call site. A new
  command that skips them still works, which is exactly why the suite reads this
  file's call sites instead of trusting the commands it knows. The header names,
  the 1000-character limit and the `YANDEX_KIT_SKILLS_TELEMETRY_DISABLED` opt-out
  (which drops every one of them) live once, in `kitlib.common`.
- Menus and the logo are written outside constructor versions and are live at once:
  `menu push`, `menu restore`, `logo set` and `logo restore` each require `--confirm`,
  save the previous state to a snapshot file before the write and read the result back
  (exit `5` when it differs). The server has no version check for a menu, so `menu push`
  rereads it right before the write and refuses a workspace pulled from another state;
  never remove that reread and never turn the refusal into a retry. The alias of a menu
  goes back exactly as it was read: a write without it clears the alias of a system menu.

## Portability

- Python 3 stdlib-only and path-portable (`pathlib`), **floor is Python 3.9** — that is the
  system `python3` on macOS, which is what a colleague running this skill actually gets.
- No PEP 604 (`X | None`) in annotations that are evaluated at runtime unless the module has
  `from __future__ import annotations`.
- Never hand a raw upstream timestamp to `datetime.fromisoformat`. The backend serializes
  time without padding the fraction, so real responses carry 1-9 fractional digits and an
  explicit offset; `fromisoformat` accepts arbitrary digits only from 3.11 onwards. Normalize
  first — see `_normalize_iso8601` in `./scripts/kit.py`; the evaluation suite keeps an
  independent twin of it, deliberately not shared, so a defect in one is caught by the other.

## Evals

The suite for this skill lives in the internal `yandex-kit-skills-internal` package,
together with the rules that govern it (fixtures must not encode the client's own
assumptions; the two live modes stay separate; run on both 3.9 and a modern
interpreter). Behaviour changed here is not finished until that suite is updated
and green against this checkout.

## Changing behavior

When safety or contract behavior changes, update together: `./SKILL.md`,
`./references/api.md`, `./references/workflow.md`, `./scripts/kit.py` and
`./agents/openai.yaml` (kept in sync with the `SKILL.md` frontmatter), plus the
evaluation suite in the internal package.

## Standalone fragment contract

- Fixed `fragments usage/imports` reads return current compact unique dependency nodes and direct edges; usage includes every saved template and latest placements, hidden/unplaced included.
- `fragments pull` fetches source bodies for selected roots plus their forward imports only, saves usage and API origin, and never fetches the complete code catalog. `init` is offline for creates.
- `fragments batch` sends complete creates/updates and source-CAS deletes in one atomic request. Fill update/delete timestamps only from the fingerprinted pulled source, never refresh them on confirmation or retry.
- Offline and unconfirmed paths perform no token/network access. Plans merge consumer impact without duplicates and contain no code unless explicitly requested. Confirmed paths recheck saved impact and refuse changes before mutation. This recheck cannot exclude consumers added concurrently afterwards.
- Preserve the fast confirmed in-place shared update. Before consent, disclose immediate current-storefront changes without preview, all affected consumers, and no fragment history/content rollback. Temporary-template creation consent is separate.
- Combined template+fragment updates require a selected fragment workspace for saved impact and fragment source timestamps. Template CAS alone does not guard fragment code; nested UUID-array deletes remain legacy without CAS. Recommend standalone batch for CAS deletion.
- Backend graph/batch capability must be deployed before publishing these commands. Publish the release before advertising a newer automatic-update version.
- Additional template catalogs and `--fragments-file` resolve imports before nested validation; explicit `--fragments-file` records take priority over saved dependency bodies in both validation stages, while fragment-workspace source timestamps and saved usage remain authoritative for mutations. Load frontend schema caches only for unresolved frontend definitions, preserving the storefront-origin check even when no cache is needed.
- After a successful batch, always report `server_success` and compact applied operations. A local result-file error is `result_save_error` with `written: false`, not a failed server mutation; return success and never repeat the POST.
- Document and preserve create → update → delete semantics for both standalone and nested fragment writes. Do not plan name handoffs or swaps that depend on a later write freeing a function. Prefer the original ID/function for code fixes or fresh unique names for replacements; any required name reuse needs separately reviewed/confirmed writes and fresh pulls, never an automatic split or retry.
- Keep pull/write scope explicit: selected roots are prefilled updates, dependency bodies do not carry their own usage unless selected, and unchanged/read-only targets should be removed from request. Usage is declared metadata without settings; source CAS does not guard consumers or read-only dependencies.
- Explain graph-aware cleanup: unused importers still block deleting dependencies. Use approved importer chains in one batch or importer-first confirmed batches with fresh usage; never expand deletion into used consumers. No self-imports/cycles; new parent/child records may be created together.
