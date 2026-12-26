"""Capture one DroidDeck PID using the existing pymobiledevice3 Instruments service.

capture_memory.py RUN_DIRECTORY --mode steam|standalone --seconds 240
Writes host-side JSONL at 1 Hz. Never launches/restarts the app or changes settings.
Create RUN_DIRECTORY/stop to finish early. Start this after launching DroidDeck,
before launching the game; a process restart requires a new run directory.
"""
import argparse
import asyncio
from datetime import datetime, timezone
import json
import io
from pathlib import Path
import re
import time


def metrics(rows):
    if not rows:
        return {"samples": 0, "status": "no target samples; not a zero-memory result"}
    duration = rows[-1]["elapsed_s"] - rows[0]["elapsed_s"]
    writes = [r["diskBytesWritten"] for r in rows]
    monotonic = all(b >= a for a, b in zip(writes, writes[1:]))
    delta = writes[-1] - writes[0] if monotonic else None
    def counter_delta(key):
        values = [r.get(key) for r in rows]
        return values[-1] - values[0] if all(isinstance(v, (int, float)) for v in values) and all(b >= a for a, b in zip(values, values[1:])) else None
    return {
        "samples": len(rows), "sample_span_s": duration,
        "sampled_peak_footprint_mib": max(r["physFootprint"] for r in rows) / 2**20,
        "sampled_peak_compressed_mib": max(r["memCompressed"] for r in rows) / 2**20,
        "disk_write_delta_bytes": delta,
        "disk_write_bytes_per_s": delta / duration if delta is not None and duration > 0 else None,
        "disk_read_delta_bytes": counter_delta("diskBytesRead"),
        "page_ins_delta": counter_delta("vmPageIns"),
        "faults_delta": counter_delta("faults"),
        "caveat": "Sampled maxima, not guaranteed peaks. diskBytesWritten is the device's per-process counter, not a physical flash-write measurement. Delta excludes time before the first and after the last sample.",
    }


async def control_queue(rsd, dvt, run):
    """Use the sampler's tunnel for the existing tools/touch.py HID/screenshot workflow."""
    from PIL import Image
    from pymobiledevice3.remote.core_device.hid_service import IndigoHIDService
    from pymobiledevice3.services.dvt.instruments.screenshot import Screenshot

    consumed = 0
    async with Screenshot(dvt) as screen, IndigoHIDService(rsd) as hand:
        while True:
            path = run / "commands.jsonl"
            lines = path.read_text().splitlines(keepends=True) if path.exists() else []
            for line in lines[consumed:]:
                if not line.endswith("\n"):
                    break
                consumed += 1
                command = json.loads(line)
                event = dict(command, utc=datetime.now(timezone.utc).isoformat())
                try:
                    image = Image.open(io.BytesIO(await screen.get_screenshot())).convert("RGB")
                    w, h = image.size
                    edges = [image.getpixel((12, h * n // 10)) for n in range(2, 9)]
                    if w < h and any(abs(a - b) > 4 for edge in edges for a, b in zip(edge, (14, 20, 27))):
                        raise RuntimeError("DroidDeck is not in front; no input sent")
                    if command["action"] == "tap":
                        x, y = command["x"], command["y"]
                        if not (0 <= x <= 430 and 0 <= y <= 932):
                            raise ValueError("Tap coordinates must use tools/touch.py's 430x932 space")
                        event['utc'] = datetime.now(timezone.utc).isoformat()
                        await hand.tap(x / 430, y / 932, command.get("hold", .12))
                        await asyncio.sleep(command.get("settle", 1.5))
                    elif command["action"] == "shot":
                        name = command["name"]
                        if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
                            raise ValueError("Invalid screenshot name")
                        image.save(run / (name + ".png"))
                        image.resize((w // 3, h // 3)).save(run / (name + "_s.png"))
                    else:
                        raise ValueError("Unknown control command")
                    event['result'] = 'ok'
                except Exception as error:
                    event['result'] = str(error)
                with (run / 'events.jsonl').open('a') as output:
                    output.write(json.dumps(event) + '\n')
            await asyncio.sleep(.2)


async def capture(args):
    # Keep offline summarization/tests independent of device dependencies.
    from phone import APP, UDID
    from pymobiledevice3.remote.userspace_tunnel import UserspaceRsdTunnel
    from pymobiledevice3.services.dvt.instruments.dvt_provider import DvtProvider
    from pymobiledevice3.services.dvt.instruments.process_control import ProcessControl
    from pymobiledevice3.services.dvt.instruments.device_info import DeviceInfo
    from pymobiledevice3.services.dvt.instruments.sysmontap import Sysmontap

    args.run.mkdir(parents=True, exist_ok=False)
    rows = []
    metadata = {"mode": args.mode, "label": args.label, "bundle": APP, "udid": UDID,
                "started_utc": datetime.now(timezone.utc).isoformat(), "interval_ms": 1000}
    reason = "duration reached"
    try:
        async with UserspaceRsdTunnel(serial=UDID) as rsd, DvtProvider(rsd) as dvt:
            async with ProcessControl(dvt) as control:
                pid = await control.process_identifier_for_bundle_identifier(APP)
            if not pid:
                raise RuntimeError("DroidDeck is not running; launch it first")
            metadata["pid"] = pid
            attrs = ["pid", "uniqueID", "name", "physFootprint", "memCompressed", "diskBytesWritten", "diskBytesRead", "cpuUsage", "threadCount", "vmPageIns", "faults"]
            async with DeviceInfo(dvt) as info:
                supported = await info.sysmon_process_attributes()
            if not set(attrs) <= set(supported):
                raise RuntimeError(f"Unsupported counters: {set(attrs) - set(supported)}")
            (args.run / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
            began, identity, absent = time.monotonic(), None, 0
            controller = asyncio.create_task(control_queue(rsd, dvt, args.run)) if args.control else None
            with (args.run / "samples.jsonl").open("w", buffering=1) as output:
                # Use the library's device-discovered configuration, as its CLI does.
                tap = await Sysmontap.create(dvt, interval=1000)
                async with tap:
                    iterator = tap.iter_processes().__aiter__()
                    while time.monotonic() - began < args.seconds:
                        if (args.run / "stop").exists():
                            reason = "stop marker"
                            break
                        batch = await asyncio.wait_for(anext(iterator), 15)
                        target = next((r for r in batch if int(r["pid"]) == int(pid)), None)
                        if target is None:
                            absent += 1
                            if absent >= 5:
                                reason = "target absent from five samples; check crash/termination logs"
                                break
                            continue
                        absent = 0
                        if identity is not None and target["uniqueID"] != identity:
                            raise RuntimeError("PID reused; refusing to combine processes")
                        identity = target["uniqueID"]
                        row = dict({key: target[key] for key in attrs}, elapsed_s=round(time.monotonic() - began, 3), utc=datetime.now(timezone.utc).isoformat())
                        output.write(json.dumps(row) + "\n")
                        rows.append(row)
                        if len(rows) == 1:
                            print(f"Recording PID {pid} at 1 Hz: {args.run}", flush=True)
            if controller:
                controller.cancel()
                await asyncio.gather(controller, return_exceptions=True)
    except Exception as error:
        reason = f"capture error: {type(error).__name__}: {error}"
    result = dict(metrics(rows), ended_reason=reason)
    (args.run / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2), flush=True)
    return 1 if reason.startswith("capture error") or not rows else 0


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run", type=Path)
    p.add_argument("--mode", choices=("steam", "standalone"), required=True)
    p.add_argument("--label", default="installed-unverified-source")
    p.add_argument("--seconds", type=int, default=240)
    p.add_argument("--control", action="store_true", help="consume commands.jsonl taps/shots using this same USB tunnel")
    a = p.parse_args()
    if a.seconds <= 0 or a.run.exists():
        p.error("seconds must be positive and the run directory must not already exist")
    return asyncio.run(capture(a))


if __name__ == "__main__":
    raise SystemExit(main())
