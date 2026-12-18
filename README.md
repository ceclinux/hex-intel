# hex-intel

Intel Mac (x86_64) builds of [anomalyco/hex](https://github.com/anomalyco/hex),
built automatically from the latest upstream `dev` commit.

Hex's official releases target Apple silicon. This repository keeps the small
set of Intel patches needed to build and run on x86_64 Macs, then builds the
app on a GitHub-hosted `macos-26-intel` runner (macOS 26 SDK is required by
the `apple-metal` crate).

## Download

Every successful upstream sync publishes a pre-release with the same tag:

https://github.com/ceclinux/hex-intel/releases/tag/intel-latest

The latest app is attached as `Hex-Intel-macos-x86_64.zip`, with a
`SHA256SUMS.txt` checksum file.

```sh
# After downloading and unzipping:
cp -R Hex.app /Applications/
xattr -dr com.apple.quarantine /Applications/Hex.app
open -a Hex
```

The app is ad-hoc signed and uses the CPU transcription backend on Intel Macs.

## How it works

`.github/workflows/sync-build-intel.yml` runs daily at 06:17 UTC and can also
be started manually from the Actions tab.

1. Reads the newest commit on `anomalyco/hex`'s `dev` branch.
2. Skips the build if that commit is already recorded in the `intel-latest`
   release notes.
3. Checks out upstream at that exact commit.
4. Applies `scripts/apply-intel-patches.py`.
5. Runs `cargo fetch --locked` and `HEX_RELEASE_UNSIGNED=1 HEX_LOCAL_BUILD=1 ./scripts/build-app.sh`
   on `macos-26-intel`.
6. Verifies the executable is `x86_64` and the bundle passes `codesign --verify`.
7. Zips `Hex.app`, uploads it as a workflow artifact, and updates the rolling
   `intel-latest` release.

The workflow also runs on pushes to `main` and on manual dispatch.

## Intel patches

`scripts/apply-intel-patches.py` applies these changes to the upstream checkout:

| File | Change |
| --- | --- |
| `src/apple_intelligence.swift` | Gate every `FoundationModels` block behind `arch(arm64)`, so Command Line Tools without the full Xcode SDK can compile it and an Intel Mac never enters the unavailable framework path. |
| `src/parakeet.rs` | Select `Backend::Cpu` on `x86_64` instead of `Backend::Metal`; `HEX_BACKEND=cpu\|cpuaccel\|metal` overrides it. Also relax the guard that required a Metal device. |
| `app/Info.plist` | Set `LSEnvironment.RUNE_GPU_BACKEND=metal` so Rune starts reliably on Intel. |
| `scripts/build-app.sh` | Fall back to `sips` + `iconutil` when `actool` is unavailable (Command Line Tools only). |

The script fails loudly if upstream changes the code it rewrites, so a broken
patch is visible in the workflow run instead of silently producing a stale app.

## Build locally

```sh
git clone https://github.com/anomalyco/hex.git
cd hex
git checkout dev
python3 /path/to/hex-intel/scripts/apply-intel-patches.py .
cargo fetch --locked
HEX_RELEASE_UNSIGNED=1 HEX_LOCAL_BUILD=1 ./scripts/build-app.sh
```

The result is `target/app/Hex.app`.

## License

Hex is MIT licensed, © 2026 Christopher Langton. The files in this repository
are derived from Hex and distributed under the same license; see `LICENSE`.
