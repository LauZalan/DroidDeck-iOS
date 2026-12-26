# Windows build and Darkest Dungeon benchmark

No additional runtime optimizations are part of this work. The previous CEF patch
has **not** been built or deployed. USB access is configured locally in `.phone`
and `.phone-app`; device/app identifiers and logs stay in ignored local files.
The existing Python installation supplies pymobiledevice3 11.84.0 through a
workspace venv with system packages. No packages were downloaded.

## Build preparation

```powershell
python tools/prepare_iphone13.py --build
```

This creates `build/iphone13-test/<UTC>/runtime.patch`, a CEF source snapshot and
`manifest.json` with source hashes, revision, expected Wine pack and blockers.
It reuses `build.sh code` when its prerequisites are present. It does not fetch
dependencies. On this machine LLVM, an iPhoneOS SDK and MangoHud/SDL source caches
are missing, so **no patched dylib or IPA has been produced**.

Supply LLVM (`clang`, `llvm-nm`, `ld64.lld`; override via `--llvm <bin-directory>`),
one complete iPhoneOS SDK at `src/sdks/<name>.sdk`, and the exact cached source
versions listed by preflight. Existing build caches can be copied into this
workspace. The normal `build.sh` can fetch those open-source dependencies when
network use is allowed. The SDK must come from a legitimate local developer setup.
No Rust or Wine rebuild is needed for the development-code path. The repository's
GitHub workflow uses macOS; it has not been dispatched under the local-only constraint.

On success the packet also contains `runtime.zip` and hashes of its two dylibs.
Deploy to the existing signed app with the existing development override:

```powershell
.\venv\Scripts\python.exe tools/push_tree.py (Get-Content .phone-app).Trim() build/iphone13-test/<UTC>/runtime.zip - Documents/dev
& 'C:\Program Files\Git\bin\bash.exe' dev.sh run 1
```

Verify both `Documents/dev` binaries against the packet and preserve its manifest
with the results. Deployment is pending. The installed Wine version differs from
`app/windows-pack.json`; keep the installed Wine pack for every comparison and
record it. A binary from the installed app is not assumed to match this Git revision.

## Fixed experiment

Use the same DroidDeck binaries, Wine/Proton, **same** `_windows/win64/Darkest.exe`,
`-skipvalidation`, game-root working directory, resolution, DLC/mod settings and
campaign fixture in both modes. Actual device paths and version are recorded in
`logs/benchmark-dd/config.json`; the prepared standalone request is
`logs/benchmark-dd/request/windows.txt`. No swap/CEF flags are changed.

Standalone uses the existing `Documents/windows.txt` path and `windows-test`
prefix, with no Steam client. First confirm the identical campaign is available;
otherwise archive the compatibility result, copy a save fixture into the test
prefix after identifying the game's actual save path, and rerun. Do not edit the
Steam save. A missing campaign or Steam API failure makes a loading comparison
inconclusive. `_windowsnosteam` would be a different executable and must be a
separately labeled experiment.

Standalone does not supply Steam Input's per-game mappings. Native touch/controller
input was subsequently restored with `MADEIRA_INPUT_FOREGROUND=1`; `tools/win.sh`
now supplies that default, with an explicit caller override preserved. See
`dd-input-swap-results.md` for the verified fix and measurement limitations.

1. Prepare each prefix and warm shader caches outside measurement. Snapshot/hash
   the campaign fixture and game options; restore only the disposable fixture
   between trials. Keep the phone foreground, same brightness/controller/network
   state, with downloads stopped and a consistent cooling pause between runs.
2. Restart DroidDeck for each trial. Steam mode: remove `Documents/windows.txt`,
   start through `dev.sh run 1`, let the library idle 60 seconds, launch the game.
   Standalone: push the prepared request, then `dev.sh run 1`; the game starts
   automatically. Keep both modes' same code/Wine overrides.
3. Start the sampler once DroidDeck is running, before the gameplay load:

   ```powershell
   .\venv\Scripts\python.exe tools/capture_memory.py logs/benchmark-dd/steam-A1 --mode steam --label <binary-manifest-hash> --seconds 300
   ```

   Use a new run directory and `--mode standalone` for the other mode. The helper
   uses the existing pymobiledevice3 Sysmontap factory at 1 Hz, records only this
   PID, and never restarts it. Its JSONL includes UTC timestamps, footprint,
   compression, writes, CPU, threads and page-ins. Counter decreases invalidate
   write deltas. A stopped/crashed capture is archived, not replaced with zeros.
   For USB-driven actions use `--control` and append tap/shot JSON commands to the
   run's `commands.jsonl`; events go to `events.jsonl`. This shares one tunnel
   with sampling. Allow screen transitions to settle before selecting another control.
4. At the game menu wait 30 seconds; load the **same first campaign slot**. Record
   UTC times for menu-ready, clicking Load, and crash/load-complete, plus outcome.
   Follow success with 60 seconds at the same in-game scene. Create the run's
   `stop` file to finish early. Preserve phase times in `events.txt`.
5. Before another launch, pull `Documents/probe.log`, `madeira-log.txt`, and, for
   Steam, `cef.log` into the run directory with `tools/pull.py`. Retain the newest
   crash/Jetsam report separately. Use the same sampling in both modes. Six paired
   warm trials in order A/B, B/A, A/B reduce order effects; report every failure.
6. Summarize whole captures or matching menu/load phases:

   ```powershell
   python tools/benchmark_memory.py logs/benchmark-dd/steam-A1
   python tools/benchmark_memory.py logs/benchmark-dd/steam-A1 --from-utc <load-click-ISO-time> --to-utc <phase-end-ISO-time>
   ```

   Compare phase peak footprint/compression, write delta/time, load duration and
   success. Interrupted trials use the last observed sample time, not an assumed
   full duration. Failed and successful runs have different exposure times.
   Sampled peaks can miss subsecond spikes. GPU allocation overlaps footprint;
   swap-backed allocation totals are not disk writes. Instruments counters are
   per-process accounting, not measurements of physical flash wear.

After standalone testing, remove **only** `Documents/windows.txt` with
`tools/rm.py Documents/windows.txt` (or `bash tools/win.sh off`). Leave the game,
Steam prefix, installed Wine and personal saves intact. Further optimization
requires these measurements; the first runs on the installed build are pilots,
not evidence of savings from the unbuilt patch.

## Steam under a game

Three seconds after a game covers Steam, `cover` in `app/CefHost.m` hides Steam's
pages from Chromium, drops their pictures, and asks Chromium to collect garbage
and give memory back. The page that runs Steam's scripts is left alone. Steam's
buttons, a message or a menu bring the pages back. `probe.log` has `cover:` lines
with the footprint before and 5 s after, and whether Chromium took both requests.
The game loads meanwhile, so that pair is not the saving by itself. To compare,
run the same game twice, once with an empty `Documents/steamstays.txt`, which
leaves Steam as it was. The savings have not been measured yet.

Check on the phone: Steam's menu and quick menu (touch and a real controller,
also after more than 5 minutes of play), an achievement or friend message over
the game, Steam's keyboard, leaving the game, and starting a second game.

## Installed-build pilot evidence (2026-12-26)

| Capture | Samples / span | Sampled peak footprint | Counter write delta | Outcome |
|---|---|---|---|---|
| Steam `steam-03` | 24 / 24.001 s | 2298.27 MiB | 1,786,052,608 bytes | Owner reports loading crash; target then disappeared. |
| Standalone `standalone-01` | 91 / 93.994 s | 655.97 MiB | 189,546,496 bytes | First-run dialog; controller/direct taps ineffective, campaign not loaded. USB disconnection ended capture. |

These are different phases and durations, with first-prefix setup in standalone;
they do **not** establish the Steam overhead during equivalent gameplay loading.
Raw data, hashes, local paths and outcomes are in `logs/benchmark-dd/`. Earlier
Steam pilot logs sampled 2259 MiB in Madeira while 10-second app telemetry saw
only 1625 MiB, supporting the use of the 1 Hz host-side capture. All of these
measurements are from installed 0.3.13 (103), not the patched source.
After USB reconnection, logs were pulled and the matching `Documents/windows.txt`
request was removed; its absence was verified. Normal Steam launching is restored.
