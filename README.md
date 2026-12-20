# PentaFlux TRAINER — native Rapfi teacher data

CPU-only teacher-data generation for [PentaFlux](https://github.com/gaong5247-cmd/-PentaFlux). Our evaluator is independent of Rapfi's NNUE; Rapfi is only the teacher. This repository contains a small GPL-compatible source patch, not a repackaged Rapfi binary.

## Windows quick start

Prerequisites: Git, Python 3.10+, CMake, Visual Studio C++ build tools (or another C++17 compiler). Run from this checkout in PowerShell or Developer Command Prompt:

```powershell
python prepare_rapfi.py --jobs 6
```

The script checks out upstream Rapfi at `1387d11312190ec66665d361ff07a7c70221b78a`, applies `patches/rapfi-pf1.patch`, updates its submodules, and builds it. Copy the preset config and the corresponding classical/NNUE evaluation weight files from the checked-out `vendor/rapfi/Networks` directory to the directory containing the executable, following Rapfi's README. The script prints the actual executable path (typically `vendor/rapfi/build-pf1/Release/pbrain-rapfi.exe` with MSVC). Use `--scalar` for older x86 CPUs if needed. Linux users may use the same Python commands, with the actual non-`.exe` binary path.

First smoke-test real generation:

```powershell
.\generate.bat --rapfi "vendor\rapfi\build-pf1\Release\pbrain-rapfi.exe" --out runs/smoke --positions 64 --workers 2 --nodes 2000 --multipv 4 --chunk 32
```

Then a full run:

```powershell
.\generate.bat --rapfi "vendor\rapfi\build-pf1\Release\pbrain-rapfi.exe" --out runs/teacher001 --positions 100000 --workers 6 --nodes 2000 --multipv 4 --hash-mb 32 --chunk 2048
```

Omit `--workers` to use Python's detected logical CPU count. Start with fewer workers if memory pressure from separate neural evaluator instances is high; the hash size is per worker, **not** the total memory. `--config PATH` optionally specifies a Rapfi config. Use a new output directory if model/weights or settings change. Do not run two launchers simultaneously against the same output directory.

## What changed in Rapfi

`selfplay --pf-positions N --pf-output FILE` exports root samples directly in the native C++ `playOneGame` result path, with a strict position count instead of a fixed number of games. Each worker uses one search thread, a private hash, deterministic per-shard seed, fixed node budget and multiple candidate evaluations. Worker processes are independent so the teacher's global search engine is not shared. Each process generates as many **teacher-vs-teacher** games as required; no PentaFlux self-play is involved here. A position cap may cut the final game's export, so we intentionally do not label an incomplete game as a draw. Opening balancing and search overhead mean nodes/s is not directly comparable to positions/s.

`generate.py` validates each temporary shard, then atomically renames it. Restart with identical arguments to reuse finished shards. Partial shards restart from scratch. Per-shard logs are retained. Manifest checks the binary and explicit config SHA-256 plus search settings; it does not fingerprint automatically discovered weight files. Keep the weights unchanged within a run. Changing worker count is safe. `--chunk` controls the restart granularity. Only 15x15/19x19 freestyle is supported.

## PF1 data format (text, v1)

One line per root position:

```
PF1 <size> <ply> <history moves...> <number of candidates> <move score>...
PF1 15 2 112 113 2 114 100 111 50
```

Moves are zero-based `y*size+x`, alternating black then white. Candidate 0 is the teacher best move. Scores are native signed Rapfi scores from the side to move; they are not calibrated WDL probabilities. Unavailable scores are omitted. No forced-draw WDL labels are used. Text is intentionally inspectable for v0.1; packed binary and end-result targets are later work. The independent engine accepts the PF1 shard directory directly.

## Tests

`python -m unittest discover -s tests -v` checks validation, simulated worker completion, resume and failures. The patch was checked against the pinned source text; the real upstream full build and generation must be smoke-tested with its weight files installed.

## Upstream / licensing

Rapfi is copyright its contributors and distributed under GPL-3.0; see the original [Copying.txt](https://github.com/dotb1ue/rapfi/blob/1387d11312190ec66665d361ff07a7c70221b78a/Copying.txt). The patch is distributed under GPL-3.0-or-later, preserves upstream notices, and is applied to a user-fetched pinned source checkout. If distributing a modified teacher binary, provide its corresponding modified source and comply with upstream license/weight terms. Do not redistribute weight files without checking their license.
