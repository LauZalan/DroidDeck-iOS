"""Offline preflight/source packet; --build reuses build.sh code with cached sources only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
import zipfile

ROOT = Path(__file__).resolve().parent.parent


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--build", action="store_true")
    p.add_argument("--llvm", default=os.environ.get("LLVM", "C:/Program Files/LLVM/bin"))
    a = p.parse_args()
    os.chdir(ROOT)
    out = ROOT / "build/iphone13-test" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    out.mkdir(parents=True)
    patch = subprocess.check_output(["git", "diff", "--binary", "HEAD", "--", "app", "wine"])
    (out / "runtime.patch").write_bytes(patch)
    shutil.copy2(ROOT / "app/CefHost.m", out / "CefHost.m")
    bash = shutil.which("bash") or "C:/Program Files/Git/bin/bash.exe"
    llvm = Path(a.llvm).resolve()
    missing = []
    if not Path(bash).is_file():
        missing.append("Git Bash")
    for tool in ("clang.exe", "llvm-nm.exe", "ld64.lld.exe"):
        if not (llvm / tool).is_file():
            missing.append(str(llvm / tool))
    sdks = list(ROOT.glob("src/sdks/*.sdk"))
    if len(sdks) != 1 or not (sdks[0] / "System/Library/Frameworks/UIKit.framework/Headers/UIKit.h").is_file():
        missing.append("exactly one complete iPhoneOS SDK at src/sdks/*.sdk")
    if not (ROOT / "venv/Scripts/python.exe").is_file():
        missing.append("venv/Scripts/python.exe")
    # Match build.sh's get() version checks before it can delete/refetch any cache.
    for script, base in (("app/mangohud/build.sh", "build/mango/src"), ("app/sdl/build.sh", "build/sdl/src")):
        for suffix, version in re.findall(r"^\s*get \$S(/\S+)? \S+ (\S+)", (ROOT / script).read_text(), re.M):
            cache = ROOT / (base + suffix)
            marker = cache / ".version"
            if not marker.is_file() or marker.read_text().strip() != version:
                missing.append(f"cached source {cache.relative_to(ROOT)} @ {version}")
    manifest = {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "runtime_patch_sha256": sha(out / "runtime.patch"),
        "cef_source_sha256": sha(ROOT / "app/CefHost.m"),
        "wine_pack": json.loads((ROOT / "app/windows-pack.json").read_text()),
        "llvm": str(llvm), "sdks": [str(s) for s in sdks],
        "blockers": missing, "built": False,
    }
    if a.build and not missing:
        env = dict(os.environ, LLVM=llvm.as_posix(), MSYS_NO_PATHCONV="1")
        with (out / "build.log").open("w") as log:
            result = subprocess.run([bash, "build.sh", "code"], env=env, stdout=log, stderr=subprocess.STDOUT)
        if result.returncode:
            missing.append(f"build failed; see {out / 'build.log'}")
        else:
            manifest["built"] = True
            manifest["binaries"] = {}
            with zipfile.ZipFile(out / "runtime.zip", "w", zipfile.ZIP_DEFLATED) as z:
                for name in ("app.dylib", "libMacShim.dylib"):
                    source = ROOT / "build" / name
                    z.write(source, name)
                    manifest["binaries"][name] = sha(source)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(out)
    print("\n".join("BLOCKED: " + m for m in missing) or ("Built runtime.zip" if manifest["built"] else "Preflight passed; rerun with --build"))
    return 2 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
