# Config Viewer audit

What the Config Viewer tab in `gui_app.py` does with each kind of file the tool
reads or writes. No code was changed for this audit.

## How it was checked

- Read the tab's code: `App._build_viewer_tab` (line 3588), `App._load_viewer_files`
  (line 3684) and `App._on_viewer_select` (line 3706), plus the help text in
  `App._build_help_tab` and the name defaults in `App._on_platform_change`.
- Wrote one small sample of each file kind into a temporary folder and ran the
  real `App._load_viewer_files` and `App._on_viewer_select` against it, with real
  (hidden) Tk widgets and the message boxes recorded instead of shown.
- The converted-output samples were hand-written with the file names the
  converters use (`{base}_address_objects.json`, `{base}_summary.json`,
  `{base}_metadata.json`, `{base}.conf` and so on), not produced by a converter run.

## How the viewer finds files

`_load_viewer_files` lists only files named `{base}_*.json` in the chosen folder,
where `base` is the "JSON Base Name" box (default `ftd_config`). There is no way
to pick a single file. `_on_viewer_select` reads the chosen file as UTF-8,
re-indents it if it parses as JSON, and otherwise shows the raw text.

## Findings, most harmful first

The Status column was added when the fixes were made; each fixed row has a test in `tests/test_gui_config_viewer.py`. Line numbers are those at the time of the audit.

| # | File kind | Result | Function and line | Suggested fix | Status |
|---|-----------|--------|-------------------|---------------|--------|
| 1 | Converted output for a FortiGate target (`fg_config.conf`, written by the Palo Alto → FortiGate and FTD → FortiGate conversions) | **Fails to open.** Base `fg_config` lists nothing and shows "No files matching 'fg_config_*.json'". The whole tab is useless for these two conversions; the help text admits it ("FortiGate .conf output … is not displayed here"). The display code itself would show the text fine. | `_load_viewer_files`, line 3693 (pattern); help text in `_build_help_tab`, lines 4418–4420 | **Fix 1.** In `_load_viewer_files`, also list `{base}.conf` next to `{base}_*.json`, and update the help sentence. | **Fixed.** `{base}.conf` is listed next to `{base}_*.json`; help text corrected. |
| 2 | Source inputs: FortiGate YAML, Palo Alto XML, Cisco ASA text | **Fails to open.** None can be listed: the pattern demands a `.json` ending and a `{base}_` prefix. Bases `fortigate`, `panos` and `asa` each gave "No Files" for `fortigate.yaml`, `panos.xml` and `asa.txt`. A user cannot check the file they are about to convert. | `_load_viewer_files`, line 3693; no file picker in `_build_viewer_tab`, lines 3596–3613 | **Fix 2.** Add an "Open File…" button in `_build_viewer_tab` that asks for one file of any type and shows it through the same display code (split the read-and-show part of `_on_viewer_select` into a helper taking a path). | **Fixed.** New "Open File..." button shows any single text file. A file that is not text gets a plain "cannot be shown here" message. |
| 3 | FTD JSON export (the file given to the FTD → FortiGate conversion) | **Opens only by luck.** Shown correctly (re-indented) once listed, but it is listed only if its name happens to fit `{base}_*.json`: `ftd_export.json` appeared with base `ftd`, never with the default `ftd_config`. A name with no underscore (`export.json`) cannot be listed at all. | `_load_viewer_files`, line 3693 | Covered by **Fix 2**. | **Fixed** by the same "Open File..." button. |
| 4 | Any listed file that is not valid UTF-8 (for example a converted JSON or export re-saved by an editor in a Windows code page, or UTF-16) | **Fails with an unhandled error.** `UnicodeDecodeError` is raised out of the click handler because only `OSError` is caught. The right pane keeps showing the previously selected file under the newly highlighted name, so the user reads the wrong file's contents. | `_on_viewer_select`, lines 3717–3718 (read) and 3725 (`except OSError`) | **Fix 3.** In `_on_viewer_select`, read with `encoding="utf-8-sig"` and on `UnicodeDecodeError` retry with `errors="replace"`, so the file always displays. The same change makes files that start with a byte-order mark parse as JSON (today they are shown raw, on one line, with a stray leading character). | **Fixed.** Byte-order marks are dropped, UTF-16 is decoded, other non-UTF-8 bytes show as replacement characters; the pane always changes to the selected file. |
| 5 | Converted JSON for a PAN-OS target (`pa_config_*.json`), and any conversion saved under a custom name or folder | **Opens and shows sensibly, but only after retyping.** All `pa_config_*.json` samples listed and displayed correctly with base `pa_config`. However the viewer's base stays `ftd_config` and its folder stays the app folder whatever source/target pair, output name or output folder is set on the Convert tab: `_on_platform_change` updates the Convert and Import names but never `viewer_base_var`. A PAN-OS user clicking Load Files first gets "No files matching 'ftd_config_*.json'". | `_on_platform_change`, lines 1762–1771, 1820–1837, 1856–1863 (no viewer update); `_build_viewer_tab`, lines 3597 and 3606 (fixed defaults) | **Fix 4.** In `_on_platform_change`, set `viewer_base_var` alongside `imp_base_var` when it still holds a default name; and when a conversion starts in `_run_convert`, copy the output folder and name to `viewer_dir_var` / `viewer_base_var`. | **Fixed.** The viewer's base name follows the chosen target while it holds a default name, and starting a conversion copies the Convert tab's output folder and name to the viewer. |
| 6 | Converted JSON with a base name containing `[`, `]`, `*` or `?` (for example `site[1]_address_objects.json`) | **Fails to open.** The base is used as a search pattern, not as plain text: base `site[1]` listed nothing although the file exists. The reverse also holds: base `*` lists every `*_*.json` in the folder. | `_load_viewer_files`, line 3693 | **Fix 5.** Wrap the base in `glob.escape()` when building the pattern in `_load_viewer_files`. | **Fixed.** Base name and folder are matched as plain text. |
| 7 | Converted JSON containing non-English characters in names or descriptions | **Opens, shown poorly.** `büro-netz` is displayed as `b\u00fcro-netz` because the re-indent step escapes everything outside ASCII; searching for `büro` then finds nothing. | `_on_viewer_select`, line 3722 (`json.dumps(data, indent=2)`) | One-word change (`ensure_ascii=False`); fold into **Fix 3** since it touches the same lines. | **Fixed.** Re-indented JSON keeps non-English characters as written. |
| 8 | Very large converted JSON or FTD export (10 MB of text, 420,000 lines after re-indenting) | **Opens, with a short freeze.** About 0.7–1.2 s on the test machine during which the window does not respond; no failure. | `_on_viewer_select`, lines 3721–3730 | None needed now. | **Left.** No failure, and the audit asked for no change; a sub-second freeze on a 10 MB file does not justify background loading. |
| 9 | Converted JSON for an FTD target (`ftd_config_*.json`, including `_summary.json` and `_metadata.json`; `_failed_imports.json` uses the same naming) | **Opens and shows sensibly.** Listed with the default base; compact (non-pretty) output is re-indented, pretty output is unchanged. An empty base falls back to `ftd_config`; a missing folder gives a clear "Invalid Directory" message. | `_load_viewer_files`, lines 3687–3704; `_on_viewer_select`, lines 3716–3731 | None. | **Left.** Already worked; a test now pins the behaviour. |

## The five fixes, in order

1. **Show FortiGate `.conf` output** — list `{base}.conf` in `_load_viewer_files`; correct the help sentence in `_build_help_tab`.
2. **Open any single file** — "Open File…" button in `_build_viewer_tab`; makes FortiGate YAML, Palo Alto XML, Cisco ASA text and FTD JSON exports viewable.
3. **Never fail on a file's encoding** — tolerant read in `_on_viewer_select` (byte-order mark, non-UTF-8 bytes), and keep non-English characters readable in the re-indented JSON.
4. **Follow the Convert tab** — keep the viewer's base name and folder in step with the chosen target and the last conversion (`_on_platform_change`, `_run_convert`).
5. **Treat the base name as plain text** — `glob.escape()` in `_load_viewer_files`.

## Smaller things seen, not worth a job of their own

Neither is a row of the table; both were fixed afterwards.

- `_load_viewer_files` cleared the file list but not the right pane, so after
  loading a different base the old file's contents stayed on screen until a file
  was clicked. **Fixed:** Load Files now empties the right pane and its search.
- The box label said "JSON Base Name" although it also matches `.conf` output.
  **Fixed:** the box is labelled "Base Name".
