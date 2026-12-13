# Takedown

Beatbox, hum or breathe into a mic and get designed electronic drum and texture sounds, plus an MPE `.mid` of the same performance. Open source, GPL-3.0-or-later, Rust. Early: no release, and the full path from a take to sound is not yet in Rust.

Two facts to know first:

- Every sound so far comes from one 179 s take of the founder's. It is not in the repo.
- Claude cannot hear. It checks sound by measurement and says so; the founder judges by ear.

## The pipeline

```
take (WAV)
  -> evidence     built      crates/evidence   pitch, voicing, loudness, brightness, onsets per 5 ms frame
  -> lens         built      crates/lens       hits, roles, tempo, the loop, the hum's key and a bassline
  -> ControlTrack built      crates/core       the one object both outputs come from
  -> voice        Formula    crates/drums      designed sound; Formula is the first Rust voice
  -> WAV          built      takedown render take.wav
  -> MPE .mid     built      crates/midi       beside the WAV, from the same track
```

## What runs today

Build the `takedown` binary with `cargo build --release -p takedown-cli` (it lands in `target/release/`). Analyse a take:

```bash
takedown analyze take.wav --frames frames.csv --onsets onsets.csv
```

This writes the per-frame evidence CSV and every onset candidate. Without `--frames`, the frame CSV goes to stdout. The usage line is printed for any unknown option.

Render a take:

```bash
takedown render take.wav [--out loop.wav] [--bars 4|8|16] [--variant as-played|half-time|double-time|fill]
```

This finds the take's beat, loop, hum and bassline and plays one loop of the Formula voice (bytebeat on the 16th grid), as a mono 32-bit float WAV at the take's rate, made to be looped, and the same loop as MPE MIDI beside it (`take-takedown.mid`: drum hits on GM keys 36, 38 and 42 with velocity and CC74 brightness, the bass as MPE notes, at the loop's tempo), so a drum rack or a synth can play the performance instead. The default output is `take-takedown.wav` beside the take. No Python is involved. It needs a beatboxed stretch of 4 s or more with a steady groove; the hum, if there is one, becomes the bass. `double-time` is the variant the founder liked best in the sketches; `half-time` and `fill` have not been heard.

See what the lens found in a take:

```bash
cargo run --release -p takedown-lens --example loop -- take.wav [--bars 8] [--json loop.json]
```

It prints the hits by role, tempo, swing, the snare and hat split, the pattern and fill as grids, and the hum's key, notes and bass plucks.

The Python sketches also render a take to listening pages: the whole take replayed, an eight-bar loop through several palettes, and the take as a 41-bar piece. Open the page's `index.html` and judge by ear.

Not built: the window app, the plugin.

## Build and test

The toolchain is pinned in `rust-toolchain.toml` (1.100.1, with rustfmt and clippy); rustup installs it on first use. CI (`.github/workflows/ci.yml`) runs fmt, clippy, build and test on macOS and Windows.

```bash
cargo build --release -p takedown-cli
cargo test --workspace
cargo clippy --workspace --all-targets -- -D warnings
cargo fmt --check
```

## Glossary

| Term | Meaning |
|---|---|
| take | One recording: the mouth, as a WAV. |
| evidence | What the analyser observes in a take, with no tunable parameters: pitch, voicing, loudness, brightness, breathiness, onset candidates. |
| lens | The step that turns evidence into a performance (hits, phrases, bass) under the user's settings. It compiles everything; the renderer never sees notes. |
| ControlTrack | The 200 Hz control data a voice renders from. Audio and `.mid` both derive from it. |
| hit | One percussive event from the mouth, with a role (kick, snare, hat), loudness, brightness and length. |
| gate span | A stretch of time during which a gate is open, such as a held tone or a note. |
| voice | A render backend: the synthesis that turns a ControlTrack into audio. Formula is the first. |
| palette | A sketch's sound world: formula, prepared, pulsar, breath and chaos in `research/sketches/palettes/`, plus the whole-take replay's rubber, crushed and struck. |
| Formula | The first Rust voice: bytebeat (an integer formula of a sample counter, played as 8-bit audio) clocked so the counter's bits fall on 16th notes. It plays the loop's hits and a bass from the hum. |
| 16th grid | The loop's sixteenth-note slots at the performed tempo and swing; Formula places every event on one. |
| variant | A dice roll that changes the arrangement, for example as played, double-time or half-time. |
| mangle | Drive, fold, crush, filter scream, pitch envelope, transient shaping and ring-mod. It is synthesis and lives inside each voice. |

## Layout

Crates in `crates/`:

| Crate | Role |
|---|---|
| `core` | Canonical types: time, ids, takes, evidence, control tracks, projects, the seed tree. |
| `evidence` | Parameter-free analysis on the 200 Hz control grid. |
| `render` | The render contract: backend hooks, the driver, offline render. |
| `lens` | From a take's evidence to hits, roles, tempo, the loop, the hum's key and a bassline. |
| `drums` | Drum and texture voices behind the render contract. Formula is the first, bit-exact against its Python sketch. |
| `midi` | MPE `.mid` writer and reader for a control track. |
| `cli` | The `takedown` command: `analyze` and `render`. |

`research/` holds the Python evaluation harness (scoring against public datasets), the sound sketches and the listening tools; output goes to `research/out/`, which is gitignored. Python never runs inside Takedown.

Docs:

| File | Purpose |
|---|---|
| [docs/PLAN.md](docs/PLAN.md) | The plan: decisions, principles, architecture, milestones. |
| [docs/STATUS.md](docs/STATUS.md) | Current state, numbers, open findings, what comes next. |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Decisions in force, by topic. |
| [docs/LISTENING.md](docs/LISTENING.md) | What the founder's listening has taught, and how to run a listening test. |
| [docs/design/core-types.md](docs/design/core-types.md) | Spec of the core types and the render contract. |
| [docs/RECORDING-PROTOCOL.md](docs/RECORDING-PROTOCOL.md) | How to record a take for evaluation. |
| [LICENSES.md](LICENSES.md) | Licence register for code, models and data. |
| [CLAUDE.md](CLAUDE.md) | Rules for Claude sessions. |

## Licence

GPL-3.0-or-later. See [LICENSE](LICENSE).
