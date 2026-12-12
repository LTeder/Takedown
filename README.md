# Takedown

Beatbox, hum or breathe into a mic and get designed electronic drum and texture sounds, plus MPE MIDI describing the same performance. The audio and the `.mid` come from one object and round-trip. Open source, GPL-3.0-or-later, Rust.

## The sound

The target palette is SOPHIE, Death Grips, JPEGMAFIA and Aphex Twin: hard, designed, mangled electronic sound rather than a sampler kit. Takedown has no sample library. Every sound is synthesised, and the mangle (drive, fold, crush, filter scream, pitch envelope, transient shaping, ring-mod) belongs to the voice that makes it. Reverb, delay, compression and EQ are left to your DAW. Your mouth supplies the performance: timing, loudness, brightness, pitch and breathiness.

## Status

Pre-alpha. Two things run today.

- **`takedown analyze`**, the analyser. It reads a WAV and writes the evidence (pitch candidates and a default decode, voicing, loudness, brightness, breathiness, onset candidates) per 5 ms control frame. On AVP, onset F1 at +/-25 ms is 92.4, and within 0.1 points of that when the audio is turned down by 30 dB. Pitch on Vocadito scores 98.8 RPA. Numbers and open findings are in [docs/STATUS.md](docs/STATUS.md).
- **The research renders** in `research/sketches/`: throwaway Python that plays a take through designed palettes and writes a listening page (`index.html`) for judging them by ear. They are how the sounds are being found before the Rust engine exists. Round 4 groundwork (`form.py`, which cuts a take into beat, hum, whistle and noise sections and renders it as a piece) is committed.

There is no voice engine, MIDI writer, plugin or window yet. `crates/app` prints its version and exits.

## Build and test

The toolchain is pinned in `rust-toolchain.toml` (1.100.1, with rustfmt and clippy); rustup installs it on first use.

```bash
cargo build --release -p takedown-cli
cargo test --workspace
cargo clippy --workspace --all-targets -- -D warnings
cargo fmt --check
```

Run the analyser:

```bash
cargo run --release -p takedown-cli -- analyze take.wav --frames frames.csv --onsets onsets.csv
```

`--frames` and `--onsets` are optional. Without `--frames`, the per-frame CSV goes to stdout. The binary is named `takedown`; `takedown --help` is not implemented and prints the usage line when given an unknown option. CI (`.github/workflows/ci.yml`) runs fmt, clippy, build and test on macOS and Windows.

## Research

Scoring against public datasets (Vocadito for pitch, AVP for onsets) and the listening-test renders are driven from Python under `research/`, pinned with uv. Python never runs inside Takedown. Setup, data fetching, scoring and each listening round are in [research/README.md](research/README.md). Output lands in `research/out/`, which is gitignored.

## Repo map

Crates (`crates/`):

| Crate | Role |
|---|---|
| `core` | Canonical objects: time, ids, takes, evidence, control tracks, interpretations, layers, projects, the seed tree. |
| `evidence` | Parameter-free DSP analysis on the 200 Hz control grid: pitch, voicing, loudness, brightness, breathiness, onsets, noise floor. |
| `drums` | Onset refinement, per-event features, the per-user kNN role head and `Hit` construction. Stub. |
| `render` | The render contract (backend trait, driver, offline render), plus the planned lens, conditioning, mod matrix, mangle chain and voices. Only the contract exists. |
| `midi` | MPE serialiser and parser, `ControlTrack` to and from `.mid`. Stub. |
| `cli` | The `takedown` command; `analyze` only. |
| `app` | The standalone app. Placeholder. |

Docs (`docs/`):

| File | Purpose |
|---|---|
| [STATUS.md](docs/STATUS.md) | Where the project stands: done, latest numbers, open findings, next. |
| [MASTER-PLAN.md](docs/MASTER-PLAN.md) | The authoritative plan. |
| [DECISIONS.md](docs/DECISIONS.md) | Append-only log of decisions the code does not explain. |
| [design/core-types.md](docs/design/core-types.md) | Specification of the `core` types and the render contract. |
| [RECORDING-PROTOCOL.md](docs/RECORDING-PROTOCOL.md) | How to record the founder's CC0 golden set. |
| [LISTENING-ROUNDS.md](docs/LISTENING-ROUNDS.md) | The listening test rounds and their verdicts. |
| [research/10-feature-scope.md](docs/research/10-feature-scope.md) | Scoping of new instruments, effects, UI, capability and workflow. |
| [research/09-re-evaluation.md](docs/research/09-re-evaluation.md) | November 2026 review of the whole project: keep, freeze, next. `09-findings.md` is its raw appendix. |
| [research/05 to 08](docs/research/) | Earlier adversarial reviews: devil's advocate, sound engine, architecture, ML plan and licences. |
| [research/00 to 04](docs/research/) | The original survey and concept. Superseded. |

Also at the top level: `CLAUDE.md` (project rules and conventions) and `LICENSES.md` (licence register for code, models and data).

## Licence

GPL-3.0-or-later. See [LICENSE](LICENSE); third-party components and datasets are recorded in [LICENSES.md](LICENSES.md).
