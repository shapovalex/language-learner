---
title: 'General-purpose wording and an in-app Help screen'
type: 'feature'
ticket: ''
created: '2026-12-05'
status: 'built'
baseline_revision: 'a5ad0a382321850680ecb895ed328cbe09549366'
route: 'full'
route_source: 'auto'
risk: 'low'
review: 'quick'
review_source: 'pinned'
lenses_ran: ['quick']
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** The app still reads as one person's setup: UI errors say "Make sure Anki Desktop is open on the Mac mini", docs and the config template use `mac-mini.…ts.net` hostnames, and tests carry the author's name and machine. A new user also has no in-app guidance on how LanguageLab teaches or how to get the OpenRouter/Azure keys and Anki + AnkiConnect running.

**Approach:** (1) Replace every Mac-mini / author-specific reference in user-facing copy, shipped docs, `env.example` and tests with neutral wording ("the computer running LanguageLab") and neutral placeholders (`my-computer.…`). (2) Add a static Help screen at `/help`, reachable from the Main nav and the Menu sheet, with four sections: how LanguageLab teaches, getting an OpenRouter key, getting an Azure Speech key (optional), and installing Anki with AnkiConnect.

**Decisions (from the user, 2026-12-05):**
- Keep both deferred goals in one plan.
- Stack the work on branch `feat-optional-azure-openrouter-tts` (PR #98).

## Boundaries & Constraints

**Always:** Tailscale stays a documented, optional remote-access route; only hostnames that name the author's machine change. GitHub repo URLs (`shapovalex/language-learner`) and the LICENSE copyright stay: they are the project's real home. Help is plain static content built with safe DOM APIs (no `innerHTML` from strings), uses existing CSS tokens and classes, and links out to official sites in a new tab (`target="_blank" rel="noopener"`). Help text matches the app as built: OpenRouter key required, Azure optional and only needed for Pronunciation and Azure voices, config editable on the Setup screen.

**Never:** No change to `spec-draft.md` or anything under `_bmad*` (historical records). No change to Tailscale discovery behaviour, to the hard-coded Russian translation language, or to note-type field names. No Markdown renderer or new dependency. No server-side Help route beyond the existing SPA shell fallback.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Open Help | Click "Help" pill (desktop) or Menu row (phone) | `/help` renders, `<h1>` "Help", Help marked `aria-current` | No error expected |
| Deep link | Load `/help` directly | Shell served, Help screen mounts | No error expected |
| Help without Azure | `/api/capabilities` says pronunciation off | Help still shows the Azure section, labelled optional | No error expected |
| Anki unreachable | A save/delete fails because Anki is closed | Message says "Make sure Anki Desktop is open on the computer running LanguageLab, then try again." | Same recovery as today |

</frozen-after-approval>

## Code Map

- `src/language_lab/static/screens/{captures,item-detail,make-item}.js` -- 5 strings "…open on the Mac mini…" (captures.js:123, item-detail.js:668/781/852, make-item.js:70).
- `tests/support/{delete_item_screen,items_screen}.py`, `tests/e2e/{test_captures_compose,test_captures_delete}.py` -- assert those strings; update to the new wording.
- `docs/install.md:3,59`, `docs/remote-access.md:23,51,54`, `docs/configuration.md:106`, `src/language_lab/env.example:18` -- `mac-mini.tailnet-name.ts.net` and "e.g. a Mac mini"; use `my-computer.tailnet-name.ts.net` / "the computer that runs Anki". `tests/unit/test_docs_consistency.py:38` `PLACEHOLDER_TAILNET_HOST` must match.
- Test placeholder `mac-mini.tail1234.ts.net` -> `my-computer.tail1234.ts.net`, consistently in: `src/language_lab/tools/record_tailscale_fixtures.py:70,178` (`TAILNET_HOST`, `HostName`), `tests/fixtures/tailscale-status.json`, `tests/fixtures/tailscale-serve-headers.json`, `tests/support/hosts.py:20`, `tests/support/app_env.py:27`, `tests/api/test_host_origin_allow_list.py:182` (keep mixed case: `My-Computer.tail1234.ts.net`).
- `tests/integration/test_record_tailscale_fixtures.py:28-80` -- simulated real host `oleksiis-mac-mini.tail9f3e2.ts.net` -> e.g. `someones-laptop.tail9f3e2.ts.net`; keep the scrub assertions meaningful. `tests/integration/test_record_anki_probe.py:19` `"Oleksii Personal"` -> `"Other Profile"`.
- "Mac Mini" in prose: `tests/fixtures/README.md`, `tests/integration/test_record_anki_fixtures.py:3`, `tests/integration/test_release_wheel.py:5` -> "the host machine". Leave `adapters/tailscale.py` macOS CLI path alone (real macOS support, not personal).
- `src/language_lab/static/index.html` -- add Help pill in `.main-nav` and Help row in `#menu-sheet`, after Setup, `data-area="help"`.
- `src/language_lab/static/router.js` -- add `[/^\/help$/, "help", () => ({})]` to `ROUTES`; `areaOf` already returns the route name.
- `src/language_lab/static/screens/help.js` (new) -- `mount(root)` returns unmount; pattern from `screens/setup.js` (h1, sections). Reuse classes like `review-title`, `make-item-hint`; add minimal `.help-*` rules in `static/css/studio.css` only if needed.
- `tests/support/navigation.py` -- add `HELP = Destination("/help", "Help", "Help")` to `DESTINATIONS` and "Help" to `AREAS`; `test_navigation.py` `SCREEN_MODULES` gains `("help", {}, "Help")`.
- `docs/README.md`, `README.md` -- one line noting the in-app Help screen.

## Tasks & Acceptance

**Execution:**
- [ ] UI screens (3 files) + their tests/support -- reword the Mac-mini error body -- user-facing cleanup.
- [ ] docs + `env.example` + `test_docs_consistency.py` -- neutral placeholder host and wording.
- [ ] Recorder placeholder, Tailscale fixtures, hosts/app_env/allow-list tests -- rename `mac-mini` placeholder consistently.
- [ ] Recorder/probe tests and test prose -- remove author name and machine.
- [ ] `index.html`, `router.js`, new `screens/help.js`, CSS if needed -- Help screen.
- [ ] `tests/support/navigation.py`, `tests/e2e/test_navigation.py`, new `tests/e2e/test_help.py` -- nav coverage plus Help content: the four section headings and that external links open in a new tab with `rel="noopener"`.
- [ ] `README.md`, `docs/README.md` -- mention Help.

**Acceptance Criteria:**
- Given the repo outside `spec-draft.md`, `_bmad*`, `.claude` and `evals/`, when grepping case-insensitively for `mac ?mini|oleksii`, then there are no matches (`shapovalex` only in repo URLs and LICENSE).
- Given any width, when the user opens Help from the Main nav or Menu sheet, then the Help screen shows sections "How LanguageLab teaches", "OpenRouter key", "Azure Speech key (optional)", "Anki and AnkiConnect", with no console errors.
- Given the full test suite, when it runs, then it passes, including the nav tests with five areas.

## Design Notes

Help content outline (short paragraphs and ordered lists, no jargon):
- **How LanguageLab teaches:** jot words/phrases as Captures; turn one into an Item (a Draft written by the AI, which you edit and save); each Item becomes Anki cards — Understand, Produce, Write, Example (with example audio) and Pronounce; new Items unlock Produce/Write after the first Understand review; study `<Prefix>::Study` in any Anki app; practise Pronounce cards on the Pronunciation screen (needs Azure); French also gets a Reading Rules deck.
- **OpenRouter key:** sign up at openrouter.ai, add credits, Keys -> Create key, paste into Setup -> Configuration (or the first-start prompt); restart.
- **Azure Speech key (optional):** turns on Pronunciation scoring and Azure voices (e.g. Canadian French). portal.azure.com -> create a Speech resource (free F0 tier available) -> Keys and Endpoint -> copy Key 1 and the Region; set both in Setup -> Configuration; restart.
- **Anki and AnkiConnect:** install Anki Desktop from apps.ankiweb.net on the same computer; Tools -> Add-ons -> Get Add-ons -> code `2055492159`; restart Anki; keep it open while using LanguageLab; run Setup; back up first (File -> Create Backup). Note AnkiConnect has no key, keep it on 127.0.0.1.

## Verification

**Commands:**
- `make test` -- expected: all pass.
- `make lint` -- expected: clean.
- `git grep -n -i -E 'mac ?mini|oleksii' -- . ':(exclude)_bmad*' ':(exclude).claude' ':(exclude)evals' ':(exclude)spec-draft.md'` -- expected: no output.

## Review Triage Log

Pass 1 (quick lens): high 0, medium 2, low 2, false 0, maybe-false 0. All routed to patch (copy/test-only fixes, no public surface).

| Verdict | Route | Finding | Evidence / action |
|---|---|---|---|
| medium | patch | help.js Azure/OpenRouter text implies Azure key alone switches voices | settings.py:111,113 default TTS_*_PROVIDER to openrouter; reworded and added "speech from → azure" step |
| medium | patch | help.js card list wrong for Sentences; unlock omits Example | manifest.py `_ORDS`, `LOCKED_ORDS`; reworded |
| low | patch | OpenRouter steps tell first-start users to restart | install.md first start writes then starts; restart tied to Setup save only |
| low | patch | test_help Azure-off test never proves stub applied | help.js ignores capabilities; added assertion on Pronunciation nav absence |
