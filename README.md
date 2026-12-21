# PentaFlux TRAINER — native Rapfi teacher data

CPU-only teacher-data generation for [PentaFlux](https://github.com/gaong5247-cmd/-PentaFlux). Our evaluator is independent of Rapfi's NNUE; Rapfi is only the teacher. This repository contains a small GPL-compatible source patch, not a repackaged Rapfi binary.

## GENSFEN-style large runs

The new opt-in `--mode mixed` uses a native Rapfi per-root random schedule:
80% base nodes/PV1, 15% 4x base nodes/PV2 (bounded by requested maximum),
5% 16x base nodes/requested maximum PV. These are probabilities before
filtering; forced moves, early termination and invalid labels can change the
observed proportions. Default base 128, max PV 4. This is a proposal to
trade some teacher label depth for more diverse rows; no Elo or speed
improvement is guaranteed. Compare with fixed-budget teacher data.

Mixed mode defaults to packed PFB1 output, 32,768-position shards and
shard-local board-hash deduplication (same colored stones regardless of
move order; no symmetry/global dedup). Native workers keep their engines
alive for the entire shard; the packed writer batches 64 KiB blocks on a
bounded background disk thread. Completed shards are validated and
atomically published, and resume skips them; uncompleted shards restart.
In-progress counts are provisional and read from worker reports.

Update/build both repositories before reading PFB1. On a working x86-64
CPU with SSE4.1 (scalar remains the safe fallback):

```powershell
git pull
python prepare_rapfi.py --isa sse41 --jobs 6
.\generate.bat --rapfi "vendor\rapfi\build-pf1-sse41\Release\pbrain-rapfi.exe" --out runs/gensfen_smoke --mode mixed --positions 12000 --workers 6 --chunk 2000
```

After the smoke test, use a distinct run directory for a large dataset:

```powershell
.\generate.bat --rapfi "vendor\rapfi\build-pf1-sse41\Release\pbrain-rapfi.exe" --out runs/gensfen_10m --mode mixed --positions 10000000 --workers 6 --nodes 128 --multipv 4 --hash-mb 32 --chunk 32768
```

Resume by repeating the exact command; worker count may be changed.
Unexpected .pf1/.pfb files outside the manifest's planned shard names are
rejected before generation, preventing accidental mixed/duplicate data in a
training directory. Move unrelated shards elsewhere before resuming.
`--mode fixed` keeps the old fixed budget defaults; `--format text` emits
PF1, `--format packed` emits PFB1, and `--no-dedup` turns off shard-local
dedup. PFB1 stores the same PF1 move history (u16) and candidates (u16 move,
i16 score) with a little-endian record header (u8 size, u16 ply, u8 count).
No outcome or unsearched candidate is fabricated. For 15/19 boards this
typically reduces bytes and formatting work; actual size depends on ply
and candidate count. PFB1 is native to PentaFlux v0.8.3+, not Stockfish bin.

The patch is checked against the pinned Rapfi source. Full teacher
compilation and a real search smoke test with installed weights are still
required on the target system. Non-PV search-tree harvesting is not part
of this release; it needs a separate leaf-label quality experiment.


## Windows quick start

Prerequisites: Git, Python 3.10+, CMake, Visual Studio C++ build tools (or another C++17 compiler). Run from this checkout in PowerShell or Developer Command Prompt:

```powershell
python prepare_rapfi.py --isa scalar --jobs 6
```

The script checks out upstream Rapfi at `1387d11312190ec66665d361ff07a7c70221b78a`, applies `patches/rapfi-pf1.patch`, updates the pinned Networks submodule, builds it, and stages the preset config plus classical/NNUE evaluation weight files next to the executable. Existing differing runtime files are not overwritten. The script prints the actual executable path (typically `vendor/rapfi/build-pf1-scalar/Release/pbrain-rapfi.exe` with MSVC). The default CPU profile is now `sse41` (SSE4.1, no AVX). `--isa scalar` disables optional SIMD and applies the portable Mix10 activation fallback, `--isa avx2` uses AVX2+FMA with AVX-512/BMI2/VNNI disabled, and `--isa native` explicitly opts into CMake native detection. Each profile builds in its own directory `build-pf1-<isa>` to avoid stale ISA cache settings; `--scalar` is an alias. Linux users may use the same Python commands, with the actual non-`.exe` binary path.

First smoke-test real generation:

```powershell
.\generate.bat --rapfi "vendor\rapfi\build-pf1-scalar\Release\pbrain-rapfi.exe" --out runs/smoke --positions 64 --workers 2 --nodes 2000 --multipv 4 --chunk 32
```

Then a full run:

```powershell
.\generate.bat --rapfi "vendor\rapfi\build-pf1-scalar\Release\pbrain-rapfi.exe" --out runs/teacher001 --positions 100000 --workers 6 --nodes 2000 --multipv 4 --hash-mb 32 --chunk 2048
```

Omit `--workers` to use Python's detected logical CPU count. Start with fewer workers if memory pressure from separate neural evaluator instances is high; the hash size is per worker, **not** the total memory. `--config PATH` optionally specifies a Rapfi config. Use a new output directory if model/weights or settings change. Do not run two launchers simultaneously against the same output directory.

## What changed in Rapfi

`selfplay --pf-positions N --pf-output FILE` exports root samples directly in the native C++ `playOneGame` result path, with a strict position count instead of a fixed number of games. Each worker uses one search thread, a private hash, deterministic per-shard seed, fixed node budget and multiple candidate evaluations. Worker processes are independent so the teacher's global search engine is not shared. The launcher first runs a single-worker one-position preflight with the requested search settings and stores `preflight.log`. It does not start the full batch if that fails. Use `--no-preflight` only for an already-verified teacher. Each process generates as many **teacher-vs-teacher** games as required; no PentaFlux self-play is involved here. A position cap may cut the final game's export, so we intentionally do not label an incomplete game as a draw. Opening balancing and search overhead mean nodes/s is not directly comparable to positions/s.

`generate.py` validates each temporary shard, then atomically renames it. Restart with identical arguments to reuse finished shards. Partial shards restart from scratch. Per-shard logs are retained. Manifest checks the binary, explicit config, sibling TOML/BIN/LZ4 assets and search settings. External weight paths in a custom config are not fingerprinted; keep those unchanged within a run. Changing worker count is safe. `--chunk` controls the restart granularity. Only 15x15/19x19 freestyle is supported.

## PF1 data format (text, v1)

One line per root position:

```
PF1 <size> <ply> <history moves...> <number of candidates> <move score>...
PF1 15 2 112 113 2 114 100 111 50
```

Moves are zero-based `y*size+x`, alternating black then white. Candidate 0 is the teacher best move. Scores are native signed Rapfi scores from the side to move; they are not calibrated WDL probabilities. Unavailable scores are omitted. No forced-draw WDL labels are used. Text remains inspectable; PFB1 is its packed alternative. End-result targets are not part of PF1/PFB1. The independent engine accepts the PF1 shard directory directly.

## Tests

`python -m unittest discover -s tests -v` checks validation, simulated worker completion, resume and failures. The patch was checked against the pinned source text; the real upstream full build and generation must be smoke-tested with its weight files installed.

## Upstream / licensing

Rapfi is copyright its contributors and distributed under GPL-3.0; see the original [Copying.txt](https://github.com/dotb1ue/rapfi/blob/1387d11312190ec66665d361ff07a7c70221b78a/Copying.txt). The patch is distributed under GPL-3.0-or-later, preserves upstream notices, and is applied to a user-fetched pinned source checkout. If distributing a modified teacher binary, provide its corresponding modified source and comply with upstream license/weight terms. Do not redistribute weight files without checking their license.

## Windows illegal-instruction troubleshooting

If the original executable exited with `3221225501` / `0xC000001D`, Windows reported an illegal instruction. This often means the compiled ISA is incompatible with the executing CPU, but the precise cause needs the engine log. First test the conservative build:

```powershell
git pull
python prepare_rapfi.py --isa scalar --jobs 6
.\generate.bat --rapfi "vendor\rapfi\build-pf1-scalar\Release\pbrain-rapfi.exe" --out runs/scalar-smoke --positions 32 --workers 1 --nodes 2000 --multipv 4 --chunk 32
```

If that works, try `--isa avx2` only on a CPU with both AVX2 and FMA and repeat the smoke test using the `build-pf1-avx2` binary and a new output directory. Keep previously generated shards: the manifest intentionally prevents resuming with a different teacher binary. If scalar fails, retain `preflight.log` and the original shard log, and inspect the Windows crash information rather than assuming AVX is the only cause.

## Mix10 scalar compilation compatibility

Upstream `mix10nnue.cpp` contains a static assertion that prevents compiling with all optional SIMD disabled. `rapfi-scalar-mix10.patch` replaces the rejected branch with a portable C++ activation implementation preserving the existing int16 saturation, shift, int8 saturation and optional ReLU semantics. The SIMD branches are unchanged. The patch also allows an existing scalar build to be retried with `python prepare_rapfi.py --isa scalar --jobs 6` without deleting the vendor checkout. For a typical x86-64 CPU with SSE4.1 support, `python prepare_rapfi.py --isa sse41 --jobs 6` is the recommended compatibility build; its binary is in `build-pf1-sse41/Release`. The Windows build and real teacher smoke test remain necessary.

## Fast opening generation (no rebuilt teacher required)

The launcher now explicitly sets `--balance1-node 0 --balance2-node 0` by default. Upstream Rapfi otherwise spends up to 1,000,000 opening balance1 nodes and 2,500,000 opening balance2 nodes per attempt, separate from the per-position `--nodes` budget, with possible repeated attempts. This is especially expensive in scalar builds and small smoke tests. Fast openings are random and diverse, not necessarily balanced; teacher scores still come from Rapfi searches. Use `--opening-balance1 N --opening-balance2 N` to opt back into limited balancing, and `--opening-min/--opening-max` to control the length. The manifest records these settings, so use a fresh output directory with this version.

```powershell
git pull
.\generate.bat --rapfi "vendor\rapfi\build-pf1-scalar\Release\pbrain-rapfi.exe" --out runs/fast-smoke --positions 192 --workers 6 --nodes 512 --multipv 2 --chunk 32
```

Progress is printed every five seconds even if no shard finishes. In-flight lines are provisional, not validated, and might be buffered in the native writer until a game completes; only atomically published `.pf1` shards count as complete. Lower `--nodes` or `--multipv` increases throughput at the cost of teacher label quality. Benchmark using the same settings when comparing ISA profiles.
