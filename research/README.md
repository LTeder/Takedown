# research/

Python evaluation harness for the Rust analyzers. Python never runs inside Takedown; it only scores what the `takedown` CLI writes, so the numbers stay comparable with the MIR literature (mir_eval).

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

Layout after fetching:

```
data/archives/         the verified zips
data/vocadito/zenodo_data/{Audio,Annotations/F0,Annotations/Notes}
data/avp/AVP_Dataset/{Personal,Fixed}/Participant_N/PN_<Kind>_<Set>.{wav,csv}
```

## Scoring

```bash
cargo build --release -p takedown-cli
cd research
uv run python eval/score.py vocadito   # pitch: RPA, RCA, voicing recall, false alarm, OA
uv run python eval/score.py avp        # onsets: F1/P/R at ±25 and ±50 ms, recall by hit label
uv run python eval/score.py avp --gain-db -20   # the same, on copies of every file scaled by -20 dB
```

Both batch modes take `--bin` (default `target/release/takedown`). `--gain-db G` writes the scaled copies as 32-bit float, so nothing is quantised, and puts the output under `out/avp<G>dB/` (for example `out/avp-20dB/`). Onsets are found relative to the take's own noise floor (`evidence::floor`, `ANALYZER_VERSION` 2), so scores should not move with input gain; this is the check. Numbers: `docs/STATUS.md`.

Each batch mode runs `takedown analyze` on every file, writes the CSVs under `out/<dataset>/csv/` (gitignored) and a scoreboard (`scoreboard.json`, `scoreboard.md`) under `out/<dataset>/`. Single files:

```bash
uv run python eval/score.py pitch  FRAMES.csv REF_F0.csv
uv run python eval/score.py onsets ONSETS.csv REF.csv --window 0.025 [--threshold 1.5]
```

Pitch follows the MIREX convention: frames the decoder calls unvoiced still report their held pitch as a negative frequency, so RPA and RCA measure the pitch track independently of the voicing decision. Onset scores pool true positives, estimates and references over all files (`F`) and also average per-file F (`F_macro`). `--threshold` re-picks candidates by strength alone, without the refractory and continuation rules of the default pick, so threshold sweeps need no re-analysis.

## Week 0 listening test

```bash
cargo build --release -p takedown-cli
cd research
uv run python sketches/render.py TAKE.wav
open out/sketches/TAKE/index.html    # see "Opening a listening page" below
```

`sketches/render.py` plays a take through three palettes synthesised in `sketches/sketch.py` (rubber, crushed, struck), three dice rolls each (`--rolls`, `--palettes`, `--out`, `--bin`), and writes them with a listening page to `out/sketches/<take>/`. It is throwaway Python: the first sound in the project, built to find out whether sounds designed here and driven by a mouth are exciting before the Rust engine exists. Both files' docstrings say how a take becomes hits and a phrase, and what each voice is.

**Listening.** Open `index.html` (see "Opening a listening page"). One transport plays the take or any render; click a row or press its number to switch without losing your place, space to play and pause, arrows to skip. "Blind" hides the names and shuffles the order. Mark each render (would use, close, no), tick the ones you could not have made another way, write notes, and "Copy verdict" gives text to paste back. One row is a control: the same hit times with every hit's loudness, brightness, length and role swapped for another hit's. If the control sounds as good as the real render, the performance is not coming through.

**What it is not.** No bus effects, mono, and levels matched to -16 LUFS for fair comparison; judge it in a session with your usual master chain as well. Roles (kick, snare, hat) are guessed without teaching, so some are wrong; `docs/STATUS.md` has the accuracy against AVP.

**The decision.** If nothing excites you, the plan says stop. If something does, say what: which stretch, which palette, what made it work.

**Round 2: loops.** The founder found round 1 unmusical and not rhythmic enough, so round 2 renders a loop instead of the whole take:

```bash
uv run python sketches/loop.py TAKE.wav                 # every palette, 2 rolls each
uv run python sketches/loop.py TAKE.wav --palettes crushed westcoast --rolls 3
uv run python sketches/measure.py out/sketches/TAKE-loop   # numbers per render, since Claude cannot listen
```

`sketches/loop.py` finds the tempo and swing of the beatboxed stretches, takes the tightest two bars as the pattern and another two as a fill, names the snare by what lands on beats 2 and 4, turns the most melodic hummed phrase into a bassline in its key that plucks on the kicks, and renders 8 bars (`--bars` 4, 8 or 16) through each palette, next to your own sounds re-sequenced into the same loop. Palettes are the three round-1 ones in `sketches/sketch.py` plus one module per palette in `sketches/palettes/`; a palette can also render the whole loop itself (pattern transformations, plugin hosting). `sketches/measure.py` explains its columns in its docstring: they catch broken, smeared or performance-deaf renders, and say nothing about whether a render sounds good.

**Round 3: six ideas.** The founder heard round 2's renders as too similar; measured, they differed in timbre but shared one pattern, one groove and one bass, so their motion was nearly identical. Round 3's palettes each bring their own sound world and their own way of using the take: `prepared` (prepared-piano strings struck by the mouth hits), `chirp` (dispersion: allpass chains and spring resonators), `formula` (bytebeat on the 16th grid), `chaos` (feedback networks, half-time), `breath` (the take's own breath and room noise as a tuned bed), `pulsar` (pulse trains sweeping from roll into pitch). Each one's second roll is a sibling with a different relationship to the groove, not a nudge of the first.

```bash
uv run python sketches/loop.py TAKE.wav --from-loop out/sketches/TAKE-loop/loop.pkl --out out/sketches/TAKE-r3 \
    --palettes crushed:1 prepared:2 chirp:2 formula:2 chaos:2 breath:2 pulsar:2
uv run python sketches/diversity.py out/sketches/TAKE-loop out/sketches/TAKE-r3 --skip mouth-kit --pick 6
```

`sketches/diversity.py` measures how unlike each other a set of renders is, by timbre (MFCC Gaussians, Mandel and Ellis 2005) and motion (fluctuation patterns, Pampalk 2006), and picks the subset most unlike each other; its docstring explains the scale. Loops now wrap: tails past the last bar ring into the first on repeat.

**Round 4: the take as a piece.** The founder, on round 3: "I'm getting tired of this beat and wish there were some more abstract sections." The take is a suite (beatboxing, hums, a whistle, a noise passage), so round 4 renders all of it, compressed to about 36 bars (`--bars`, default 36; this take comes to 41) at the performed tempo. Each beat section brings its own pattern from that part of the take, chosen for groove rather than density (a capped hit count, downbeat kicks and backbeat snares score; `groove` in `form.py`), and the hums, whistle and noise become abstract sections in each palette's world (`render_section` in the palette).

```bash
uv run python sketches/form.py TAKE.wav --palettes breath:1 formula:2 pulsar:2 prepared:2 chaos:2 \
    --piece "mix=beat:formula:2/pulsar:2;hum:breath:1;whistle:prepared:2;noise:chaos:2" --out out/sketches/TAKE-r4
uv run python sketches/sections.py out/sketches/TAKE-r4/form.pkl out/sketches/TAKE-r4/{mouth,mix,formula}.wav --png look.png
```

`sketches/form.py` labels every frame of the take (beat, hum, whistle, noise, gap) from the evidence, joins the labels into sections, gives each section whole bars, and builds what each needs; its docstring has the rules and thresholds. `--from-form` reuses the saved `form.pkl`, `--only` renders some kinds of section (`beat`, `hum`, `whistle`, `noise`) and leaves the rest silent. `--palettes NAME[:LEAD]` makes one piece per palette; `--piece "NAME=KIND:PAL[:ROLL][/PAL[:ROLL]];..."` names a palette and roll for each kind of section. It writes `<piece>.wav`, `mouth.wav` (your own material in the same form), `form.pkl`, `form.json`, `piece_loop.pkl` and `index.html` to `out/sketches/<take>-form/`. `sketches/sections.py` measures a piece section by section (level, balance, events per second, whether the render follows the sung notes) and draws each section with the notes on top; `--kinds hum whistle noise` limits it to those kinds.

`sketches/precheck.py` is the earlier version of this test: it writes drum MIDI and MPE for your own synths instead of audio (`fills` and `hums` subcommands; teach takes with `--kick --snare --hat` raise role accuracy to about 73%, per `docs/DECISIONS.md` 2026-11-09). It still works and nothing depends on it.

## Formula in Rust

The first Rust voice, `takedown_drums::formula`, is the formula sketch behind the render contract. The path in still starts in Python: `loop.py` finds the loop, and `sketches/formula_export.py` writes one roll's hits and bass plucks per 16th slot, with the roll's settings, to JSON that `takedown render` plays.

```bash
cargo build --release -p takedown-cli
cd research
uv run python sketches/formula_export.py out/sketches/TAKE-loop/loop.pkl --roll 2 --out out/sketches/rust-formula
../target/release/takedown render out/sketches/rust-formula/formula-2.json --voice formula \
    --out out/sketches/rust-formula/rust-2.wav --last-cycle
uv run python sketches/formula_export.py --compare out/sketches/rust-formula/formula-2.json out/sketches/rust-formula/rust-2.wav
uv run python sketches/formula_export.py out/sketches/TAKE-loop/loop.pkl --page out/sketches/rust-formula/gate \
    --ref out/sketches/TAKE-loop/mouth-kit.wav
```

The export also saves the sketch's own render of the same roll: its byte stream before the DC blocker (`.ref-bytes.npy`) and after it (`.ref-blocked.npy`), plus `python-<roll>.wav` at listening level. `takedown render` writes a mono 32-bit float WAV. `--cycles N` (default 2) sets how many loops the track holds; the first only primes the voice's wrapping state. `--last-cycle` writes the loop the sketch renders, and `--no-dc-block` writes the exact 8-bit bytes. `--compare` reports parity: with `--raw` (a `--no-dc-block` render) it counts equal bytes; without it, it gives the difference after 0.2 s, a listening copy and a spectrogram PNG. `--page` builds the gate's blind pool. `--fixture PATH` rewrites the committed test fixture from a synthetic loop: run it after changing `formula.py` or the exporter, and the Rust parity tests say whether the voice still matches.

## Opening a listening page

Every page (`index.html` from `render.py`, `loop.py` and `form.py`) loads all its audio at once (`preload = "auto"`) and `render.py` says to open it from disk, so `open out/sketches/TAKE/index.html` is the tested route here; switching and seeking work that way. Nothing in the repo starts a web server.

If a page has to be served (another machine, a phone, a browser that refuses `file://` audio), the server must answer HTTP range requests, or seeking in the audio breaks. Python's `python -m http.server` does not: tested here with Python 3.13, it answers a `Range` request with the whole file and status 200. Use a server that supports ranges (for example `npx serve` or `caddy file-server`; not tested here) and point it at `research/out/`.

## Listening check

```bash
uv run python eval/listen.py TAKE.wav --zoom 55:61 --zoom 118:128
```

For takes with no annotation, such as the founder's own. Runs `takedown analyze` and writes to `out/listen/<take>/` (`--out` changes it; `--bin` picks the CLI) `frames.csv`, `onsets.csv`, a plot (`check.png`: picked onsets over the waveform and the decoded pitch, for the whole take and each `--zoom START:END` in seconds) and two stems with the take's length and rate: `onset-clicks.wav` (a blip per picked onset) and `pitch-sine.wav` (a sine on the voiced f0). Put both under the take at the start of a Reaper project and listen for clicks with no hit, hits with no click, and a sine that jumps or sounds where nothing is sung.

The local-only sets from `docs/research/08` §7 (MIR-1K, MDB-stem-synth, MedleyDB-Pitch) are not fetched: their licences rule out redistribution and CI.
