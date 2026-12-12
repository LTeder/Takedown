# Takedown

Open-source (GPL-3.0-or-later) Rust tool: beatbox, hum or breathe into a mic and get designed electronic drum and texture sounds in the SOPHIE / Death Grips / JPEGMAFIA / Aphex Twin palette, plus MPE MIDI describing the same performance. Built by Logan (founder, plays piano, uses Reaper on Windows and macOS) with Claude.

## Read first

- `docs/STATUS.md` is where the project stands: what is done, the latest numbers, open findings, what comes next.
- `docs/design/core-types.md` specifies the `core` types and the render contract; read the relevant section before changing either.
- `docs/MASTER-PLAN.md` is authoritative. Where any other doc conflicts with it, the master plan wins, except a `docs/DECISIONS.md` entry dated after the plan's version, which wins until the plan is revised to match.
- `docs/DECISIONS.md` is the append-only decisions log; add an entry whenever you make a call the code does not explain.
- `docs/LISTENING-ROUNDS.md` is the listening-round protocol and the log of the founder's verdicts; read it before preparing or reporting a round.
- `docs/research/10-feature-scope.md` is the scoped feature list (instrumentation, effects, UI, capability, workflow); read it before proposing a feature.
- `research/sketches/` holds the throwaway Python sound sketches the listening rounds are made from; `research/README.md` covers the evaluation harness.
- `docs/research/09-re-evaluation.md` (November 2026) is the latest review of the whole project: what to keep, what to freeze, what comes next. `docs/research/05`–`08` are earlier adversarial reviews; `06` (engine), `07` (types and threading) and `08` (DSP recipes, licences) hold detail the plan refers to. Open sections on demand. `docs/research/00`–`04` are the original survey and are superseded. Research docs are expected to rot; the maintained rules are CLAUDE.md, MASTER-PLAN.md, LICENSES.md and DECISIONS.md.

## Hard rules

- The renderer never sees notes. Backends take a `ControlTrack` only; the lens compiles everything.
- One object, two outputs: audio and MPE `.mid` describe the same performance and round-trip.
- Rendering is block-size invariant. Backends implement the hooks in `render::contract` (`prepare`, `reset`, `cell`, `trigger`, `run`) and only the contract's driver calls them; smoothing is a function of absolute sample index.
- Evidence is parameter-free observation; anything a slider changes is lens work.
- Seeds are a tree; noise is counter-based. Edits are time-anchored, never index-anchored.
- Nothing allocates on the audio thread.
- Mangle (drive, fold, crush, filter scream, pitch envelope, transient shaping, ring-mod) is synthesis and lives per voice. Reverb, delay, compression, OTT and EQ belong to the DAW. No global effects bus.
- Licence register in `LICENSES.md` from commit one. No code copied from Surge XT (reference only). Prefer models trained on clean, redistributable data and record provenance; pretrained checkpoints are allowed when the founder judges them fine (see MASTER-PLAN §7).
- No sample library, no cloud, no telemetry, no looper/layers/piano roll in the app, never AAX.

## Conventions

- Cargo workspace; crates under `crates/` (v0.1: core, evidence, drums, render, midi, cli, app). Research and eval in `research/` (uv-pinned Python, mir_eval). Models, when any exist, in `models/` with blake3 hashes.
- CI builds and tests on Windows and macOS from day one. Weekly `cargo update` canary.
- Git-pinned dependencies for mi-plaits-dsp, nice-plug and egui-baseview. Pin to commits, not branches.
- Control rate is 200 Hz, fixed. Audio time is integer samples at capture rate.
- Property tests for: sample↔control mapping, block-size invariance, chunked-equals-monolithic render, seed-tree independence.
- Reaper 7.x is the only test host until v0.2. Plugin (nice-plug VST3 + CLAP) is v0.2; v0.1 is the eframe standalone plus CLI.
- Clippy clean, `cargo fmt`, no `unsafe` without a comment saying why.
- The Rust toolchain is pinned in `rust-toolchain.toml` to the latest stable release, and local builds and CI both use the pin. Bump it soon after each stable release, fixing any new clippy lints in the same commit; the founder prefers staying current over staying put.
- All JSON writes go through `core::project::json`, which writes every `f32` so it reads back exactly. Versioned files are read through `core::migrate::load`, which checks the version and refuses repeated keys. Never decode typed values from a `serde_json::Value`: it reads `f32` through `f64` and keeps only the last of repeated keys.
- Evaluation output (CSVs, scoreboards, plots, renders) goes to `research/out/`, which is gitignored.
- Sound comes before infrastructure. `core` and the render contract are frozen until a real voice, lens or app needs a change. A work session should end in something the founder can listen to; Claude cannot hear, so it checks sound by measurement and says so.

## Do not propose

JUCE or C++ shells, samplers, cloud or subscription features, note-transcription accuracy as a product goal, DAW-like features, commercial licensing, GPU on the real-time path.
