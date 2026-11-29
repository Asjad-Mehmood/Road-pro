# RoadPro – full audit, fixes and upgrade process

*29 Nov 2026 · covers every file in this repository at release v3.6.3*

## 1. What was read

| Part | Files | Size |
|---|---|---|
| AutoCAD plugin | `plugin/RoadPro.bundle/Contents/RoadPro.lsp`, `PackageContents.xml`, `RP_PAVER.pat` | 9,216 lines, 459 functions, 23 commands (+ short names) |
| RoadPro Hub (C#) | `hub/src/RoadPro.Hub.Core/*` (logic), `hub/src/RoadPro.Hub/*` (WPF window, prompt, updater, registry) | ~2,000 lines |
| Unit tests | `hub/tests/RoadPro.Hub.Core.Tests/*` | 39 tests |
| Setup | `installer/RoadProHub.iss`, EULA, third-party notices, wizard art | |
| Build | `.github/workflows/build.yml` | build, smoke test, setup, real update test, release |
| Docs / web | `docs/*`, `website/roadpro-download-section.html`, `README.md` | |

The plugin was read section by section (settings, dialog, geometry helpers,
edges and barricades, signs, chainage, curve and straight labels, report and
CSV, main builder, cross sections, lane widening, tapers, junctions, markings,
corridor, alignment checks, Civil 3D and LandXML, radius edit and rebuild,
single line, corner wrapping, Saudi standard, roundabouts, pavement, operation
log and replay, live update, install / menu / help, Hub notice). A parser was
also run over the whole file to check every bracket, every function call and
every variable (see section 4).

**Overall:** the code is careful. Brackets balance, no function is defined
twice, no variable leaks out of a function (every `setq` is a declared local
or a `*rp:...*` global), every dialog and reactor callback exists, and almost
every risky ActiveX call is wrapped in `vl-catch-all-apply`. The Hub stages
every install, checks every byte, keeps backups and refuses tampered updates,
and CI tests a real update from this version to the next one.

## 2. Problems found and fixed (this change)

### AutoCAD plugin → v3.6.2

| # | Problem | Effect | Fix |
|---|---|---|---|
| P1 | `rp:wbar-remove` (used by RDW lane widening, RDT taper and the junction auxiliary lane) selected **every** barricade / cone / kerb unit in the drawing and deleted those lying beyond the edge on that side, with no upper distance limit and no check of which road they belong to. | A parallel road, service road or junction branch on the same side, within the chainage range, **lost its barricades**. On a taper the range runs to the road end. | Only units listed in this road's `ROADPRO_ALL` are removed. Roads built before v3.4 (no list): only units up to 6 m beyond the edge. Bounding-box errors no longer stop the command. |
| P2 | `*rp:live-run*`, `*rp:replay*` and `*rp:presetcl*` were not reset when a run failed half way. | After a failed live update the next RDB skipped its question. A stale `*rp:presetcl*` made **RDP build on an old line without asking for a centre line**. | Cleared at the start of every command and in the error handler (`*rp:unitfill*` too). |
| P3 | RDHUB looked for the Hub only in `%LOCALAPPDATA%\Programs\RoadPro Hub`, and without a Hub it opened GitHub. | Not found if the setup folder was changed; GitHub link against the "no GitHub links" rule from 3.6.2. | Reads the setup's install folder from the registry first; opens `surveyxdigital.com/roadpro`. |
| P4 | The CSV report changed `"` to `'` in every value. | Names and descriptions were changed in Excel. | Standard CSV quoting (`"` → `""`). |
| P5 | LandXML import joined the file line by line (`strcat` in a loop). | Very slow on large files: the time grows with the square of the size. | Lines collected, joined once. |
| P6 | ROADPRORESET reset ~250 settings with no question. | A typo wipes every saved setting. | Asks Yes / No (default No). |
| P7 | Header and RDHELP said "run Install_RoadPro.bat". | That file no longer exists. | They now name RoadPro_Setup.exe. |
| P8 | Dead code: `rp:jbar-remove`, `rp:aadd`, `rp:ver-newer`, `rp:ver-list` were never called. | Confusing to maintain. | Removed. |
| P9 | COPY of a road centre line (or copy-paste into another drawing) also copies its `ROADPRO_*` data: the list of the **original** road's object handles, its junction links and its operation log. | RDB, RDC, RDER or a live edit of the copy **erased the original road's objects**. Pasted into another drawing, the handles point to **unrelated objects**, which were erased. | Every build stores `ROADPRO_OWNER` (the centre line's own handle). A line whose owner differs is a copy: it keeps only its settings and becomes a road of its own. Roads built before: a copy is found by sharing the first object with an older centre line. Every road pick (`rp:road-sel`), rebuild and live update checks this. |
| P10 | RDP with "Select existing" on a line that is already a road centre line built a second road on it (two roads' data on one line). With "keep the original line" the copy carried the old road's data. | Mixed-up roads; a later rebuild deletes both. | Refused with a message; the kept copy is cleaned first (`rp:strip-road`). |
| P11 | `rp:rebuild-one` reported success whenever `rp:run` did not raise an error. `rp:run` also stops quietly (invalid corridor settings, radius too small). | Old road erased, nothing drawn, and the message said "Road rebuilt". | Success is checked (`ROADPRO_OPSV` set by the build); otherwise "type U to get the old road back". |
| P12 | `rp:lx-date` built the LandXML time from `(rtos CDATE 2 6)`, which follows DIMZIN. | With DIMZIN 8 (acadiso), 14:30:00 became `"14:30:"`: an invalid LandXML time. | `edtime` formats the date and time. |
| P13 | `rtos` output followed each drawing's DIMZIN (0 in acad.dwt, 8 in acadiso.dwt, 4 drops the leading zero). | Reports, labels and tables looked different from drawing to drawing (`.5`, `150.000`, `150`). | DIMZIN is set to 8 while a RoadPro command runs and restored after. |
| P14 | `rp:start` saved `*error*` even when it was already RoadPro's handler. | After a run that did not finish, the user's own `*error*` was lost for the session. | Saved only when it is not RoadPro's. |
| P15 | xdata strings are limited to 255 characters; `rp:xput` did not check. | A long road name made `entmod` fail silently: the road had no data. | Values are cut to 255 characters. |
| P16 | `rp:csv` failed on a cell that was a number or nil, with the file left open. | Half-written CSV, file locked until AutoCAD closes. | Every cell is turned into text first. |
| P17 | RDUNINSTALL removed the folder from the support path only when it came first, and left it in TRUSTEDPATHS. | RoadPro still trusted / on the path after uninstall. | `rp:path-remove` takes it out anywhere, from both lists. |
| P18 | LandXML import: a file without `</Alignment>` stopped with an error; names kept `&amp;`. | Error instead of a message; wrong road names. | Message for the damaged file; names unescaped. |

### RoadPro Hub

| # | Problem | Fix |
|---|---|---|
| H1 | **Restore previous version** deleted the backup *before* moving the copy into place; if that move failed, the catch block also deleted the copy. **The backup was lost.** | The copy is checked byte for byte, the current plugin is put back if the move fails, and the backup is deleted only after success. A test asserts the backup bookkeeping. |
| H2 | Two Hubs could run at once (start-up check + Start menu), and both could start an update. | A per-user mutex. A second start brings the open window to the front. |
| H3 | Errors on background threads were not logged. | `AppDomain.UnhandledException` and `TaskScheduler.UnobservedTaskException` now go to the log. |

### Repository and build

| # | Problem | Fix |
|---|---|---|
| R1 | `version.txt` said 3.6.2 while v3.6.3 was already released, so every pull request and main build was labelled 3.6.2 and the CI update test ran from the wrong version. | 3.6.3; the release process (section 5) now includes this step. |
| R2 | `RoadPro.Hub.csproj` / `app.manifest` still said 3.6.2. | 3.6.3. These only matter for local Visual Studio builds; CI sets the version. |
| R3 | The EULA, README licence and website snippet still named exceltokml.com as the copyright holder. | SurveyX Digital. |
| R4 | Nothing checked the 9,000-line plugin before release; AutoCAD cannot run in CI. | `tools/check_lisp.py`, run by CI on every push (section 4). |

## 3. Found, not changed (decide later)

| # | Item | Why it is left | Suggested action |
|---|---|---|---|
| L1 | `rp:with-settings` swaps settings by writing to the registry (`setenv`) and back. A crash of AutoCAD in the middle leaves the snapshot values as the user's defaults. | Rare. Changing it touches every replay. | Keep the settings in memory (an alist that `rp:val` reads first) – plugin v3.7. |
| L2 | A rebuild (RDB / live update) deletes and redraws the whole road. A plain MOVE of a big road with many junctions takes seconds. | Correct, only slow. | For a rigid move or rotation (already detected by `rp:rigid`), transform the road objects instead of rebuilding. |
| L3 | `rp:road-objects` uses `member` on lists of thousands of handles (quadratic). | Fine up to a few km of road. | Sort the handles once, or keep them in a dictionary. |
| L4 | Plan markings and barricades are one hatch + one outline per unit or dash: a 5 km road makes tens of thousands of objects. | By design (each unit can be counted and coloured). | Optional "light drawing" mode: one hatch per run. |
| L5 | `update.json` has a `minimumHub` field that nothing reads. | The setup always replaces the whole Hub, so it is not needed now. | Remove it or enforce it when the format changes. |
| L6 | Not signed: Windows SmartScreen warns on the setup ("More info → Run anyway"). | Needs a code-signing certificate (cost). | Sign the setup and RoadProHub.exe in CI with an Azure Trusted Signing / OV certificate stored as a GitHub secret. |
| L7 | 23 functions declare locals they never use. | Harmless. | Clean them up when those functions are next edited. |
| L8 | Civil 3D alignment import is marked "NOT verified in Civil 3D". | Needs a Civil 3D test. | Test on Civil 3D 2025 / 2026 and note the result in the test report. |
| L9 | Roadmap phase 3 (code protection / licence) is not done: the `.lsp` ships as plain source. | Decided as optional. | If wanted: compile to `.fas`/`.vlx` (needs AutoCAD's VLISP, so done once by hand per release). |

## 4. The plugin check (`tools/check_lisp.py`)

```
python3 tools/check_lisp.py plugin/RoadPro.bundle/Contents/RoadPro.lsp
```

It needs only Python, and it fails the build when:

1. a bracket or string is not closed;
2. a function is defined twice (the second one silently wins in AutoLISP);
3. a called function does not exist (a typo such as `rp:offtp`);
4. a `setq` inside a function sets a variable that is not declared local
   and is not a `*rp:...*` global (the classic AutoLISP leak between commands);
5. a dialog `action_tile` or a reactor names a function that does not exist;
6. a list starts with a number but is not quoted.

Run it before every commit that touches `RoadPro.lsp`. CI runs it on every push.

## 5. Processes

### 5.1 Version numbers

| Number | Where | Who changes it |
|---|---|---|
| **Release** (setup + RoadPro Hub), e.g. 3.7.0 | The release tag `v3.7.0`. `version.txt` holds the last released number for non-release builds. | The tag sets it. After publishing, update `version.txt` (step 7 below). |
| **AutoCAD plugin**, e.g. 3.6.2 | `PackageContents.xml` (AppVersion, FriendlyVersion, ComponentEntry Version), `(setq *rp:ver* "...")`, the dialog title and the header in `RoadPro.lsp` | Bump it whenever `RoadPro.lsp` changes. CI fails if the places disagree. |

The Hub updates the plugin only when the plugin number goes up, so **a plugin
change without a plugin version bump never reaches users who already have it.**

### 5.2 Making a change (plugin)

1. Branch from `main`.
2. Edit `RoadPro.lsp`. New settings go in the matching `*rp:...defaults*` list
   (they are remembered automatically). Anything new drawn on a road must be
   created between `rp:start` and `rp:track`, so that rebuilds and live update
   replace it.
3. Ending an operation that changes a road (like RDW / RDT / RDJ)? Call
   `rp:ops-add` so that rebuilds replay it.
4. Run `python3 tools/check_lisp.py`.
5. Test in AutoCAD (APPLOAD the file from the branch), at least:
   - RDP on a polyline with two bends, in metres and in millimetres;
   - RDW, RDT, RDJ, RDRB on it, then a grip edit (live update) and RDB;
   - RDR (report + CSV opens in Excel) and RDX;
   - U (one undo step removes the last command).
6. Bump the plugin version (5.1) and add a "NEXT RELEASE" entry to
   `docs/RoadPro_WhatsNew.txt`.
7. Open a pull request; CI must be green. It builds the setup, installs it,
   updates to a test next version, refuses a tampered update, and uninstalls.

### 5.3 Making a change (Hub)

1. Logic goes in `RoadPro.Hub.Core` (it is tested, and builds on any OS);
   the window code in `RoadPro.Hub` stays thin.
2. Add or update a test in `hub/tests` and run
   `dotnet test hub/tests/RoadPro.Hub.Core.Tests` (on Windows, or anywhere with .NET 8).
3. Keep the rules: per-user only (no administrator), never change the setup's
   `AppId`, downloads only from the trusted hosts, size + SHA-256 always checked.

### 5.4 Releasing

1. Merge the pull requests for the release into `main`; CI green.
2. In `docs/RoadPro_WhatsNew.txt`, rename "NEXT RELEASE" to
   "WHAT IS NEW IN 3.7.0" and set the header lines (release, plugin, date).
   These notes are copied into the GitHub release.
3. Download the `RoadPro_Setup_v...` artifact of the `main` run and install it
   on a clean PC or VM once (optional, recommended for bigger releases).
4. On github.com: **Releases → Draft a new release → tag `v3.7.0` → Publish.**
5. CI builds the setup with that version, writes `update.json`, and attaches
   `RoadPro_Setup.exe`, `RoadPro_Setup_v3.7.0.exe` and `update.json`.
6. Check that the release has these 3 files, and that
   `https://github.com/Asjad-Mehmood/Road-pro/releases/latest/download/update.json`
   shows the new version.
7. Set `version.txt` to `3.7.0` (and the csproj / app.manifest version) in a
   small pull request, so later builds are labelled correctly.
8. Website: the download section reads the newest release by itself; update
   the "what's new" text on the RoadPro page if needed.

### 5.5 How an update reaches a user

1. RoadPro Hub checks `update.json` when it opens, and at Windows start (at
   most once every 20 hours, if the option is on).
2. A newer version: the Hub shows it, and writes
   `%LOCALAPPDATA%\RoadPro Hub\update-available.txt`; AutoCAD then shows
   "RoadPro update x is available – type RDHUB" once per session.
3. **Update**: the Hub downloads the setup from GitHub only, checks size and
   SHA-256, and runs it silently. The setup closes the Hub, installs it, and
   reopens it with `/updated`; the Hub then updates the plugin if its number
   went up and keeps the old plugin as a backup (3 are kept).
4. The new plugin loads the next time AutoCAD starts.
5. **Going back**: Hub → Restore previous version.

## 6. Suggested upgrade plan

| Step | What | Size |
|---|---|---|
| 1 | **Release 3.7.0** with these fixes and the v3.7 features (plugin v3.7). | Publish only |
| 2 | Code-sign the setup and the Hub (L6): removes the SmartScreen warning, the biggest install blocker. | Certificate + CI step |
| 3 | Faster rebuilds: rigid move without rebuild (L2), settings in memory (L1). | Plugin v3.7 |
| 4 | "Light drawing" option for long roads (L4). | Plugin v3.7 |
| 5 | Civil 3D verification and test report update (L8). | Test |
| 6 | Profiles and levels (vertical alignment, chainage levels in the cross sections): the largest missing feature for road design. | Plugin v4 |
| 7 | Code protection / licence (L9), only if needed. | Decision |
