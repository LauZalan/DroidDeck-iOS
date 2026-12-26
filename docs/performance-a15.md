# iPhone 13 memory / performance audit

Local source baseline: `47edbd0`, initially clean. Target reported by owner:
A15, 4 GB RAM, iOS 27.2.1; Darkest Dungeon and Stoneshard fail during gameplay loading.
Reported footprint: about 1.95 GB. Reported cumulative writes: 17.18 GB / 48 min
(0.358 GB/min, about 6 MB/s, using decimal units). These are owner observations,
not measurements reproduced here. Cumulative writes are not simultaneous disk
occupancy and do not by themselves identify swap or physical flash writes.

This checkout has no `.phone`, `.phone-app`, `venv`, captured logs, or iOS SDK / compiler.
Device baselines, build validation and standalone runs are therefore pending.
The upstream Madeira source is also absent; its swap implementation cannot be
fully audited from this checkout's wrapper and patch script.

## Architecture and ranked opportunities

Expected impacts below are estimates, not measured savings. Priority includes risk.

| Rank | Finding / source | Expected impact | Difficulty / next action |
|---|---|---|---|
| 1 | `app/CefHost.m`: `my_before_close` detached pages but retained their CF-owned layers, software contents and Metal layers permanently. | Definite resource retention per closed browser. Each 1280x800 BGRA surface is 3.91 MiB; multiple drawable surfaces can remain per Metal layer. Actual reclaimed footprint depends on allocation and system caching. | Low; implemented below. Helps browser churn, not necessarily first-load peaks. |
| 2 | `app/CefHost.m`: browsers run at 60 fps; Steam/Chromium remain in the same process during games. Existing `was_hidden` forwarding handles Steam's own visibility changes, but game composition does not explicitly throttle browser rendering here. | Potentially large CPU/GPU bandwidth reduction; browser heaps could be a major part of the footprint. Amount unknown until standalone comparison. | Medium; use existing `cefargs.txt` for individual flag trials, then consider visibility/frame-rate changes tied to composition. Keep Steam Input, login, downloads, cloud and overlay usable; hiding is not browser destruction or heap reclamation. |
| 3 | `wine/Windows.m::swap_file`: broad coverage, minimum 1024 KB, capacity up to 4096 MB with 1 GB disk reserve. `wine/changes.py` unlinks the opened backing file. | Potentially largest write-rate lever, but attribution is unproven. Capacity is not a write-rate limit; unlink does not stop backing-file I/O. Less coverage can increase footprint and loading failures. | Medium/high; isolate first, inspect Madeira's pinned allocator and swap counters before changing defaults. `NO_SWAP_FILE=1` is an existing diagnostic only. |
| 4 | `wine/Gamescope.m`: filter path caches up to four input textures plus scaling/gamma intermediates and output drawables. CEF separately copies IOSurfaces into its own drawable layers. | Several to tens of MiB, resolution dependent. Four 1280x720 BGRA cached inputs alone are 14.06 MiB. Lower rendering resolution also reduces game buffers and bandwidth. | Low/medium; compare unfiltered output and existing per-game resolution settings, then trial a smaller texture cache or drawable count separately. Preserve the CEF copy: Chromium owns the source after the paint callback returns. |
| 5 | `app/App.m::tell_memory`: full VM-region and thread walk every 10 seconds, dispatched to a concurrent queue; `CefHost.m` requests INFO logging. `app/Leaks.m` is opt-in. | Likely modest CPU/I/O savings, potentially more when many mappings exist. Leak tracker adds about 24 MiB plus a similarly sized reporting copy and stack-capture overhead. Log contribution to writes is unknown. | Low; keep diagnostic files off for baseline. Profile before gating deep scans or reducing log verbosity; retain cheap footprint telemetry. |
| 6 | `wine/Windows.m`, `wine/changes.py`, `wine/Session.m`: FEX/Wine already have substantial memory controls and cleanup. | High theoretical impact, but easy to regress compatibility or JIT safety. | High; inspect measurements before further changes. Existing defaults include 512 MiB JIT pool on 4 GB devices, reusable pages, no x64 image copy, 4 MiB DXMT rings, bounded upload staging, throttled census and disabled probes. |
| 7 | `app/MacFiles.m::found`: failed exact-case lookups repeatedly enumerate path components. | Workload-dependent loading CPU/I/O improvement. | Medium; only add a bounded cache with invalidation after profiling demonstrates this path is hot. |

Steam and games share one address space; there is no separate CEF process to kill
without losing functionality. Steam preloads libraries (`ValveLoad.m`). Its two
16 GB address reservations and Wine's 32-bit windows are virtual address space,
not equivalent resident allocations. The 512 MiB JIT reservation is also not a
constant 512 MiB footprint: unused pages are marked reusable. Do not remove JIT
approval/reuse handling or its documented `MADV_ZERO` restriction speculatively.

`Session.m` already tracks game heap, mappings, descriptors, audio and Metal objects,
restores globals, and refuses reuse after incomplete thread teardown. The initial
global snapshot persists intentionally (size logged). `GameWindow.m` destroys the
game window and display link at exit. Use their cleanup logs and repeated runs to
distinguish live loading peaks from accumulation; reserved addresses alone are not leaks.

## Baseline and standalone isolation procedure

Use the existing phone setup from README. Measure the unmodified baseline build
first, then the patched build, on the same device, game build, save, resolution,
Proton version and options. Restart the app for every run. Warm prefix creation
and shader caches separately; keep downloads/updates and diagnostic sampling out
of timed runs. Preserve logs before another launch rotates/truncates them.

1. Record Steam idle for 60 seconds, then reproduce each game's same gameplay
   load three times. Record idle and peak footprint, graphics allocation, compressed
   memory, load time/outcome and start/end cumulative-write readings from the
   same device diagnostic that produced the owner's original reading.
2. Run the same executable without Steam via `tools/win.sh` (Git Bash):

   ```sh
   bash tools/win.sh 180 'Z:\<absolute phone path>\Game.exe' '<same arguments>' 'Z:\<absolute phone game folder>'
   ```

   This writes `Documents/windows.txt`: executable, arguments, working directory,
   then one `NAME=value` per line. Use the actual installed phone path, not a PC
   path; `Z:` maps the phone filesystem. `game_test()` returns before Steam or CEF
   load. It uses `Documents/windows-test`, a separate Proton prefix, and passes
   no Steam client. Prepare equivalent dependencies/settings and a copied save
   before comparison. A Steam/DRM refusal is inconclusive, not proof of lower
   runtime requirements. This mode is diagnostic; normal Steam launching remains.
3. Pull `Documents/probe.log`, `Documents/madeira-log.txt` and, for Steam runs,
   `Documents/cef.log` using `tools/pull.py`; keep separate filenames per run.
   Existing 10-second `memory:` lines give footprint/graphics/compression and
   `busy:` gives thread CPU estimates. They can miss brief peaks: retain the
   device diagnostic's peak readings too. The VM tag tally uses dirtied/swapped
   pages and is not an additive breakdown of `phys_footprint`.
4. Compare peak and steady footprint and writes/time across modes. The difference
   estimates Steam-path overhead, with prefix/Steam API differences as confounders.
   If writes stay high standalone, investigate Wine/swap/game/graphics first.
   Check sizes of exported logs before blaming them for gigabytes of writes.
   In a separate short standalone trial append `NO_SWAP_FILE=1`; stop on pressure
   or failure. Do not make no-swap the default on this 4 GB device.
5. Restore normal launching with `bash tools/win.sh off`. For attribution use
   `tools/profile.py <thread-name> [samples]`, `tools/stacks.py`, or the existing
   `Documents/sample.txt` trigger separately from timing. `leaks.txt` enables malloc
   sampling only in the Steam path, after the standalone early return. It misses
   VM/IOSurface allocations and its numbers are estimates.
6. Validate browser cleanup by repeatedly opening/closing actual browsers (verify
   `page ... created` events), then run `tools/soak.sh` with installed app IDs.
   Merely hiding a Steam menu does not exercise browser-close cleanup. Compare
   settled footprint/graphics after each cycle; verify login, library, launch,
   overlay, keyboard, controller and return to Steam. Inspect game cleanup counts.

For each run retain: revision, mode, game/save, prefix/cache state, idle/peak/settled
footprint, graphics, compression, write delta/duration, load outcome/time, exit code.
A crash near 1.95 GB does not establish a fixed memory ceiling. Confirm the
increased-memory entitlement and compare `os_proc_available_memory` messages,
the newest DroidDeck crash (`tools/crash.sh`) and any JetsamEvent in device analytics
to distinguish memory termination from an exception, GPU fault or compatibility failure.

## Implemented change and validation

Only `app/CefHost.m` changes runtime behavior: browser close now marks the page
closed, clears layer contents and detaches/releases both Metal layers on the main
queue. Paint callbacks and queued presentation work cannot recreate pictures for
closed pages. Small page/view/layer records remain for existing late-call safety.
CEF rendering/close callbacks are serialized on its UI thread (per checked-in
CEF headers); the flag is atomic because presentation also runs on the main queue.
Hidden/live browsers and Steam services keep their existing behavior.

Local validation: `git diff --check` passes; ownership and queued-callback paths
reviewed against the checked-in CEF headers. No iOS build, device tests, measured
savings or game-failure fix is claimed. Revert just the `CefHost.m` patch to undo
the optimization. No commits, pushes, device writes or network fetches performed.
