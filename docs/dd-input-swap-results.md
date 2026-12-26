# Standalone input and swap investigation — 2026-12-26

## Verified input fix

Wine was receiving touch down/up events but had no Windows foreground window.
The existing `MADEIRA_INPUT_FOREGROUND=1` setting activates the main game window;
the log confirms `[fg-none] ... foreground on a message poll, ok=1`. The owner
confirmed touch and controller input, and a screenshot confirms the interactive
No DLC estate in Hamlet (week 62). No Steam/CEF was loaded in standalone.

`tools/win.sh` now adds this default unless explicitly supplied by the caller.
This works with the installed build immediately. `wine/Windows.m` also defaults
it on when no Steam client is supplied, after applying caller environment values;
that source change still needs a Wine build. Normal Steam launch behavior is unchanged.

An initial diagnostic enabling the native mouse-routing gate did not solve input.
It was removed, its source change reverted, and the original installed Wine library
was restored and verified byte-for-byte (SHA-256 starts `462a15a89087`).

## Measurements

Installed DroidDeck 0.3.13 (103), original Wine, iPhone 13 / iOS 27.2.1.
Existing pymobiledevice3 Instruments service sampled one PID at 1 Hz. Counters
include footprint, compression, disk reads/writes, VM page-ins and faults.
The Steam profile_0 save was copied and hashed into the disposable standalone
prefix; the original Steam save was not overwritten.

| Capture | Peak footprint MiB | Peak compression MiB | Write delta, bytes | Page-in delta | Outcome |
|---|---:|---:|---:|---:|---|
| `standalone-on-3`, swap on | 1972.8 | 366.0 | 1,005,744,128 | 74,534 | Interactive Hamlet confirmed; Wine then exited with `0xC0000005`. |
| `standalone-off-1`, swap off | 2315.3 | 680.3 | 4,612,096 | 460 | App disappeared during loading, about 45 s after the recorded click. No interactive Hamlet confirmed. |
| `steam-on-1`, swap on | 1340.4 | 638.3 | 522,797,056 | 80,460 | Wine exited with `0xC0000005` at campaign selection, before the intended recorded load click. |

These are **whole-capture** counters over approximately 190, 114 and 174 seconds,
respectively, not equal-duration loading totals. Standalone-on's final load click
was made by the owner; its exact timestamp is unavailable. Hamlet is visible in
the screenshot at 11:34:03 UTC; Wine's access violation is logged at 11:34:39.
Swap-off's click release is 11:39:47.697 UTC; its last process sample is 11:40:32.367.
The first approximately 15 s after that click added zero measured write bytes.

A valid numerical estimate of **Steam overhead is still pending**. Logs show
Steam's virtual monitor at **800x600**, versus **1280x720** standalone. Standalone
also skipped the opening cinematic. Prefix/API state differs, and the latest Steam
run failed before loading. Earlier Steam loading evidence (2,298 MiB and 1.79 GB
written in 24 s) remains a separate pilot; do not subtract these captures to claim
memory savings or an exact loading-time improvement.

## What the writes show

With swap enabled, Madeira logs its unlinked file-backed guest-memory tier,
repeated backing/release operations and a changing live backing census. With
`NO_SWAP_FILE=1`, those backing logs disappear and per-process writes fall to
single-digit MB over the whole captured run, despite attempting the same estate.
This supports a substantial contribution from Madeira's file-backed memory.
It does not establish the exact fraction of the earlier 1.79 GB: durations,
progress, cache state and pressure were not fully matched.

Madeira/probe logs are around 1 MB / tens of KB per run, so their retained sizes
do not explain gigabytes of writes. A 4 GB backing-file capacity is not a
cumulative-write limit; unlinking the file does not prevent writeback. Backing
allocation totals are not I/O counters, and VM page-ins are not exclusively swap-ins.
Instruments writes are process accounting, not measured physical flash wear.

Disabling swap increased measured footprint/compression and the app disappeared
before a confirmed load. Keep swap enabled by default. Some observed failures are
explicit Wine access violations, including at a modest Steam-menu footprint;
memory exhaustion alone does not explain all failures. Jetsam attribution for the
swap-off termination has not been confirmed.

## Cause of the `0xC0000005` (offline analysis of the captured logs)

All five distinct standalone runs whose logs contain the exception (A, E, on-1, on-2, on-3) end at the same
instruction in `Darkest.exe`, `0x140269924`: a 32-byte vertex written to `mapped + count * 32`, with `mapped` NULL
(fault addresses `0xfc0`, `0x6f00`, `0xd100`...). `mapped` comes from
`glMapBufferRange(GL_ARRAY_BUFFER, 0, 1 MiB, WRITE|FLUSH_EXPLICIT|UNSYNCHRONIZED)` at
`0x1402755d4`-`0x1402755f8`, whose result the game does not check.

`glMapBufferRange` fails because Wine's Unix-side OpenGL thunks occasionally receive a
NULL `params->teb`: `ldr x8,[x0]; ldr x8,[x8,#0x1238]` (`teb->glTable`) faults at
`0x1238` (or `0x1248`, `glContext`). Symbolized faults include `ext_glMapBufferRange+0x4`,
`gl_glEnable+0x4`, `ext_glBindFramebuffer`; the rest of the argument block is intact.
A dropped `glEnable` is mostly invisible; a dropped map ends the game.

Likely origin (inferred, Madeira's source is not here): `NtCurrentTeb()` is x18 on ARM64EC, which
iOS can clear at a context switch. `[x18-tramp]` rewrites 3122 of opengl32's 3154 uses "via x18", so
x18 may be cleared between its reload and the store into `params->teb`. This is not
specific to swap or to standalone: two Steam logs have the same `0x1238` faults. The
Steam run that exited at campaign selection has no exception in its pulled log, so
its cause is not proven to be this one.

**Workaround to test on the installed build:** the game maps buffers only if
`GL_ARB_map_buffer_range` is advertised, so hide it with
`MESA_EXTENSION_OVERRIDE=-GL_ARB_map_buffer_range`. A prepared request is
`logs/benchmark-dd/request-nomap/windows.txt`. Not yet run on the phone.

**Proper fix:** let the 64-bit Unix thunks in `wine/dlls/opengl32` use the Unix side's own
`NtCurrentTeb()` when `params->teb` is NULL. Needs the pinned sources and a Wine build.

## Where the memory goes

In `standalone-on-3`, loading the estate raised graphics memory from 155 to 1535 MB,
of 1960 MB total. In `standalone-off-1` it had reached 1255 of 2191 MB in the last sample.
Swap does not cover it. Steam overhead is therefore not the main cost of this load.
Probable but unverified: the A15 has no BC/DXT texture support, so Mesa expands them to
RGBA8 (4 to 8 times); the ASTC conversion in `wine/textures.py` serves Direct3D only.

## State left behind

Normal Steam launching is restored (`Documents/windows.txt` absent), the original
Wine library is verified, and no diagnostic binary patch remains. The copied
standalone fixture and local raw results remain for reproducibility. Raw data and
restoration proof are under `logs/benchmark-dd/`, which is ignored by Git.
No additional runtime optimizations, commits, pushes or remote builds were made.
Five profiling-tool tests, Bash syntax checking and `git diff --check` pass.
Next measurement should match virtual resolution and options, then capture the
same estate load before investigating the remaining `0xC0000005` failures further.
