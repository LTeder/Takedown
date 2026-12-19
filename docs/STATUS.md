# Status

Where things stand now. Edited in place; history is in git. What comes next is in `docs/PLAN.md`.

## What works

| Capability | What it does | Where | Verified by |
|---|---|---|---|
| Evidence and `takedown analyze` | pYIN pitch with separate voicing decoding, A-weighted loudness, brightness, CPP, SuperFlux onsets picked relative to the take's own noise floor (analyser v2); writes a per-frame CSV and onset candidates | `crates/evidence`, `crates/cli` | Vocadito and AVP scores below, scored by `research/eval/score.py` (mir_eval) |
| Sound worlds | Synthesis models the take plays, offline, rendered from the same four stretches of the takes (`worlds_material.py`): strings (`world_strings.py`: 16 waveguide strings, 4 played and 12 sympathetic, bowed by the hum, struck by hits, buzzing on obstacles, at 192 kHz), a feedback web (`world_loom.py`: 4 to 8 coupled loops tuned to the hum and held near howling), section worlds (`world_router.py`: the take cut where it changes, a different engine per section). A fourth, each hit refitted as a modal object (`world_modal_fit.py`), did not pass review. Struck objects (`world_plate.py`) lost on the blind page and was dropped; git has it. Each world renders every stretch in 25 to 88 s on this machine. `worlds_page.py` builds the listening page | `research/sketches/` | Re-rendered byte for byte from the committed sketches (138 files); level, peak, silence, how closely level and onsets follow the take, coherence with the source (mean magnitude-squared coherence over 100 Hz to 4 kHz, at most 0.09 on the page's renders, so none is the take with an effect on it), spectrograms. Measured, not heard |
| Workbench | A local page (`workbench.py`) where the founder records or loads a take, crops it, reads it (speed 0.25 to 4×, transpose, quantise with strength, swing and a found, tapped, halved or doubled tempo), renders it through any world with 8 tapered knobs and 4 to 6 starting points each plus a variation seed, Surprise me and Nearby; plays raw, as read, render and previous on one clock, with a click on each hit and a sine on the pitch the world hears, drawn with the grid and where quantise moved each hit; records again at fixed settings (count in, 5 s, render, play once, repeat); plays a kick layer (a click and a sub tuned to the key on the lens's kicks) under any render; writes the reading as MIDI and the kick layer beside every kept render; for a track, fits the take to a tempo, cuts it to whole bars from a beat with a two-second tail, transposes to a key, and names and exports kept renders for Reaper's Media Explorer, with a loop file of the bars; steps Nearby around his keeps by a measured distance and skips renders that measure the same as one heard; lists the blind sheets `batch.py` makes overnight (and, once he has keeps, sheets two thirds near them and a third far) from thousands of random renders with measurable failures filtered out; keeps renders to a folder and saves presets; every action is logged for Claude | `research/sketches/` (`workbench.py`, `workbench.html`, `take_prep.py`, `world_api.py`) | All 21 starting points of the four worlds then (15 in the three kept) render through the server on hum, beatbox, a quantised and transposed stretch and a 3 s crop, in 0.1 to 3.5 s each; every knob's two ends differ by at least 1.5 dB in long-term spectrum or loudness envelope on the hum or beatbox stretch; starting points reproduce the command lines byte for byte; `take_prep.py --check` (strength 0 untouched, no hit lost, hits on the grid, swing on the off-beats); on the takes, the found tempo is 109.0 and 87.0 BPM where the lens finds 109.09 and 85.79, and 1/16 puts 88 to 100% of re-detected onsets within 10 ms of a line; an adversarial review's findings re-run against the server; his keeper re-rendered sample for sample from its logged settings (before the DC blocker); switching to the raw stretch at 1.79× lands on the same moment (2.48 s read, 4.47 s raw); record again ran two rounds in the browser on a synthetic microphone, each take exactly 5.0 s and each render played once; a 40-render batch filtered 3, and its sheet listed, played, kept and tallied in the browser (spread picks' closest pair 1.06, random picks' 0.48, on a scale where 1.0 is a typical pair of his renders); the reading's `.mid` read back by an independent parser holds every hit of his keeper's stretch (62, kick 15, snare 25, hat 22) on the right key and channel within 0.27 ms, and its key signature (E minor); 4 bars at 120 BPM from his keeper's stretch came out 8.0 s with a 2.0 s tail fading to silence, the first hit as read at 0.0 s, a loop file of exactly 8.0 s and MIDI at 120 BPM, and whole bars start on the beat nearest the crop wherever it starts (`take_prep.py --check`); Nearby around a keep in the browser landed at 0.14 to 0.21 for a target of 0.2 once its step had learned the world, and a 0.0001 step measured 0.04, was skipped and drawn again; a 30-render `--near-keeps` batch made a sheet of 8 near and 4 far (all at least 1.0 from both keeps); the server flags the same 8 of his logged renders as failures that the replay found; the knob scan ran 3,123 renders without an error; a second review's nine findings were reproduced and re-run after the fix (a keep that no longer renders or fits its world no longer fails Nearby; a doubled Ctrl-C still makes the batch's sheet; a 1-bar loop at 160 BPM wraps with a 0.009 jump against in-loop steps up to 0.42; 16 bars at 0.25× is refused over 120 s; Fit to key pressed twice moves once); a batch ran at about 8,700 renders an hour at three at a time; the DC blocker leaves his keeper's band levels within 0.14 dB (0.00 dB above 60 Hz), with what differs above 200 Hz 40 dB down; driven in the browser. Measured, not heard |
| Render contract | A backend sees only a `ControlTrack`; the driver owns block size, segments, restarts and silence after activity | `crates/render` (`render::contract`) | Property tests: block-size invariance, chunked equals monolithic, restart from every segment; mutation-checked against seven deliberate bugs; a 5,000-case soak |
| `takedown render take.wav` | A take in, one loop of the Formula voice (bytebeat on the 16th grid) out as `OUT.wav`, and the same loop as MPE MIDI in `OUT.mid`, through evidence, the lens (loop and bassline), the variant's arrangement (`formula::arrange`) and the contract's driver; no Python. `--bars`, `--variant` (as-played, half-time, double-time, fill) | `crates/cli`, `crates/drums`, `crates/lens`, `crates/midi` | The same samples as the old Python-export path on both takes and both heard variants; Formula against its sketch (below); an end-to-end test and a CI smoke step on the synthetic take. Measured, not heard |
| MPE `.mid` | `takedown-midi`: a hand-written Standard MIDI File writer and reader for any `ControlTrack` (hits on drum keys with velocity, CC74, CC2 and pressure; gate spans as MPE notes with bend, pressure and CCs), and `quantise`, the one lossy step. The pipeline's file is GM drum keys at the loop's tempo, 960 PPQ | `crates/midi`, `crates/drums` (`midi_binding`, `loop_track`) | Property tests at 1,500 cases each: decode of encode equals quantise, encode is a fixed point, quantise is idempotent; a Formula loop read back from its `.mid` renders bit for bit as its quantised track |
| Lens: hits, roles, tempo, loop, hum and bass | From a take's evidence and samples: onset events (hit, phrase accent, dropped), kick, snare and hat, the beatboxed regions, tempo and beats, the 16th grid, the 2-bar pattern and fill, swing, the loop's hits, and from the 10 most pitched seconds the hum's notes, their Krumhansl key and a bassline plucked on the loop's kicks and note changes. `cargo run --release -p takedown-lens --example loop -- TAKE.wav` prints them | `crates/lens` | Against the sketches (below), measured |
| Python sketches | Whole-take replay, loop finder, take-as-a-piece, the replay's three palettes plus five more (formula, prepared, pulsar, breath, chaos), measurement scripts and listening page generators | `research/sketches/` | Measured by `measure.py`, `diversity.py`, `sections.py`; judged by the founder's listening (`docs/LISTENING.md`) |
| Tests | On 2026-12-13, `cargo test --workspace`: 306 passed, 0 failed, 2 ignored (the exhaustive 2^32 `f32` round-trip in `persistence_props.rs` and an `ignore` doc example in `core/src/strict.rs`). The four property tests CLAUDE.md requires exist. CI runs fmt, clippy, build, test and a `takedown render` smoke run on the synthetic take on macOS and Windows | `crates/*/tests`, `.github/workflows/ci.yml` | |

Parity of the frozen pipeline (the detail is in the tests and fixtures named):
- Formula equals its sketch byte for byte before the DC blocker on the founder's loop, and within 6e-8 after 0.2 s; four synthetic arrangements are bit-exact outside the windows after an approximate pluck, 0 to 12.5% of samples (`crates/drums/tests/formula.rs`). Output is a fixed -6 dB.
- The `.mid` holds every hit and pluck the WAV plays, read back within half a tick, and renders as the track quantised to its ticks; on both takes that is the track's own render (`crates/drums/tests/midi.rs`).
- `takedown render` gives the same samples as the old Python-export path on both takes: 2.6 s and 119 MB peak on the first, 3.2 s and 145 MB on the second.
- The Rust lens equals the sketches on every discrete decision (events, roles, beats, windows, loop hits, hum notes, key, plucks) on the synthetic fixture and both takes, tempo within 1e-9 and pitch within 8e-7 semitones; swing is read over the whole beat region on purpose, unlike the sketch. Every decision holds under a 1e-4 relative nudge (`crates/lens/tests/parity.rs`, `margins.rs`; `research/sketches/lens_compare.py`).

Not built in Rust: any voice but Formula, the window app, the plugin.

## Numbers

Measured with `takedown analyze` at default settings. Both datasets are 44.1 kHz mono.

Pitch, Vocadito (40 solo singing excerpts, 13.6 min, mean over tracks):

| RPA | RCA | Voicing recall | Voicing false alarm | Overall accuracy |
|---|---|---|---|---|
| 98.8 | 99.5 | 90.3 | 6.7 | 90.9 |

Octave errors (RCA minus RPA) are 0.7 points. The worst track, vocadito_34 (83.6 RPA), is about 500 frames an octave low where the subharmonic trough wins.

Onsets, AVP (280 files, 9,869 annotated hits, 66 min), F1 within 25 ms:

| Subset | F1 | Precision | Recall | F1 within 50 ms |
|---|---|---|---|---|
| all | 92.4 | 89.0 | 96.0 | 94.2 |
| improvisations | 92.8 | 89.2 | 96.7 | 94.0 |
| isolated hits | 92.1 | 88.9 | 95.6 | 94.4 |

- Gain independence (`score.py avp --gain-db`): F1 is 92.4, 92.4, 92.4 and 92.5 at 0, -10, -20 and -30 dB under analyser v2. Analyser v1 scored 90.0, 82.7, 55.6 and 13.4; its log compression had a fixed knee near -29 dBFS. A hit now needs to peak about 25 dB above its bands' floor.
- Recall by label: kick 93.8, snare 97.0, closed hat 97.2, open hat 96.5.
- Timing of onsets matched within 50 ms: mean absolute error 3.0 ms, median 1.0 ms.
- Cost: a 10-minute 48 kHz take took 8.3 s and 306 MB peak memory (budget 600 MB). Measured before analyser v2, which holds every frame's band magnitudes until the take ends. Not re-measured.
- Caveat: the post-max window, the backtracking rule, the default pick (60 ms refractory, 25 dB rise within 100 ms) and the floor margin (45 dB, from a sweep of 20 to 50) were chosen while looking at AVP. These numbers are optimistic.

The lens on the founder's takes (`takedown-lens`'s `loop` example, release build, evidence included):

| Take | Hits (kick, snare, hat) | Accents, dropped | Loop | Pattern, fill from | Time, peak memory |
|---|---|---|---|---|---|
| First, 179 s | 370 (67, 162, 141) | 31, 32 | 109.09 BPM, swing 0.067, 81 hits, from 0.7 to 12.7 s | 1.43 s, 5.83 s | 2.6 s, 114 MB |
| Second, 232 s | 501 (181, 146, 174) | 68, 58 | 85.79 BPM, swing -0.007, 104 hits, from 12.5 to 23.0 s | 15.76 s, none (the pattern repeats) | 3.3 s, 137 MB |

- Both split snare from hat by the backbeat: high-band ratio -10.3 against -2.4 dB (first), -10.9 against -5.1 dB (second).
- Hum and bass (same runs): first take 11 hum notes, A minor, 26 plucks in the 8-bar loop; second take 31 notes, Eb minor, 42 plucks. Most hum brightness reads 0, because the harmonic centroid sits under 2 harmonics, as in the sketch.
- Swing is read over the whole beat region: 10 odd-16th hits on the first take (leaving out any one gives 0.045 to 0.089), 21 on the second. The sketch's pattern-only reading was 0.048 and 0.060.
- The 16-bit listening copy of the first take gives the same tempo, windows and loop grid, one more hat and one fewer snare take-wide, and one fewer dropped onset: its soft clip moves a few features near thresholds.
- The second take: a beat region ends where its hits stop fitting its beat (`docs/DECISIONS.md`), so the loop comes from the steady stretch, 12.5 to 23.0 s, and not from the roll that follows (hits about 115 ms apart, two thirds of a 16th, from 23 s). The pattern's three kicks on 16ths in a row at the start of its second bar were played that way (184 and 166 ms apart against a 175 ms 16th). The cut's thresholds were set with this take in view, so it is no longer a take nothing was tuned on.

## Open problems

The sound worlds (measured, not heard):
- Variety comes more from changing world than from a world's settings. In a pool of nine renders of the hum stretch from all four worlds plus the take (`diversity.py`, 1.0 the pool's median pair), every render's nearest neighbour is another setting of its own world or the take, never another world: the feedback web's bowed wall and glass bell sit 0.27 apart, the strings' cello and sitar 0.31; struck objects spread wider (glass rod to slab 0.64).
- What he heard: of the 110 distinct renders of his first two sessions, 28 had a measurable failure (20 DC, now removed; 6 the take with an effect on it; 2 mostly silent) and 8 were near-duplicates of one heard before. Search now skips both.
- The feedback web lets the take through when it rings little: in the knob scan, 46 of 3,123 renders were the take with an effect on it, all the feedback web on his beatbox stretch as he read it (30 around metal throat, 7 around pitched choke, 6 around his keeper, 3 around glass bell lattice).
- Some knobs do little in most places (under 0.12 over their whole travel): the strings' halo and reed at 8 of 10 places, the feedback web's grit at 7 of 13, the section worlds' contrast at 5 of 8.
- Beatbox is the hardest material. How closely a render's onsets follow the take's (correlation between the rises of render and take loudness in 10 ms frames, on the beatbox stretch): the feedback web 0.72, section worlds 0.09 (struck objects, now dropped, 0.29 to 0.45).
- Strings: some of the take's own audio reaches the output (a body-filtered slap of the take at each strike, and its rasp in the bow); the inverted wire does not follow the hum (loudness r about 0.1 on the hum stretch) and is not on the page.
- Feedback web: with no hum to follow, its loops hold a fixed chord, so on beatbox and breath it is the take's hits through a tuned comb, unless its "Brightness steers pitch" or "Hits retune the chord" knob is turned up (both start at zero, which is the old behaviour).
- Section worlds: sections join by 100 to 400 ms crossfades; whether a change sounds earned is unheard.
- Modal fitting stays near the take's own spectrum (long-term spectrum correlation 0.80 to 0.93 with the beatbox source, 0.68 for glass) and clicks at each kept transient; not on the page.

- The tempo finder reads his keeper's stretch at 77 BPM where he typed 113.5, a 2:3 relation; with a track's tempo it is counted as 154 and fitted at 0.78×. A typed or tapped tempo wins. Not tuned: thresholds wait for the takes on a second mic.

The evidence the worlds read:
- Voicing collapses in noise: with white noise added, voicing recall is 82.2 at 20 dB SNR and 21.7 at 10 dB, because pYIN's voiced probability falls under the fixed 0.5 threshold. A per-take relative threshold recovers only half (45).
- A steady tone near 59 Hz in the founder's take (probably the ceiling fan) is called voiced: 1,453 frames, 7 s, median loudness -71 dB. Same root cause.
- Quiet-stretch onsets: 12 picked onsets peak under 20 dB above the take's floor. The lens drops those under 18 dB and those weak in both strength and rise (32 onsets on the first take, 58 on the second); the detector alone barely moves the count.
- The 14 s noise passage at the end of the take gets 90 onsets that peak almost as high as real hits (28 dB above the floor against 32). They rise less (25 dB against 32) and are weaker (7% against 43% have SuperFlux strength over 5), so rise and strength can separate them.
- The whistle is unvoiced above the decoder's 1,100 Hz ceiling.
- The dense ending (165 to 177 s, beatbox with hum) has no voiced frame: median voicing probability 0.01. It was rendered as noise.
- Defects confirmed in the November review (`docs/research/09-re-evaluation.md` in git history) and not re-checked since:
  - the hit cache loads with no structural check;
  - `SplitAt` can snap to a boundary that does not touch the span and refuse a valid split;
  - `MuteSpan` leaves one-sample slivers;
  - `JoinAt` fills a gap of any length;
  - the evidence cache key omits most analyser constants;
  - `score.py --threshold` scores a different detector from the default pick.
- No golden set exists. Its evaluation gate (RPA at least 95, octave errors at most 2 points, voicing false alarm at most 10, onset F1 at least 0.9) is untested on audio the analyser was not tuned on. Clean Vocadito passes the pitch half; the fan-noise half will fail voicing as things stand.

## Local data at risk

The founder's first take (`research/data/golden/takedown0.wav`, 179 s, 24-bit, 48 kHz: the file the sketches read, also in his Reaper project as `01-261109_1228.wav`), the second take (`takedown1.wav`, 232 s), and the loop (`01-261109_1228-loop/loop.pkl`) with the exports made from it (`rust-formula/formula-*.json`), which the Rust voice reads, exist only in gitignored folders on the founder's machine. Every threshold and verdict is about the first take. The committed fixtures are synthetic. Copy the takes somewhere off this machine (an external drive, or wherever he keeps his Reaper projects) before anything else (Next, step 3): every verdict so far depends on them.

## Next

The workbench is the product for now and Rust is paused (`docs/PLAN.md`, section 5). Built: record again, the overnight batch and its blind sheet, the knob scan and the replay, the kick layer and the reading's MIDI, tracks (tempo, key, bars, export), and Nearby around keeps. Left, in order:
1. The founder goes through the overnight sheet (Sheets, in the Renders panel, after restarting the workbench) and keeps what he would use; `batch.py --tally NAME` then says whether picking for spread found more than picking at random.
2. He takes his keeps into a Reaper session with his usual chain. No code.
3. The takes backed up off this machine, and five short takes on a second mic (`docs/RECORDING-PROTOCOL.md`) before any threshold is tuned again.
4. Once he has keeps, a night of `batch.py --near-keeps`: a sheet two thirds near his keeps and a third far from them.
