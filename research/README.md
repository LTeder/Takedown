# research/

Python for evaluating the Rust analysers and for sketching sounds before they are written in Rust. Python never runs inside Takedown. `eval/` only scores what the `takedown` CLI writes, so the numbers stay comparable with the MIR literature (mir_eval). `sketches/` is throwaway design work; the Rust render path still takes its input from `sketches/formula_export.py` until the pipeline milestones land.

## Setup

```bash
cd research
uv sync
uv run python fetch_data.py
```

`uv sync` builds `.venv/` from `uv.lock` (Python 3.13, mir_eval 0.8.2). `fetch_data.py` downloads the datasets below into `data/` (gitignored), checks size, MD5 and SHA-256, and unpacks each into its own directory. It is idempotent; `--force` re-downloads.

| Dataset | Zenodo | Licence | Contents | Use |
|---|---|---|---|---|
| Vocadito | [5578259](https://zenodo.org/records/5578259) | CC BY 4.0 | 40 solo vocal excerpts, 44.1 kHz mono, f0 at ~5.8 ms hop, notes from two annotators | f0 and voicing (RPA, RCA, VR, VFA) |
| AVP | [3245959](https://zenodo.org/records/3245959) | CC BY 4.0 | 28 participants, beatbox hits and improvisations, 44.1 kHz mono, onset times with labels | Onset F1 at ±25 ms; later, hit classification |

```
data/archives/         the verified zips
data/vocadito/zenodo_data/{Audio,Annotations/F0,Annotations/Notes}
data/avp/AVP_Dataset/{Personal,Fixed}/Participant_N/PN_<Kind>_<Set>.{wav,csv}
```

MIR-1K, MedleyDB-Pitch and MDB-stem-synth may only be used locally and are not fetched; `LICENSES.md` has the register.

## Scoring

```bash
cargo build --release -p takedown-cli
cd research
uv run python eval/score.py vocadito   # pitch: RPA, RCA, voicing recall, false alarm, OA
uv run python eval/score.py avp        # onsets: F1/P/R at ±25 and ±50 ms, recall by hit label
uv run python eval/score.py avp --gain-db -20   # the same, on copies of every file scaled by -20 dB
```

Both batch modes take `--bin` (default `target/release/takedown`). `--gain-db G` writes the scaled copies as 32-bit float, so nothing is quantised, and puts the output under `out/avp<G>dB/` (for example `out/avp-20dB/`). Onsets are found relative to the take's own noise floor (`evidence::floor`), so scores should not move with input gain; this is the check. Numbers: `docs/STATUS.md`.

Each batch mode runs `takedown analyze` on every file, writes the CSVs under `out/<dataset>/csv/` and a scoreboard (`scoreboard.json`, `scoreboard.md`) under `out/<dataset>/`. Single files:

```bash
uv run python eval/score.py pitch  FRAMES.csv REF_F0.csv
uv run python eval/score.py onsets ONSETS.csv REF.csv --window 0.025 [--threshold 1.5]
```

Pitch follows the MIREX convention: frames the decoder calls unvoiced still report their held pitch as a negative frequency, so RPA and RCA measure the pitch track independently of the voicing decision. Onset scores pool true positives, estimates and references over all files (`F`) and also average per-file F (`F_macro`). `--threshold` re-picks candidates by strength alone, without the refractory and continuation rules of the default pick, so threshold sweeps need no re-analysis.

## Checking a take by ear

```bash
uv run python eval/listen.py TAKE.wav --zoom 55:61 --zoom 118:128
```

For takes with no annotation, such as the founder's. Runs `takedown analyze` and writes to `out/listen/<take>/` (`--out` changes it; `--bin` picks the CLI): `frames.csv`, `onsets.csv`, a plot (`check.png`: picked onsets over the waveform and the decoded pitch, for the whole take and each `--zoom START:END` in seconds) and two stems with the take's length and rate. `onset-clicks.wav` has a blip per picked onset; `pitch-sine.wav` has a sine on the voiced f0. Put both under the take in a Reaper project and listen for clicks with no hit, hits with no click, and a sine that jumps or sounds where nothing is sung.

## Sound sketches

Python that designs sounds from a take, to find out what is worth writing in Rust. It needs the CLI built (`cargo build --release -p takedown-cli`) and runs from `research/`. Output goes to `out/sketches/`. In the commands, `TAKE.wav` stands for a take, and output folders are named after its file name: the founder's first take is `01-261109_1228` (`data/golden/takedown0.wav` is the same file), and `out/sketches/01-261109_1228/original.wav` is a listening copy of it (normalised and soft-clipped, so not an input). Claude cannot hear: `measure.py`, `diversity.py` and `sections.py` check by measurement, and say nothing about whether a render sounds good.

**`sketches/render.py`: whole-take replay.** Plays the take through three palettes (rubber, crushed, struck, defined in `sketches/sketch.py`) with three variants each.

```bash
uv run python sketches/render.py TAKE.wav [--rolls 3] [--palettes crushed ...] [--out DIR] [--bin PATH]
open out/sketches/TAKE/index.html
```

One row of the page is a control: the same hit times with every hit's loudness, brightness, length and role swapped for another hit's. If the control sounds as good as the real render, the performance is not coming through. Roles (kick, snare, hat) are guessed without teaching, so some are wrong; `docs/DECISIONS.md` (Hit roles) has the accuracy against AVP. Levels are matched to -16 LUFS, with no bus effects, in mono.

**`sketches/loop.py`: take to an 8-bar loop.** Finds the tempo and swing of the beatboxed stretches, takes the tightest two bars as the pattern and another two as a fill, names the snare by what lands on beats 2 and 4, and turns the most melodic hummed phrase into a bass in its key that plucks on the kicks. It renders `--bars` 4, 8 or 16 through each palette, next to your own sounds re-sequenced into the same loop. Loops wrap: tails past the last bar ring into the first on repeat.

```bash
uv run python sketches/loop.py TAKE.wav                        # every palette, 2 variants each
uv run python sketches/loop.py TAKE.wav --palettes crushed prepared --rolls 3
uv run python sketches/loop.py TAKE.wav --from-loop out/sketches/TAKE-loop/loop.pkl \
    --out out/sketches/TAKE-ideas --palettes crushed:1 prepared:2 formula:2 chaos:2 breath:2 pulsar:2
```

`--palettes NAME[:ROLLS]`; the default output is `out/sketches/TAKE-loop/` and it writes `loop.pkl`. The third command rebuilds the six-ideas pool without chirp, whose palette was removed: five palettes (prepared, formula, chaos, breath, pulsar) with two variants each, next to the crushed reference. Variants are dice rolls that change the arrangement. The modules in `sketches/palettes/` are formula (as played / double-time), pulsar (as played / double-time), prepared (as played / half-time), breath (as played, the pad / double-time) and chaos (half-time / as played). A palette can also render the whole loop itself.

**`sketches/form.py`: the take as a piece.** Labels every frame of the take (beat, hum, whistle, noise, gap) from the evidence, joins the labels into sections, gives each whole bars, and builds each section's material. Beat sections bring their own pattern from that part of the take, chosen for groove rather than density (`groove` in `form.py`). Hums, whistle and noise become abstract sections in each palette's world (`render_section` in the palette). The default is about 36 bars (`--bars`); this take comes to 41.

```bash
uv run python sketches/form.py TAKE.wav --palettes breath:1 formula:2 pulsar:2 prepared:2 chaos:2 \
    --piece "mix=beat:formula:2/pulsar:2;hum:breath:1;whistle:prepared:2;noise:chaos:2" --out out/sketches/TAKE-piece
```

`--palettes NAME[:LEAD]` makes one piece per palette. `--piece "NAME=KIND:PAL[:ROLL][/PAL[:ROLL]];..."` names a palette and variant for each kind of section; `/` alternates palettes between beat sections. `--from-form FORM.pkl` reuses a saved form; `--only` renders some kinds (`beat`, `hum`, `whistle`, `noise`) and leaves the rest silent. It writes `<piece>.wav`, `mouth.wav` (your own material in the same form), `form.pkl`, `form.json`, `piece_loop.pkl` and `index.html`.

**`sketches/formula_export.py`: bridge to the Rust Formula voice.** Writes one variant's hits and bass plucks per 16th slot, with its settings, as JSON for the Rust voice's `render_export` example (`takedown render take.wav` arranges the loop in Rust and needs no export; the export stays for parity). It also saves the sketch's own render: the byte stream before the DC blocker (`.ref-bytes.npy`), after it (`.ref-blocked.npy`), and `python-<roll>.wav` at listening level.

```bash
uv run python sketches/formula_export.py out/sketches/TAKE-loop/loop.pkl --roll 2 --out out/sketches/rust-formula
cargo run --release -p takedown-drums --example render_export -- out/sketches/rust-formula/formula-2.json \
    --out out/sketches/rust-formula/rust-2.wav --last-cycle
uv run python sketches/formula_export.py --compare out/sketches/rust-formula/formula-2.json out/sketches/rust-formula/rust-2.wav
uv run python sketches/formula_export.py --fixture ../crates/drums/tests/fixtures/formula.json
uv run python sketches/formula_export.py out/sketches/TAKE-loop/loop.pkl --page out/sketches/rust-formula/gate \
    --ref out/sketches/TAKE-loop/mouth-kit.wav
```

`render_export` writes a mono 32-bit float WAV. `--cycles N` (default 2) sets how many loops the track holds; the first only primes the voice's wrapping state. `--last-cycle` writes the loop the sketch renders, and `--no-dc-block` writes the exact 8-bit bytes. `--compare` reports parity: with `--raw` (a `--no-dc-block` render) it counts equal bytes; without it, it gives the difference after 0.2 s, a listening copy and a spectrogram PNG. `--fixture PATH` rewrites the committed test fixture from a synthetic loop (the path above is the one the Rust tests read): run it after changing `palettes/formula.py` or the exporter, then `cargo test -p takedown-drums` says whether the voice still matches. `--page DIR` builds the Formula port check page: the Rust voice, the Python sketch and a shuffled-hits control, blind. Parity is a measurement; the page is not needed to settle it.

**`sketches/lens_fixture.py` and `sketches/lens_compare.py`: the Rust lens against the sketches.** `lens_fixture.py` synthesises a beatboxed take from a counter hash, runs this folder's lens (`render.py`, `loop.py`) on it step by step and writes `crates/lens/tests/fixtures/lens.json`; run it after changing either, then `cargo test -p takedown-lens`. `lens_compare.py` runs both lenses on a real take and prints where they agree; `--pickle` writes the Rust-found loop and its Rust bassline for `formula_export.py`.

```bash
uv run python sketches/lens_fixture.py
cargo run --release -p takedown-lens --example loop -- TAKE.wav --json out/sketches/lens-compare/rust.json
uv run python sketches/lens_compare.py TAKE.wav out/sketches/lens-compare/rust.json \
    [--sketch-loop out/sketches/TAKE-loop/loop.json] [--pickle out/sketches/lens-compare/rust-loop.pkl]
uv run python sketches/formula_export.py out/sketches/lens-compare/rust-loop.pkl --roll 2 --out out/sketches/lens-compare
```

**`sketches/world_*.py`: sound worlds.** Synthesis models the take plays, offline: no grid, loop or notes unless a world chooses one (`docs/DECISIONS.md`, "Sound comes from synthesis models the take plays"). Each renders the same four stretches of the takes in `data/golden/` (cut by `worlds_material.py`; `world_router.py` cuts the same times itself) plus a longer stretch of its own, takes the evidence from `takedown analyze`, and writes WAVs and a `notes.md` (technique, settings, measurements) to `out/sketches/worlds/<world>/`, with work files and spectrograms under `_work/` and `_png/` there.

- `world_strings.py`: 16 waveguide strings, 4 played and 12 sympathetic, bowed by the hum (or blown as a reed), struck by the hits, buzzing on obstacles; runs at 192 kHz.
- `world_loom.py`: 4 to 8 coupled waveguide loops tuned to the hum and held near the edge of howling; the take's bands excite them, each hit bends them; `draws/` and a shuffled-hit control per stretch.
- `world_router.py`: the take cut where it changes, each section given a different engine (struck modes, bowed modes, FM, re-tuned partials, chord clouds, grain swarms) in its own timing.
- `world_modal_fit.py`: each hit refitted as up to 24 damped modes plus a noise residual, then pushed toward other materials. Did not pass review: it stays close to the take's own spectrum.

`worlds_page.py` builds the sound-worlds listening page from `worlds.html`: one section per stretch, the take first, about five worlds after it, blind per section, verdicts tallied by world in the copy-out. Every file is levelled to -16 LUFS (stereo by its mid channel).

They need the release CLI (`cargo build --release`) and the founder's takes, `data/golden/takedown0.wav` and `takedown1.wav` (gitignored).

```bash
uv run python sketches/worlds_material.py
uv run python sketches/world_strings.py    # likewise world_loom, world_router, world_modal_fit; each takes 25 to 90 s
uv run python sketches/worlds_page.py      # then open out/sketches/worlds/page/index.html
```

**`sketches/workbench.py`: the workbench.** A local page for shaping sounds: pick a take from `data/golden/`, record one in the browser or load a WAV (both saved to `data/takes/`, gitignored), crop it to 2 to 90 s, choose how it is read (speed, transpose, and quantise to a grid with a strength, a swing and a found or tapped tempo; `take_prep.py`), then render it through one of three worlds with that world's knobs, starting points and variation seed. It plays the raw stretch, the take as read, the render and the one before on one clock and at one loudness (switching keeps the moment, also across a speed or crop change), with a click on each hit and a sine on the pitch the world hears, drawn with the grid and where quantise moved each hit. Record again (R) counts in, records 5 s, renders it with the settings on screen and plays the render once, then goes round again until stopped. Surprise me and Nearby search a world. Nearby steps around the newest keep in the world (a kept render or a saved preset; the last render until there is one) by a measured distance, a little, some or a lot (0.1, 0.2, 0.4, where 1.0 is a typical pair of his renders), aiming each step by how far the last one landed from the keep rendered on the reading on screen; a Surprise or Nearby render that measures as the same as one already heard (under 0.06) is skipped and drawn again, up to three times. Renders worth keeping are copied to `out/workbench/kept/` (K), each with the reading as MIDI (`.mid`: hits on General MIDI drum keys, hummed notes) and, where the lens finds kicks, the kick layer (`.kick.wav`: a click and a sub tuned to the key on every kick, also playable under any render); knob settings worth reusing are saved as presets. `reading.py` holds the reading, the layer and the MIDI writer.

For a track, set a tempo, a key and a length above the reading's sliders. The take is played at the speed that brings its tempo (found, typed or tapped, counted in half or double time) to the track's; with a length it is cut to whole 4/4 bars from the beat nearest the crop's start, and the world gets two seconds of room tone after the last bar to ring out over (the second faded to silence). Playback loops on the bars. Fit to key transposes so the key you hum in becomes the track's key or its relative. A kept render of whole bars also gets `.loop.wav`, the bars with the whole tail folded onto the start, and a kept file is named from the render itself: its tempo and bars when it was made for a track, and the key its hum reads in. `--export DIR` also copies each kept render's sound files (render, MIDI, kick layer, loop) to a folder of your choosing, and unkeeping removes them; add that folder (or `out/workbench/kept/`) as a shortcut in Reaper's Media Explorer once, and kept renders show up there. `out/workbench/kept/` stays the record the batch reads.

```bash
uv run python sketches/workbench.py        # then open http://127.0.0.1:8790 (it serves only this machine); --out DIR writes elsewhere, --export DIR copies keeps there
```

- Every world module exposes `SPEC` (its knobs: label, plain-words help, range and taper; one choice knob for its starting instrument; its named starting points) and `render(wav, knobs, seed)`; `world_api.py` defines both and caches the analysis by content. A starting point renders exactly what the world's command line renders for that setting.
- Each world renders once at start so its compiled code is warm; a 25 s stretch then renders in 0.2 to 3.5 s. Renders run one at a time and are cached by take, settings and the world's code under `out/workbench/renders/`; prepared takes under `out/workbench/prepared/`.
- `uv run python sketches/take_prep.py --check` checks quantise and swing on a synthetic take (no takes or CLI needed).
- Renders have their DC taken out (a 5 Hz one-pole high-pass) before they are levelled to -16 LUFS.
- What the founder does is the data: `out/workbench/session.jsonl` logs every render (world, starting point, knobs, seed, take, reading), keep, preset and note; kept renders are copied to `out/workbench/kept/`; presets are JSON in `out/workbench/presets/<world>/` (`"format": "takedown-preset"`, version 1).

**`sketches/batch.py`: the overnight batch and its sheet.** Thousands of renders of the takes in `data/golden/` with random reading and world settings (every knob anywhere on its slider, as Surprise me), each checked for measurable failures and measured, keeping only settings, failures and features under `out/workbench/batches/NAME/` (the audio is rendered in scratch folders emptied as it goes). Then a blind sheet: 24 renders picked for spread and 24 at random from the same pool of renders that did not fail, rendered again into the workbench and shuffled into `out/workbench/sheets/NAME.json`. The workbench lists it under Sheets in the Renders panel, numbered, without saying which half a render came from; the founder keeps what he would use, and `--tally` counts his keeps by half. Once he has keeps, `--near-keeps` draws two thirds of the renders as Nearby steps from them (the keep's take, reading, world and variation, every knob moved) and makes a sheet two thirds near his keeps (none a near-duplicate of its keep) and a third at least a typical pair from every keep. About 8,700 renders an hour at three at a time on this machine when nothing else runs. Ctrl-C stops it, keeps the renders in flight and makes the sheet; a stopped batch resumes under the same name.

```bash
uv run python sketches/batch.py --hours 8          # --jobs 3, --name overnight-DATE, --seed 1, --count N, --per-half 24
uv run python sketches/batch.py --tally NAME       # after the founder has been through the sheet
uv run python sketches/batch.py --hours 8 --near-keeps   # once he has keeps
```

`audition.py` holds what the search measures: `features` and `distance` (diversity.py's timbre and motion, on a scale fixed so that 1.0 is the median pair of the founder's first 110 workbench renders), `failures` (mostly silent, clipped, DC, the take with an effect on it), `NEAR_DUPLICATE` (0.06: closer than 93% of the single-knob moves he made by hand) and `spread` (greedy farthest-point). `uv run python sketches/audition.py --calibrate [DIR]` prints the scale from a set of renders.

**`sketches/scan.py`: one knob at a time.** Every continuous knob at 13 points of its travel, all else held, at the founder's keeper (a preset) and at every starting point on his keeper's beatbox stretch and a hum stretch (3,123 renders, about 20 minutes at four at a time): each knob's band around his setting, its sensitivity, its Nearby scale and whether it is flat everywhere, into `out/workbench/scan/report.json`. `--replay` measures the renders his session log names for failures and near-duplicates.

**Measurement tools.**

```bash
uv run python sketches/measure.py out/sketches/TAKE-loop [NAME ...] [--loop LOOP.pkl] [--png FILE]
uv run python sketches/diversity.py out/sketches/TAKE-loop out/sketches/TAKE-ideas --skip mouth-kit --pick 6
uv run python sketches/diversity.py DIR... --pair A B
uv run python sketches/sections.py out/sketches/TAKE-piece/form.pkl out/sketches/TAKE-piece/{mouth,mix,formula}.wav --png look.png
```

- `measure.py` gives numbers per render in a loop folder; its docstring explains the columns. They catch broken, smeared or performance-deaf renders.
- `diversity.py` measures how unlike each other renders are, by timbre (MFCC Gaussians, Mandel and Ellis 2005) and motion (fluctuation patterns, Pampalk 2006). `--pick K` chooses the K renders most unlike each other; `--pair A B` prints one distance. Its docstring explains the scale.
- `sections.py` measures a piece section by section (level, balance, events per second, whether the render follows the sung notes) and draws each section with the notes on top. `--kinds hum whistle noise` limits it.

Other files in `sketches/`: `sketch.py` (DSP helpers and the replay's three palettes), `take_prep.py` (reading a take for the workbench), `world_api.py` (the worlds' knob interface), `workbench.html` (its page), `precheck.py` (analyses a take through the CLI; its older MIDI pre-check also lives there), `page.html` (the listening page template; `worlds.html` is the sectioned one).

## Opening a listening page

Open `index.html` from disk (`open out/sketches/TAKE-loop/index.html`); switching and seeking work that way, and the pages preload all their audio. If a page has to be served, the server must answer HTTP range requests or seeking breaks; Python's `http.server` does not (tested with 3.13).
