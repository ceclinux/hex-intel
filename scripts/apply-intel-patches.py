#!/usr/bin/env python3
"""Apply the Intel Mac (x86_64) patches to an anomalyco/hex checkout.

Usage:
    python3 scripts/apply-intel-patches.py /path/to/hex

The patches keep Hex buildable without full Xcode and make x86_64 Macs use
the CPU transcription backend. Each patch is idempotent and fails loudly when
upstream changes the code it needs to rewrite.
"""

from __future__ import annotations

import plistlib
import re
import sys
from pathlib import Path


def fail(message: str) -> None:
    raise SystemExit(f"error: {message}")


def patch_apple_intelligence(root: Path) -> None:
    path = root / "src/apple_intelligence.swift"
    text = path.read_text(encoding="utf-8")

    if "arch(arm64) && canImport(FoundationModels)" in text:
        print("  apple_intelligence.swift: already patched")
        return

    updated, count = re.subn(
        r"(?m)^(\s*)#if canImport\(FoundationModels\)\s*$",
        r"\1#if arch(arm64) && canImport(FoundationModels)",
        text,
    )
    if count == 0:
        fail(
            "src/apple_intelligence.swift has no `#if canImport(FoundationModels)` "
            "line to gate; update scripts/apply-intel-patches.py"
        )

    path.write_text(updated, encoding="utf-8")
    print(f"  apple_intelligence.swift: gated {count} FoundationModels blocks")


def patch_parakeet(root: Path) -> None:
    path = root / "src/parakeet.rs"
    text = path.read_text(encoding="utf-8")

    if "HEX_BACKEND" in text:
        print("  parakeet.rs: already patched")
        return

    backend_re = re.compile(r"(?m)^(\s*)backend: Backend::Metal,$")
    matches = list(backend_re.finditer(text))
    if len(matches) != 1:
        fail(
            "src/parakeet.rs: expected exactly one `backend: Backend::Metal,` "
            f"line, found {len(matches)}; update scripts/apply-intel-patches.py"
        )
    indent = matches[0].group(1)
    backend = "\n".join(
        [
            f"{indent}// Intel Macs have no usable strict-Metal transcription path;",
            f"{indent}// measured CPU is faster than Metal there.",
            f"{indent}// Override for benchmarking: HEX_BACKEND=cpu|cpuaccel|metal",
            f'{indent}backend: match std::env::var("HEX_BACKEND").as_deref() {{',
            f'{indent}    Ok("cpu") => Backend::Cpu,',
            f'{indent}    Ok("cpuaccel") => Backend::CpuAccel,',
            f'{indent}    Ok("metal") => Backend::Metal,',
            f'{indent}    _ if cfg!(target_arch = "x86_64") => Backend::Cpu,',
            f"{indent}    _ => Backend::Metal,",
            f"{indent}}},",
        ]
    )
    text = backend_re.sub(lambda _: backend, text, count=1)

    guard_re = re.compile(r'(?m)^(\s*)if device\.kind != "metal" \{\s*$')
    guard_matches = list(guard_re.finditer(text))
    if len(guard_matches) != 1:
        fail(
            'src/parakeet.rs: expected exactly one `if device.kind != "metal" {` '
            f"line, found {len(guard_matches)}; update scripts/apply-intel-patches.py"
        )
    guard_indent = guard_matches[0].group(1)
    guard = "\n".join(
        [
            f'{guard_indent}if device.kind != "metal"',
            f'{guard_indent}    && std::env::var("HEX_BACKEND").is_err()',
            f'{guard_indent}    && !cfg!(target_arch = "x86_64")',
            f"{guard_indent}{{",
        ]
    )
    text = guard_re.sub(lambda _: guard, text, count=1)

    path.write_text(text, encoding="utf-8")
    print("  parakeet.rs: selected CPU on x86_64 and relaxed the Metal guard")


def patch_info_plist(root: Path) -> None:
    path = root / "app/Info.plist"
    with path.open("rb") as handle:
        data = plistlib.load(handle)

    environment = data.get("LSEnvironment")
    if environment is None:
        environment = {}
        data["LSEnvironment"] = environment
    elif not isinstance(environment, dict):
        fail("app/Info.plist: LSEnvironment is not a dictionary")

    if environment.get("RUNE_GPU_BACKEND") == "metal":
        print("  app/Info.plist: already patched")
        return

    environment["RUNE_GPU_BACKEND"] = "metal"
    with path.open("wb") as handle:
        plistlib.dump(data, handle, sort_keys=False)
    print("  app/Info.plist: set LSEnvironment RUNE_GPU_BACKEND=metal")


ACTOOL_BLOCK = """xcrun actool "$root/app/AppIcon.icon" \\
  --compile "$icon_output" \\
  --platform macosx \\
  --minimum-deployment-target 15.0 \\
  --app-icon AppIcon \\
  --standalone-icon-behavior all \\
  --output-partial-info-plist "$icon_info" \\
  --output-format human-readable-text \\
  --warnings \\
  --notices >&2
cp "$icon_output/AppIcon.icns" "$icon_output/Assets.car" "$bundle/Contents/Resources/"
"""

ICON_FALLBACK_BLOCK = """if xcrun --find actool >/dev/null 2>&1; then
  xcrun actool "$root/app/AppIcon.icon" \\
    --compile "$icon_output" \\
    --platform macosx \\
    --minimum-deployment-target 15.0 \\
    --app-icon AppIcon \\
    --standalone-icon-behavior all \\
    --output-partial-info-plist "$icon_info" \\
    --output-format human-readable-text \\
    --warnings \\
    --notices >&2
  cp "$icon_output/AppIcon.icns" "$icon_output/Assets.car" "$bundle/Contents/Resources/"
else
  # Command Line Tools only: actool needs full Xcode, so build a plain .icns
  # from the icon's source PNG with sips + iconutil.
  echo "actool unavailable; building AppIcon.icns from app/AppIcon.icon/Assets/Image.png" >&2
  png="$root/app/AppIcon.icon/Assets/Image.png"
  iconset="$root/target/AppIcon.iconset"
  rm -rf "$iconset"
  mkdir -p "$iconset"
  for size in 16 32 128 256 512; do
    sips -z "$size" "$size" "$png" --out "$iconset/icon_${size}x${size}.png" >/dev/null
    sips -z $((size * 2)) $((size * 2)) "$png" --out "$iconset/icon_${size}x${size}@2x.png" >/dev/null
  done
  iconutil -c icns "$iconset" -o "$icon_output/AppIcon.icns" >&2
  cp "$icon_output/AppIcon.icns" "$bundle/Contents/Resources/"
fi
"""


def patch_build_app(root: Path) -> None:
    path = root / "scripts/build-app.sh"
    text = path.read_text(encoding="utf-8")

    if "Command Line Tools only: actool needs full Xcode" in text:
        print("  scripts/build-app.sh: already patched")
        return

    if text.count(ACTOOL_BLOCK) != 1:
        fail(
            "scripts/build-app.sh: did not find the expected actool block; "
            "update scripts/apply-intel-patches.py"
        )

    path.write_text(text.replace(ACTOOL_BLOCK, ICON_FALLBACK_BLOCK, 1), encoding="utf-8")
    print("  scripts/build-app.sh: added sips + iconutil fallback for missing actool")


def main() -> None:
    if len(sys.argv) != 2:
        print(__doc__.strip(), file=sys.stderr)
        raise SystemExit(2)

    root = Path(sys.argv[1]).resolve()
    if not (root / "Cargo.toml").is_file() or not (root / "src").is_dir():
        fail(f"{root} does not look like an anomalyco/hex checkout")

    print(f"Applying Intel patches to {root}")
    patch_apple_intelligence(root)
    patch_parakeet(root)
    patch_info_plist(root)
    patch_build_app(root)
    print("Done.")


if __name__ == "__main__":
    main()
