# Takedown

Beatbox, hum or breathe into a mic and get designed electronic drum and texture sounds, plus an MPE `.mid` of the same performance. Open source, GPL-3.0-or-later, Rust. Early: no release, and the full path from a take to sound is not yet in Rust.

Two facts to know first:

- Every sound so far comes from one 179 s take of the founder's. It is not in the repo.
- Claude cannot hear. It checks sound by measurement and says so; the founder judges by ear.

## The pipeline

```
take (WAV)
  -> evidence     built      crates/evidence   pitch, voicing, loudness, brightness, onsets per 5 ms frame
  -> lens         in part    crates/lens       hits, roles, tempo, the loop; hum and bass come next (docs/PLAN.md)
  -> ControlTrack built      crates/core       the one object both outputs come from
  -> voice        Formula    crates/drums      designed sound; Formula is the first Rust voice
  -> WAV          built      (from a Python export today)
  -> MPE .mid     not built  crates/midi       stub
```

## What runs today

Build the `takedown` binary with `cargo build --release -p takedown-cli` (it lands in `target/release/`). Analyse a take:

```bash
takedown analyze take.wav --frames frames.csv --onsets onsets.csv
```

This writes the per-frame evidence CSV and every onset candidate. Without `--frames`, the frame CSV goes to stdout. The usage line is printed for any unknown option.

Find the loop in a take with the Rust lens (a measuring tool until `takedown render take.wav` exists):

```bash
cargo run --release -p takedown-lens --example loop -- take.wav [--bars 8] [--json loop.json]
```

It prints the hits by role, tempo, swing, the snare and hat split, and the pattern and fill as grids.

Render the Formula voice:

```bash
takedown render EXPORT.json --voice formula --out X.wav [--cycles N] [--last-cycle] [--no-dc-block]
```

`EXPORT.json` is written by `research/sketches/formula_export.py` from a loop that `research/sketches/loop.py`, or the Rust lens through `research/sketches/lens_compare.py --pickle`, finds in a take. So the render input still passes through Python until the pipeline milestones land. `crates/drums/tests/fixtures/formula.json` is a parity test fixture, not an export; feeding it to `render` fails. The exact commands are in [research/README.md](research/README.md). Without the founder's take, `loop.py` needs some beatbox take with a steady groove; an AVP improvisation (fetched by `research/fetch_data.py`) is the nearest public stand-in, not yet tried.

The Python sketches also render a take to listening pages: the whole take replayed, an eight-bar loop through several palettes, and the take as a 41-bar piece. Open the page's `index.html` and judge by ear.

Not built: a Rust path from a take to sound, the MIDI writer, the window app, the plugin.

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
| `drums` | Drum and texture voices behind the render contract. Formula is the first, bit-exact against its Python sketch. |
| `midi` | MPE writer and parser. A stub with one doc line. |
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
