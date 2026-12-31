# Live World Map — audit roadmap

Audited 22–23 Dec 2026 on branch `fix/first-run-and-widget-polish` (main is 0.57, unreleased; v0.56 is the last tag).
No code was changed. **There is no `SPEC.md` in the repository or the uploads**, so the audit measured the app
against what it promises in public: `README.md`, `docs/GUIDE.md`, `docs/SOURCES.md`, `docs/COVERAGE.md`,
`docs/DEPENDENCIES.md`, `SECURITY.md`, and the Store listing text. Where a judgement depends on a requirement no
document states (translations, screen readers), that is said.

Method: four reviewers (features/helper, QML/accessibility/performance, security/data integrity, tests/CI/deployment)
produced 61 findings with file and line; three independent reviewers with no sight of the first pass then tried to
disprove each one by reading the code and running experiments (timezone runs, a truncated-download server, socket
spies, a real CPython 3.9.25, coverage). Nothing was refuted outright; 12 were weakened and re-ranked; what follows is
what survived, in the rank the verifiers agreed to. Baseline: `pytest` 92 passed, `ruff` clean, `scripts/check.py` clean.

Legend: **Evidence** is what was read or run; **Done when** is the check that closes the item.

---

## 1. Blocks release (before tagging v0.57)

- [x] **Event ages for storms, floods and fires are off by the UTC offset.**
  `storms.py:25,96`, `floods.py:91,95`, `fires.py:34,38,430,464-470` — `datetime.strptime(v[:19], fmt).timestamp()`
  on UTC strings with no tzinfo, so the epoch is taken in the desktop's local zone. Quakes, tsunami, maritime and VAAC
  do it right (`.replace(tzinfo=timezone.utc)`).
  **Evidence:** reproduced — a GDACS feature modified 2 h ago gives `hours = 2.0` under `TZ=UTC`, **−6.0** under
  `TZ=America/Los_Angeles`, **11.0** under `TZ=Asia/Tokyo` (`storms._when`, `fires.fetch_fires`). Affects "x h ago"
  labels, the `first_hours` pulse windows, "since" days; negative west of UTC. CI runs in UTC and cannot see it.
  **Done when:** one `utc_epoch()` helper in `common.py` replaces the five copies, and a test runs the GDACS and EFFIS
  fixtures under `TZ=America/Los_Angeles` and `TZ=Asia/Tokyo` asserting the same hours as under UTC.

- [x] **A truncated download is kept as a good file and never fetched again.**
  `common.py:711-728 download()` checks https and the size cap only; `fetch.py:461-462` renames each monthly JPEG into
  place unchecked; `setup.py:62-63 missing()` is `exists()`; `fetch.py:30-32` gunzips GeoIP straight into the final
  path (no `.part` + `replace`, unlike `download()` itself); `net.py:191-196` turns an unreadable `.mmdb` into a note,
  never a re-download.
  **Evidence:** reproduced — a local server announcing `Content-Length: 1000000`, sending 100 000 bytes and closing
  makes `download()` return silently (no exception, Python 3.13); the short file is renamed into place; `night.jpg`'s
  `Image.open` at `fetch.py:471` then raises `OSError` outside the `except ImportError` at `:474`, so the item is
  marked failed while the files "exist" and `missing()` stays false until a purge.
  **Done when:** `download()` compares bytes read with `Content-Length` when given and validates by type before
  `replace` (JPEG magic / `json.loads` / gzip CRC); GeoIP is written to `.part` then replaced; `missing("geoip")`
  also requires the file to open; a test feeds a short body and asserts the destination is not created and
  `missing()` stays true.

- [x] **Oil-and-gas infrastructure is on by default while the Guide says off, and it is the 41-minute first run.**
  `livemap/contents/config/main.xml:321` `<default>true</default>`; `docs/GUIDE.md:16` (twice) and `:65` "off by
  default". With it on, `main.qml:46-51` puts `infrastructure` into the first-run queue (`setup --what`,
  `main.qml:87`). `infra.py:115-131`: per 60° band 2 attempts × 2 servers × `timeout=200` + `sleep(15)` ≈ 815 s worst;
  `[timeout:180]` at `:112` lets each of the 14 serial queries (`:33` seven bands × `:147-158` two queries) take 180 s
  with no failure; a failing band splits 60→30→15 (`:140-146`); no total budget. Meanwhile the UI promises "a few MB …
  a minute or two" (`setup.py:26`, `main.qml:85,89`, `StatusPanel.qml:47`, `infra.py:162`) and `setupRunning` stays
  true for the whole run (`main.qml:55` holds the layers' notes). `setup.py:139-140` admits the 41 minutes.
  **Evidence:** read, and arithmetic; real Overpass timings could not be measured here (no network) — the per-item
  `setup: … done in m:ss` journal lines added on this branch will give the actual split on the next purged run.
  Note the map itself lands first (`setup.py:67-80` queues maps and borders before it), so the harm is the long
  "downloading…" state, the false promise, and a layer on by default that the docs say is off.
  **Done when:** `ShowInfra` defaults to `false` (or infrastructure leaves the first queue and runs by itself with a
  total budget, e.g. 5 min, then retries on the 6-hour pass); docs and default agree and `test_consistency` asserts
  the documented defaults; a purged install shows `setup: maps … done` and `setup: borders … done` within ~3 min and
  the note for infrastructure says "several minutes; the map works meanwhile".

- [x] **The widget downloads NASA FIRMS hotspots (5–20 MB every 3 h) with Wildfires off.**
  `feed.py:757-758` gates `fetch_hotspots()` only on `fire_focus < 2` (default 1, `main.xml:59`), not on `ShowFires`
  (default false, `main.xml:58`) nor the hotspot bit of `FireSources` (default 29 excludes it, `main.xml:64`);
  `read_fire_sources()` is used only for incidents (`:649`). Worst latency inside `feed`: `fires.py:204-212` 3 files ×
  2 hosts × `timeout=90` = 9 min. Contradicts `README.md:46` "a few hundred KB an hour".
  **Evidence:** reproduced — with a `layers.json` lacking `fire` and `fire_sources: 29`, `cmd_feed` requested all six
  FIRMS URLs before anything else; same on a fresh install with no `layers.json`.
  **Done when:** `feed` skips hotspots unless `fire` is in `read_layers()` and `read_fire_sources() & 2`; a test with
  that `layers.json` asserts `fetch_hotspots` is not called.

- [x] **The privacy claim is false as written.**
  `README.md:141` "nothing about you leaves the machine"; `SECURITY.md:3-5` "the only data about you is the Network
  layer … never leaves your machine". But `sky.py:23,28,217-218` send the home coordinates to Open-Meteo at `%.4f`
  (≈11 m) and `radar.py:224/264` fetch RainViewer tiles around home (zoom 6, ~500 km, coarse). `docs/SOURCES.md:470-473`
  and `GUIDE.md:128-129` name the services but not that the coordinates are the query. Only after a home is set.
  **Evidence:** read; confirmed by the security verifier.
  **Done when:** README, SECURITY and the Coverage page say "when the Sky tab or radar is on, your home coordinates
  go to Open-Meteo and RainViewer"; `sky.py` rounds to `%.2f` (enough for a forecast).

- [x] **Public text undercounts the styles and the Store listing has a typo.** *(repo side done in 0.58; the listing is edited on the Store)*
  `README.md:88` "**Seven styles**" (lists six); `docs/PUBLISHING.md:55` "thirteen", `:75` "Seven map styles";
  `docs/index.html:280` "Fifteen"; `ls livemap/contents/styles/*.json` = 15. Store listing (edit on the Store, not in
  the repo): "IIS live stream" → "ISS", "seven map styles" → fifteen, opener "Real-time global event map".
  **Evidence:** grep; the listing text is in the project note, not verifiable from the repo.
  **Done when:** the counts match the folder and a consistency test counts `contents/styles/*.json` against README.

## 2. Should fix (next release or two)

- [x] **Style ids reach the shell unquoted.** `config.qml:858,860` `"read --id " + id`, `:1270` `"delete --id " +
  form.cfg_StyleName`, `:2946` export; `styleCmd` (`:846`) concatenates raw while `quoted()` (`:847`) exists and is
  used for names and paths. Ids are `"user:" + p.stem` for any `*.json` in the styles folder (`styles.py:238`), a
  folder the UI opens for the user (`config.qml:1271`); `_slug` (`:77-79`) runs only on save/import. A dropped file
  named `a;xdg-open evil.json` runs its stem when its swatch is clicked; everyday effect: a stem with a space or quote
  breaks read/delete/export. No privilege boundary (same user), but the workflow is one the UI offers.
  **Done when:** every id goes through `quoted()` and `list_styles` drops stems not matching `[a-z0-9-]+`; test: a file
  `x;touch pwned.json` dropped in the folder, selected — no `pwned` appears.

- [x] **The widget list is rebuilt every 30 s while in front.** *(needs your test: scroll, wait a minute, the position holds)* `livemap-widget/contents/ui/main.qml:185-188` Timer sets
  `nowSec`; `:191 isSoon()` reads it inside the sort of `shown` (`:193-214`); `rows` (`:256-279`) reads it via
  `kindFact` (`:238,:243`); `:719 model: root.rows` — a new JS array means every delegate is destroyed and recreated and
  the scroll position is lost (the comment at `:722-724` says so). **Done when:** scrolling the Events list and waiting
  60 s keeps the position; `rows` is rebuilt only when items or filters change (evaluate `isSoon` in the delegate or
  use a `nowSec`-free sort key). Desktop verification only.

- [x] **Pictures are fetched from the internet inside plasmashell.** widget `main.qml:497` `picture: previewMode >= 2
  ? it.image : ""`, `:516` `source: bubbleBody.picture`, `:519 cache: true`, `:521-522` "loaded from the source
  directly" for pictures the helper has not fetched yet (`feed.py:302-314` budget). `sourceSize` bounds the decode,
  not the download. URLs come from the helper's own sources, not feed text. **Done when:** `picture` is set only for
  `file://` paths and the bubble says "fetching…" otherwise.

- [x] **No overlap guard on helper runs; a hung command is never reaped.** `QuakeLayer.qml:112-120` and the eleven
  other layers refresh on timers with no busy check (grep `busy|exec.running` = 0 hits; `Exec.qml:20` counts `running`
  but nothing reads it); `Exec.qml:30-38` destroys a DataSource only in `onNewData`. Every HTTP call has a socket
  timeout (`common.py:622` 6 s … `infra.py:120` 200 s) but no command has a process deadline except `status`
  (`grep alarm|SIGALRM` = 0). **Done when:** `cli.py` arms a watchdog (`signal.alarm`, ~120 s, longer for `setup`)
  for every command and `Exec.qml` drops a source older than that; `pgrep -c livemap-helper` never exceeds the layer
  count.

- [x] **`safe_xml` only looks at the first 4 KB.** `common.py:677-679` `head = text[:4096]`. **Evidence:** 5 000 chars
  of comment then `<!DOCTYPE … <!ENTITY …>` passed and the entity expanded (callers `storms.py:136,195`, `vaac.py:42`,
  `tsunami.py:47`, `warnings.py:196`, `volcanoes.py:27`). Residual risk is low: libexpat ≥ 2.4 stops amplification
  (verified) and ElementTree never fetches external entities. **Done when:** the check runs over the whole text; a test
  with 5 KB of comment + DOCTYPE expects `ValueError`.

- [x] **`livemap.sh` ignores `XDG_DATA_HOME` in one place and overlays installs.** `:31-33` and `:383` honour it,
  `:357` `dest="$HOME/.local/share/plasma/…"` does not, so the "prove the files landed" fallback (`:357-359`) is
  silently skipped on such systems; `:359 cp -r "$folder/contents" "$dest/"` keeps files deleted upstream. **Done when:**
  one `PLASMA_DIR` is used in all three places, the copy clears `$dest/contents` first, `shellcheck livemap.sh` is
  clean.

- [x] **`livemap.sh` reports the wrong script version and misdescribes Pillow.** *(version done in 0.58; the Pillow line with the should-fix branch)* `:26 VERSION_SCRIPT="0.46"` printed by
  `doctor` (`:178,:222`) into bug reports; `:203` says Pillow only affects cloud stitching, while `fetch.py` imports
  PIL at 11 sites and `DEPENDENCIES.md:36` lists what is lost (every non-seasonal style, region frames, tz tint, radar,
  the style tiles). **Done when:** `VERSION_SCRIPT` equals the package version and `check_versions()` compares it; the
  doctor line names the features that need Pillow.

- [x] **`docs/COVERAGE.md` is stale and one sentence is false.** `coverage --markdown | diff - docs/COVERAGE.md` → 12
  lines (Maritime lacks MDAT-GoG/ReCAAP, Clouds lacks RainViewer, three rows missing); `coverage.py:111-113` hard-codes
  "official flood warnings are US only … volcano alert levels are US only" while the same table lists MeteoAlarm,
  ECCC, EA, GeoNet, JMA. **Done when:** the paragraph is derived from `sources.json` and `test_consistency` asserts
  `coverage_markdown() == docs/COVERAGE.md`.

- [x] **Version checks miss `runningVersion` and the changelog date.** `scripts/check.py:126` regex covers the log
  strings (`main.qml:205,483`) but not `main.qml:44 runningVersion`, the value the Status page compares with the
  heartbeat; `check.py:133` matches `"## 0.57 "` by trailing space, `test_consistency.py:86` matches `"## 0.57"` — no
  date is enforced (the to-do note believed it was). **Done when:** both fail on a wrong `runningVersion` or an
  undated heading.

- [ ] **The helper is 39 % covered; the newest code has no tests.** *(0.58: 52 %, 198 tests; styles, setup queue, download, watchdog, feed gating, widget writer and garbage-in are covered; still under 40 %: borders 5 %, clouds 8 %, net 12 %, power 11 %, infra 19 %, widget 20 %, cli 21 %, fetch 26 %, live/status/storms/fires 38-39 %)* `coverage report`: `styles.py` 0/258, `borders.py`
  0/340, `cli.py` 0/134, `widget.py` 0/95, clouds 8 %, infra 9 %, power 11 %, setup 38 % (`test_setup.py` tests
  `needed()` only). Riskiest: style apply/reset (`BASE_KEYS`, colour-key completion, `tile_for`, `make_tiles`), the
  `cmd_setup` loop, frame cutting maths, Overpass band/retry, cloud shadow. **Done when:** no helper module under
  40 % and `styles.py`/`setup.py` have tests for apply-then-switch resets and the queue's done/failed/took bookkeeping.

- [x] **Parsers are tested on good bodies only.** 7 of 92 tests are negative paths; only `test_ukmto_odd_records…` and
  `test_http_error…` feed malformed input to a `parse_*`. **Done when:** each `parse_*` has one "garbage in → `[]` plus
  a problem string, no exception" test (truncated JSON, HTML outage page, empty body).

- [x] **Accessibility: nothing is announced and the tiles cannot be reached by keyboard.** *(needs your test with Orca or Tab through the style grid)* `grep Accessible` = 0 in both
  packages; icon-only buttons rely on tooltips (widget `main.qml:671,674,962-966,1093`), `SkyTab.qml:178` has neither
  text nor tooltip; `config.qml:514-526 HealthDot` is colour + hover tooltip; style tiles (`config.qml:1186-1217`) are
  `Rectangle` + `MouseArea`, no `activeFocusOnTab`. No document requires this; it is part of "polished KDE style".
  **Done when:** every icon-only button has `Accessible.name`, `HealthDot` an `Accessible.description` with the state
  word, tiles are `AbstractButton`s focusable by Tab; checked with Orca or `QT_ACCESSIBILITY=1`.

- [x] **The setup "running" lock expires before a long run ends.** `setup.py:46-48` returns `set()` after 3 600 s;
  `running_since` is set once (`:122`) and never refreshed. `main.qml:78-81` then reloads `InfraLayer` with no file
  (self-heals when the run ends); and a second `setup` can start the same job while the first still runs (the 6-hour
  `tried` stamp at `:76` limits this). **Done when:** the state carries the pid and `running()` checks `/proc/<pid>`;
  `running_since` is refreshed per item.

## 3. Later

- [x] **One `write_json_atomic()`.** Bare `write_text(json.dumps(...))` at `space.py:49,225`, `alerts.py:163,201`,
  `volcanoes.py:350,398`, `sky.py:399`, `radar.py:61,312`, `maritime.py:301`, `fetch.py:304,381,418`, `floods.py:195`,
  `warnings.py:271`, `feed.py:96,186,275,369`, `live.py:96`, `power.py:30`, `clouds.py:202`, `fires.py:220`. Readers
  tolerate a torn file and refetch (verified: `space.py:32-36`, `fetch.py:296-299,387-390`); memory files (alert
  history, maritime store, eruptions) lose data if killed mid-write. **Done when:** `grep "write_text(json.dumps"` finds
  nothing outside the helper.
- [x] **`events.json` read-modify-write has no lock** (`common.py:161-162,280-283`; six callers in six processes). The
  window is the in-function load→dump only (milliseconds); damage is one kind's first-seen memory reverting one
  cycle. **Done when:** `fcntl.flock` around it; a two-thread test keeps both kinds.
- [x] **Concurrent downloads of one file.** `common.py:713,717` fixed `.part`, opened `wb`; Status "Update" buttons
  (`StatusPanel.qml:39-47,121-128`) ignore a running `setup`; two wallpaper instances can both launch `setup` in the
  2.5 s window (`main.qml:58`, `setup.py:122`). Same bytes at the same offsets, so the usual outcome is a spurious
  "failed" plus a 6-hour hold, not corruption. **Done when:** `.part` carries the pid and the Update buttons are
  disabled while `setup.json` says running.
- [x] **Frames cache never pruned.** `fetch.py:328-329` one dir per view key, 12 JPEGs each (15–25 MB at 5120 px); grows
  only when the user changes frame, style, width or variant; `GUIDE.md:88` does say "safe to delete" and the Status
  page reports the size (`fetch.py:435-443`). **Done when:** `fetch_frame` keeps the current key (and hi-res) plus the
  newest one.
- [x] **Overpass worst case has no budget** (`infra.py:118-138` 830 s per band, recursive split `:144-155`). Covered by
  the blocker above; separately, **done when** a total budget exists and the Status page shows "last download took"
  (this branch).
- [x] **CI never runs Python 3.9.** `ci.yml:14` 3.12 only vs README/DEPENDENCIES "3.9+". The suite passes on a real
  CPython 3.9.25 and all files byte-compile there, so this is cheap insurance. **Done when:** matrix `["3.9", "3.12"]`.
- [~] **qmllint in CI is advisory and parse-only** *(30 Dec: `scripts/qmlcheck.py` runs Qt's own parser (qmldom) over every file as a hard CI step and a test - parse errors and any property or handler set twice in one object, nested or not; it also found `short`/`long` used as identifiers, reserved words to Qt's parser. Unresolved ids and binding loops still need a Plasma-aware load)* (was `ci.yml` `continue-on-error`, grep for syntax errors);
  `tests/test_qml_sanity.py:16` skips `property` declarations, so a duplicated property inside a nested object passes
  (`scripts/check.py:95-99` does catch root-level ones — verified). Unresolved ids and binding loops ship undetected
  (the six ComboBox loops lived through several releases). **Done when:** a headless QML load in CI, or qmllint with
  the Plasma import paths counted against a baseline, and the sanity test fails on a nested duplicate `property`.
- [x] **Network isolation in tests is opt-in.** `conftest.py:30 no_network` is requested by 15 of 92 tests; a socket
  spy over the whole suite recorded zero connection or DNS attempts, so nothing leaks today. **Done when:** the fixture
  is `autouse` (or `pytest-socket`).
- [x] **Deprecation warnings** (3 097): `passes.py:29`, `fires.py:449,465` `utcfromtimestamp`; `feed.py:386`
  `Image.getdata` (Pillow 14). `pytest -W error::DeprecationWarning` → 7 failures. **Done when:** it passes.
- [x] **Corner notice is unreadable at 1080p by construction.** `main.qml:893` `7.5 * unit`, `unit = max(1,
  width/1920)` (`:840`), opacity 0.7 (`:895`), `#ffd9a0` on `rgba(0,.02,.06,.5)`; "small on purpose" (`:877`); it does
  fade after 90 s. **Done when:** ≥ 10 px at unit 1 and contrast ≥ 4.5:1 on the plate.
- [x] **One text can stay on the desktop.** `main.qml:956-964` first-run "The map picture is missing" is tied to
  `baseA.status`, ignores `HintCorner`, has no timer; it stays on `Image.Error`, and also shows over the flat ocean of
  any Dark/Matrix style while a frame is still being built (`:380-383` `baseA.source` is empty until `frameDir` is
  set). **Done when:** it obeys `HintCorner`, fades at 90 s, and is not shown while a frame build is in progress.
- [x] **"Seasonal maps not downloaded" can show under Classic.** `main.qml:842` uses `cfg.Seasonal && !seasonalOk`;
  `seasonalOk` is cleared at `:385` only when `!classicStyle` and reset only on `Seasonal`/`DataDir` change
  (`:195,:197`), so a user who had maps missing on Seasonal then picks Classic keeps the line for one 90 s window.
  (`Seasonal` alongside `MapStyle=6` is the normal state — `config.qml:1525-1530` makes it a sub-option — so the
  smaller fix is right.) **Done when:** the hint requires `MapStyle === 0`.
- [x] **Scale comes only from `Screen.width / 1920`** (18 sites, e.g. `BorderLayer.qml:24`, `AlertLayer.qml:21`); portrait
  or narrow screens clamp to 1, mixed multi-screen setups get different mark sizes; undocumented (`GUIDE.md` has no
  mention). **Done when:** GUIDE states it, or the unit derives from `Kirigami.Units.gridUnit`.
- [x] **Settings page polling.** `config.qml:922-923` polls `frame-state` every 15 s (2.5 s while building) for as long
  as the page is open; `:900,:911,:960,:883` four helper starts on open. **Done when:** the poll stops after a minute
  idle.
- [ ] **Widget refreshes while collapsed.** *(left as designed: the badge and sounds need it)* widget `main.qml:429` runs `feed` every `RefreshMinutes` regardless of
  `inFront`; this is load-bearing for the unread badge (`:422-424`) and sounds (`:183-184`), so a design note rather
  than a bug. **Done when:** a lighter refresh when collapsed with sounds off and no badge wanted.
- [x] **Air-raid token on the command line.** `AlertLayer.qml:115` `--token '…'` is visible in `/proc/*/cmdline` to other
  local accounts; `alerts.py:236` already reads `LIVEMAP_ALERTS_TOKEN`. **Done when:** the token travels by environment
  and `ps -ef | grep air-alerts` shows none.
- [x] **`--ocean-from` needs numpy but is offered without it.** `StatusPanel.qml:46` adds it when `oceanFrom` starts with
  `/`; `fetch.py:460-464` calls `darken_ocean` (`:42 import numpy`) inside the per-month loop, outside the
  `except ImportError` at `:469-474` → traceback after the first map. **Done when:** refused up front without numpy.
- [x] **Pillow's bomb guard is off process-wide.** `fetch.py:84,286,323,457,469` `MAX_IMAGE_PIXELS = None` while
  `gibs_image` (`:234-235,:193-194`) decodes network bodies up to 300 MB; **GeoIP gunzip is unbounded** (`fetch.py:30-31`,
  a 300 MB gzip can expand to ~300 GB). NASA and db-ip over HTTPS, so theoretical. **Done when:** a numeric pixel
  limit, and the gunzip copy stops past 500 MB.
- [x] **Widget href not escaped.** widget `main.qml:530-531` builds `<a href="…">` from Commons' `descriptionurl` and
  opens it raw; `clean()` strips `<>` but not `"`; `openWeb()` (`:180-181`) with its https check exists. **Done when:**
  the click goes through `openWeb()`.
- [x] **No top-level exception handler in the helper** (`cli.py:174-175`): tracebacks (paths, not values) go to the
  journal, QML gets empty stdout. **Done when:** `main()` emits `{"error": …}` and exits 1.
- [~] **CI hygiene.** *(0.58: permissions, artifact reuse, tag-on-main check, git archive and reproducible tarballs done; SHA pins not done - no GitHub API access from this session to look the SHAs up)* `ci.yml` `check` job has no `permissions:`; actions pinned by major tag (`:13,14,17,47,59`;
  `softprops/action-gh-release@v3` at `:66` under `contents: write`); `sources.yml:22 checkout@v4` (open Dependabot PR);
  a `v*` tag on any branch releases (`:4-6`); the release job re-runs `package.sh` instead of reusing the tested
  artifact; `package.sh:14` copies the working tree (not `git archive`), so a stray file would ship (none does today;
  built tarballs: wallpaper 2.8 MB, widget 173 KB). **Done when:** `permissions: contents: read` on `check`, SHA pins,
  artifact reuse or `SOURCE_DATE_EPOCH` + `--sort=name`, `git archive` in `package.sh`.
- [x] **`sources.yml` treats an empty NWS flood day as a failure** (`:59` "never empty in practice"); probe runs on 3.12
  only. **Done when:** flood is a warning, or two consecutive empty days.
- [ ] **No i18n at all.** `grep i18n|qsTr` = 0 across ~2 900 QML lines; no `Messages.sh`. No document promises
  translations; listed because the Store audience is international. **Done when:** strings are wrapped and a
  `Messages.sh` exists — or the README says the app is English-only.
- [x] **Cosmetic:** *(comment moved; the unreferenced screenshots are left as a record)* `main.xml:18` carries the `MapTone` comment on `SeasonalHires`; 13 unreferenced screenshots in
  `docs/screenshots/` plus `v0.46/`; the age-parsing block is copied five times (`storms.py:96`, `floods.py:91`,
  `fires.py:34,430`) — fixed together with the blocker.

---

## Verified clean (no item)

Config keys: every `main.xml` entry is read and every `cfg_*` alias has an entry. Shell commands from typed input are
single-quoted with `'` stripped or escaped (`CitySearch.qml:23`, `config.qml:847 quoted()`, `AlertLayer.qml:115`,
`FrameWatch.qml:51`, widget `main.qml:1004,180`); Python uses argument lists only (no `shell=True`); the desktop-script
writer whitelists keys (`widget.py:63-74`). HTTPS is enforced centrally and `http://` is rewritten; every `urlopen` has
a timeout and a body cap; no TLS bypass; XML DOCTYPE/ENTITY refused (see the 4 KB item); strings to QML stripped of
`<>` and capped (`common.py:689,707`); "nothing downloaded is code" holds (no exec/eval/import of data; archives read in
memory; Live tab embeds only `youtube-nocookie` ids matched by `[\w-]`, pop-ups to the browser). Caches with bounds:
pictures 14 d, history 90 d, hotspot memory 30 d, `seen.json` 5 000, radar 3 h, alert history 1 d. Per-tick QML work is
gated (pulses, relayout, satellite clocks, texture cache); every large `Image` has `sourceSize`; MultiEffect is masked;
no `5120`/`2160` literals. The package tarballs contain no tests, tools, screenshots or `__pycache__`. The suite
passes on CPython 3.9.25. The frame box rejects dateline-crossing frames; GIBS day choice and GeoIP month fallback are
correct.

## Could not check

- Anything needing a running Plasma: the ListView reset on model reassignment (settled Qt behaviour, not observed),
  whether `P5Support`'s executable engine passes commands through `sh -c` exactly as the quoting analysis assumes,
  texture-cache behaviour at 8× regions, RTL mirroring, HiDPI rendering of `unit`, keyboard traversal order in the
  2 960-line `config.qml`, real binding-loop output (your journal showed 0 after FitCombo — accepted), the two-screen
  `setup` race, `kpackagetool6`/D-Bus paths in `livemap.sh`, the Store update path.
- Anything needing the network: real Overpass/GIBS/FIRMS timings and the actual split of the 41 minutes (the new
  `setup:` journal lines will give it), redirects across hosts (urllib follows them; there is no host allow-list),
  whether a quiet NWS day actually trips `sources.yml`, Open-Meteo's handling of the coordinates, CI run history.
- `maxminddb` on a corrupt file and Pillow on hostile images (C code, not exercised); contrast figures computed from
  the literal colours, not measured on the map; `geo.js` and `BorderLayer.qml` skimmed for timers only; the widget's
  `configGeneral.qml:142` sound-preview quoting not traced.
- The Store listing's current text (the "IIS" typo is from the project note, not the repo).
