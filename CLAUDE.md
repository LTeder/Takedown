# Takedown

Open-source (GPL-3.0-or-later) tool: beatbox, hum or breathe into a mic and get designed electronic drum and texture sounds in the SOPHIE / Death Grips / JPEGMAFIA / Aphex Twin palette, plus MPE MIDI of the reading. The take is a seed and a conductor, not a score. For now the product is the workbench, a local page over Python sound worlds; the Rust pipeline is a frozen library and Rust work is paused (`docs/PLAN.md`). Built by Logan (founder, plays piano, uses Reaper on Windows and macOS) with Claude.

## Read first

- `docs/STATUS.md`: where things stand now (what works, the numbers, open problems).
- `docs/PLAN.md`: the plan, and the authority. Where another doc conflicts with it, the plan wins, except a `docs/DECISIONS.md` entry dated after the plan's last revision, which wins until the plan is revised to match. Read its milestones before starting work and its Later and Not doing lists before proposing a feature.
- `docs/DECISIONS.md`: the decisions in force that the code does not explain, grouped by topic.
- `docs/LISTENING.md`: what the founder's listening has taught and how to run a listening test; read it before making anything for him to hear.
- `docs/design/core-types.md`: the spec of the `core` types and the render contract; read the relevant section before changing either.
- `research/README.md`: the Python evaluation harness and the sound sketches in `research/sketches/`.

## Hard rules

- In the Rust pipeline, the renderer never sees notes. Backends take a `ControlTrack` only; the lens compiles everything.
- In the Rust pipeline, one object, two outputs: audio and MPE `.mid` describe the same performance and round-trip.
- A sound world reads the immutable take and is reproducible from the take's hash, its reading and world settings, its seed and the code that made it. Its `.mid` is an export of the reading, with no round-trip promise.
- Shipped rendering is block-size invariant. Backends implement the hooks in `render::contract` (`prepare`, `reset`, `cell`, `trigger`, `run`) and only the contract's driver calls them; smoothing is a function of absolute sample index.
- Evidence is parameter-free observation; anything a slider changes is lens work.
- Seeds are a tree; noise is counter-based. Edits are time-anchored, never index-anchored.
- Nothing allocates on the audio thread.
- Mangle (drive, fold, crush, filter scream, pitch envelope, transient shaping, ring-mod) is synthesis and lives per voice. Reverb, delay, compression, OTT and EQ belong to the DAW. No global effects bus.
- Licence register in `LICENSES.md` from commit one. No code copied from Surge XT (reference only). The licence and block-size rules bind what ships; a sketch tool may run a program or weights that could not ship, recorded in the register, with nothing of theirs copied into the repo. Prefer models trained on clean, redistributable data and record provenance; pretrained checkpoints are allowed when the founder judges them fine.
- No sample library, no cloud, no telemetry, no looper/layers/piano roll in the app, never AAX.

## Conventions

- Cargo workspace; crates under `crates/`: core, evidence, render, drums, cli, and midi (a stub until its milestone). The window app returns as a crate when its milestone starts. Research and eval in `research/` (uv-pinned Python, mir_eval). Models, when any exist, in `models/` with blake3 hashes.
- CI builds and tests on Windows and macOS. Weekly `cargo update` canary.
- Git-pinned dependencies for mi-plaits-dsp, nice-plug and egui-baseview. Pin to commits, not branches.
- Control rate is 200 Hz, fixed. Audio time is integer samples at capture rate.
- Property tests for: sample↔control mapping, block-size invariance, chunked-equals-monolithic render, seed-tree independence.
- Reaper 7.x is the only test host until the plugin milestone. The plugin (nice-plug VST3 + CLAP) comes after the window app and the CLI.
- Clippy clean, `cargo fmt`, no `unsafe` without a comment saying why.
- The Rust toolchain is pinned in `rust-toolchain.toml` to the latest stable release, and local builds and CI both use the pin. Bump it soon after each stable release, fixing any new clippy lints in the same commit; the founder prefers staying current over staying put.
- All JSON writes go through `core::project::json`, which writes every `f32` so it reads back exactly. Versioned files are read through `core::migrate::load`, which checks the version and refuses repeated keys. Never decode typed values from a `serde_json::Value`: it reads `f32` through `f64` and keeps only the last of repeated keys.
- Evaluation output (CSVs, scoreboards, plots, renders) goes to `research/out/`, which is gitignored.
- The pipeline (a take in, designed audio and an MPE `.mid` out, in Rust) exists and is a frozen library; Rust work (ports, the app, the plugin) is paused. Sound is made as sound worlds, synthesis models that read the whole take offline (`research/sketches/world_*.py`), and shaped by the founder in the workbench (`research/sketches/workbench.py`). No new knobs on a world. `core` and the render contract are frozen until a real voice, lens or app needs a change.
- Sketches are verified to a budget: not broken and audibly different. Byte parity, mutation and soak testing are for sound the founder has kept and for code that ships. Each milestone still ends in something the founder can open: renders of his takes, or numbers he can check against a sketch.
- Claude cannot hear, so it checks sound by measurement and says "measured, not heard". A correctness check (a port, a parity) is settled by measurement and reported, never sent to the founder as a listening test. A listening test states its question and what each answer would change.

## Notes and commits

- Notes are kept for what they do for future work, not as a record of what happened. Name things by what they are or test (a listening test by its question, a milestone by its deliverable), never by sequence ("week 0", "round 4", "session 3"). No commit SHAs in docs.
- Edit in place: `docs/STATUS.md` holds the current state only; `docs/DECISIONS.md` gets an entry whenever you make a call the code does not explain, and an entry that stops being true is edited or deleted, not contradicted by a new one. Git keeps the history.
- One commit per feature, scoped to what it does. Fold a fix into the commit it fixes before pushing; avoid commits that revert or patch the one before. Never rewrite pushed history on `main` without the founder's say; prepare it on a branch.

## Do not propose

JUCE or C++ shells, samplers, cloud or subscription features, note-transcription accuracy as a product goal, DAW-like features, commercial licensing, GPU on the real-time path.
