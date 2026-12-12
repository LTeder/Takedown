# Status

*2026-10-21, after the first unattended session (steps 1 to 6 of the kickoff list); updated 2026-11-09 (the founder's first take), 2026-11-10 (sound sketch, re-evaluation) and 2026-12-12 (analyser v2, round 3 verdicts, round 4, Formula in Rust). Numbers are reproducible with `research/README.md`. The scoped feature list is in `docs/research/10-feature-scope.md`.*

## Done

| Step | What landed | Where |
|---|---|---|
| 1 | Cargo workspace, seven crates, clippy pedantic and rustfmt configured | `Cargo.toml`, `clippy.toml`, `rustfmt.toml` |
| 2 | uv-pinned Python 3.13 eval env (mir_eval 0.8.2); `fetch_data.py` downloads Vocadito and AVP with size, MD5 and SHA-256 checks | `research/` |
| 3 | Core types from a judge panel (3 designs, 3 adversarial judges, synthesis), then implemented: time base, keys, seed tree, ControlTrack, views, edits, Take, Evidence and `.tkev`, interpretations, layers, project and migrations in `core`; the render contract (backend trait, segment plan, driver, offline render, testkit) in `render::contract` | `docs/design/core-types.md`, `crates/core`, `crates/render` |
| 4 | DSP evidence: pYIN candidates, separate pitch and voicing Viterbi with an octave-jump penalty, A-weighted loudness, centroid (Hz and harmonic units), tilt, smoothed CPP, SuperFlux onsets with energy backtracking; conversion to core `Evidence` | `crates/evidence` |
| 5 | `takedown analyze` (per-frame CSV plus onset candidates); `research/eval/score.py` scoring with mir_eval | `crates/cli`, `research/eval` |
| 6 | GitHub Actions: fmt, clippy, build, test on macOS and Windows; weekly `cargo update` canary; toolchain pinned to the latest stable (1.100.1 since 2026-12-12) | `.github/workflows/ci.yml`, `rust-toolchain.toml` |
| 7 | Analyser v2 (`ANALYZER_VERSION` 2): onsets found relative to the take's own floor, so they no longer depend on input gain; `evidence::floor::noise_floor_db` | `crates/evidence`, commit 269d6ad |
| 8 | Week 0 sound research in throwaway Python: sketch (round 1), loops (round 2), six ideas (round 3), the take as a piece (round 4) | `research/sketches/` |
| 9 | The first Rust voice: Formula behind the render contract, bit-exact against the sketch; a thin lens from a Python export; `takedown render` | `crates/drums`, `crates/cli`, `research/sketches/formula_export.py` |

Tests: 180 `#[test]` functions (core 102, render contract 26, evidence 41, drums 6, cli 5; midi and app have none). `cargo test --workspace -q` on 2026-12-12: 179 passed, 0 failed, 2 ignored (the exhaustive 2^32 f32 round-trip test and one doctest). Many are property tests, including the four CLAUDE.md requires: exact sample-to-control mapping, block-size invariance, chunked equals monolithic, seed-tree independence. The render suite was mutation-checked against seven deliberate bugs; each was caught, and a 5,000-case soak passes. Two independent reviews followed the build, one of the evidence crate and one of the merged core and render code; their findings are fixed (a layered hit's seed depended on its sibling's timing, newer document versions were not refused, MIDI bindings were not validated, duplicate JSON keys collapsed silently, and smaller items), each recorded in DECISIONS.md. CI was green on macOS and Windows at the first session; not re-checked for this page.

## Numbers

All from `takedown analyze` with default settings, scored by `research/eval/score.py`. Both datasets are 44.1 kHz mono.

**Pitch, Vocadito** (40 solo singing excerpts, 13.6 min, mean over tracks):

| RPA | RCA | Voicing recall | Voicing false alarm | OA |
|---|---|---|---|---|
| 98.8 | 99.5 | 90.3 | 6.7 | 90.9 |

- Octave errors (RCA − RPA) 0.7 points. Worst track: vocadito_34 at 83.6 RPA, about 500 frames an octave low where the subharmonic trough wins.
- With white noise added (SNR against the voiced RMS): at 20 dB, RPA 97.9, VR 82.2, VFA 1.6; at 10 dB, RPA 92.8 but **VR 21.7**. pYIN's voiced probability collapses in noise and the fixed 0.5 voicing threshold rejects it. A per-take relative threshold recovers only half (VR 45).
- Against gate E1 (RPA ≥ 95, octave errors ≤ 2 points, VFA ≤ 10 on the golden set): passes on clean Vocadito. The golden set does not exist yet, and its fan-noise half will fail voicing as things stand.

**Onsets, AVP** (280 files, 9,869 annotated hits, 66 min):

| Subset | F1 ±25 ms | P | R | F1 ±50 ms |
|---|---|---|---|---|
| all | 92.4 | 89.0 | 96.0 | 94.2 |
| improvisations | 92.8 | 89.2 | 96.7 | 94.0 |
| isolated hits | 92.1 | 88.9 | 95.6 | 94.4 |

- **Independent of input gain** (analyser v2, 2026-12-12): F1 at ±25 ms is 92.4, 92.4, 92.4 and 92.5 with the audio at 0, -10, -20 and -30 dB (`score.py avp --gain-db`). Analyser v1 scored 90.0, 82.7, 55.6 and 13.4: its log compression had a fixed knee near -29 dBFS, tuned for 16-bit integer audio. Each band is now compressed relative to its own floor over the take. A hit needs to peak about 25 dB above its bands' floor.
- Recall at ±25 ms by label: kick 93.8, snare 97.0, closed hat 97.2, open hat 96.5.
- Timing of onsets matched within ±50 ms: mean absolute error 3.0 ms, median 1.0 ms. docs/research/08 cites 11 ms mean deviation after refinement for the AVP paper's method; protocols were not compared in detail.
- Caveat: the post-max window, the backtracking rule, the default pick (60 ms refractory, a 25 dB rise needed within 100 ms of a kept onset) and the floor margin (45 dB, from a sweep of 20 to 50) were chosen while looking at AVP, so these numbers are optimistic. The first pass (plain SuperFlux settings, 15%-of-peak backtracking) scored 61.0; most of the gain came from fixing onsets that landed 20 to 40 ms late on two-part sounds.
- Against gate E1 (onset F1 ≥ 0.9 on the golden set): on the line, on a dataset it was tuned on.

**Cost:** a 10-minute 48 kHz take analysed in 8.3 s with 306 MB peak RSS (budget 600 MB), measured before analyser v2. v2 holds every frame's band magnitudes until the take ends, so memory has grown and the figure has not been re-measured.

**Founder's first take** (2026-11-09; 179 s at 48 kHz on the MacBook mic in a small room with a ceiling fan running and a window open: beatbox, hums, a whistle and a passage of noise). Not scored, since there is no annotation; the founder listened to it against the click and pitch stems that `research/eval/listen.py` now makes.
- **Hums: accurate by ear.** The pitch sine sounded like a heavily filtered copy of the voice; f0 follows glides with no octave errors in the hummed sections.
- **Onsets: accurate in the beatbox passages,** with false positives in chaotic stretches (noise, irregular sounds, hums mixed in) and in very quiet ones. The founder's verdict: a good job that could be reined in a little, depending on use. Measured under analyser v1: 13 picked onsets peak less than 20 dB above the take's floor (39 under 25 dB); a recount for the v2 change gave 14 under v1 and 12 under v2 (see Next). The 14 s of noise at the end got 90 onsets that peak almost as high as real hits (28 dB above the floor against 32) but rise less (mean 25 dB against 32) and are weaker (7% against 43% have SuperFlux strength over 5). A level floor would catch the quiet ones; the noise needs rise and strength, which evidence already stores.
- **Voicing on a room tone.** A steady tone near 59 Hz, most likely the ceiling fan, is called voiced in pauses: 1,453 frames (7 s) below 62 Hz at a median loudness of -71 dB. Same root cause as voicing in noise above.
- **Whistle:** tracked where it stays under the decoder's 1,100 Hz ceiling, unvoiced above it.

## Sound sketch (2026-11-10)

The first thing in the repository that makes sound. `research/sketches/render.py` plays a take through three palettes synthesised in `research/sketches/sketch.py` (rubber, crushed, struck), with three dice rolls each, and writes a listening page that switches between the take and every render in place. It is throwaway Python, built to find out whether sounds designed by Claude and driven by the founder's mouth are exciting before any Rust engine exists.

- **Rendered:** the founder's first take, 179 s: 355 hits (80 kick, 135 snare, 140 hat), 38 phrase accents, 43 onsets dropped, 60 s of pitched phrase. Nine renders plus a control take about half a minute.
- **Checked by measurement, not by ear** (Claude cannot hear): attacks reach half peak 0.4 ms after the onset in rubber and crushed; all files at -16 LUFS; under 0.5% of samples in the soft-clip zone; spectrograms show the kicks' pitch drops, the phrase voice following the hum's glides, and each palette's character. Whether any of it sounds good is the founder's call and has not been made.
- **Roles:** a hit is a kick if it lifts the 60 to 200 Hz band above that band's floor; the rest split into snare and hat by brightness. Against AVP's labels: 61% overall, 92% of kicks found (brightness alone: 53%). The founder's kicks are breathy, so brightness alone had filed most of them under hat.
- **The control render** gives each hit another hit's loudness, brightness, length and role. If it sounds as good as the real render, the performance is not audible in the result.

## Round 2: loops (2026-11-10)

The founder's verdict on round 1: none hit the mark; crushed best tonally; all lacked musicality and rhythm; small sections of each usable. Round 2 (`research/sketches/loop.py`) turns the take into an 8-bar loop at the performed tempo and swing (109 BPM, swing 0.21 sixteenths, A minor) with a bassline from the hum, names the snare by what lands on beats 2 and 4, and renders it through six new palettes written by Sonnet designers and checked by Sonnet reviewers, next to the founder's own sounds re-sequenced and round-1 crushed. Listening page: `research/out/sketches/01-261109_1228-loop/index.html`. Measured (roll 1, `research/sketches/measure.py`; not heard):

| render | punch dB | on-grid % | drone % | below 100 Hz % | follows velocity | follows brightness |
|---|---|---|---|---|---|---|
| your sounds, re-sequenced | 13.5 | 22 | 24 | 13 | 0.70 | 0.22 |
| crushed (round 1) | 6.2 | 26 | 17 | 25 | 0.85 | 0.12 |
| westcoast | 16.2 | 61 | 16 | 23 | 0.94 | 0.53 |
| fmmetal | 15.4 | 62 | 15 | 42 | 0.91 | 0.61 |
| filterscream | 16.1 | 54 | 10 | 22 | 0.97 | 0.69 |
| voicecross | 11.5 | 50 | 11 | 32 | 0.82 | 0.49 |
| plugins | 18.6 | 57 | 9 | 40 | 0.89 | 0.61 |
| glitch | 20.3 | 52 | 8 | 21 | 0.92 | 0.41 |

## Round 3: six ideas (2026-12-12)

The founder's verdict on round 2: half usable, half "a bit thin, a bit trite", and the set too similar; they liked the direction and asked for left field. The round-2 page had never worked (a stray comment stopped its script; fixed, and page writers now syntax-check). `research/sketches/diversity.py` measured the sameness: round 2's palettes differed in timbre but shared one pattern, groove and bass, so their motion was nearly identical. Round 3 gives each palette its own sound world and its own relationship to the performance, written by Sonnet designers and reviewed twice (first pass and a second pass after Claude read the spectrograms: chaos had settled into steady tones, prepared had a drone, pulsar's kick was a half-second siren, and every roll 2 was a near copy of roll 1). Listening page: `research/out/sketches/01-261109_1228-r3/index.html`. Measured, not heard:

| idea | what it is | roll 1 | roll 2 | punch dB (1 / 2) | below 100 Hz % | 100 Hz-1 kHz % |
|---|---|---|---|---|---|---|
| prepared | piano strings with bolts, rubber and coins, struck by the mouth hits | as played | half-time | 17.6 / 15.6 | 14 / 20 | 44 / 39 |
| chirp | dispersion: clicks smeared into sweeps, spring-tuned snares | as played, chirp ratchets | five-beat chirp train across the bar | 12.0 / 13.8 | 13 / 9 | 69 / 53 |
| formula | bytebeat clocked so the counter's bits fall on 16ths | as played, masks plus polymetric ghosts | double-time, coarser bits | 12.3 / 14.0 | 19 / 26 | 52 / 55 |
| chaos | feedback networks kicked by each hit, never settling | half-time | as played | 13.2 / 13.1 | 9 / 9 | 47 / 66 |
| breath | the take's breath and room noise as a chord-tuned bed the groove carves | as played | double-time | 10.6 / 12.4 | 27 / 25 | 46 / 35 |
| pulsar | pulse trains whose rate sweeps from roll into pitch | as played, rolls into notes | double-time | 10.1 / 10.3 | 21 / 11 | 34 / 35 |

Against round 2 on the same scale: mean pairwise distance 2.57 against 0.86, closest pair 0.42 against 0.12; every round-3 render's nearest neighbour is its own sibling roll, except formula 1, whose nearest is round-1 crushed. Rolls are now siblings (0.42 to 1.34 apart, against 0.12 to 0.26 before). Motion moved least (median 0.96 against 0.89): every idea still keeps the founder's groove underneath. Six samples, one per idea, chosen to keep the closest pair as far apart as possible (0.82): prepared 1, chirp 2, formula 1, chaos 2, breath 1, pulsar 1. Known: chaos 1 keeps a faint steady line near 800 Hz in its kicks; reroll variants that the page does not show (pulsar's and chirp's half-time) measured weak; retimed rolls' velocity and on-grid numbers are scored against the performed hit times, so they understate.

**The founder's verdicts (2026-12-12),** on no / close / would use, with a flag for "couldn't make this another way":

| verdict | renders |
|---|---|
| would use | Prepared 2, Formula 1, **Formula 2**\*, Breath 1, **Pulsar 2**\* |
| close | Crushed 1, Prepared 1, Chirp 1, **Chirp 2**\*, **Chaos 2**\*, **Breath 2**\*, Pulsar 1 |
| no | Chaos 1 |

\* "couldn't make this another way". 13 renders were marked: 5 would use, 7 close, 1 no. Five renders carry the flag, all second rolls: Formula 2, Pulsar 2, Chirp 2, Chaos 2, Breath 2.

His notes were written against blind letters A to M. The shuffle was not saved, so the letters can only be inferred: I is Chaos 1 (certain), E is Breath 1 (very likely), D is Prepared 2, K is Prepared 1 and A is Formula 1 (likely), B and L are Formula 2 and Pulsar 2 in unknown order, M is probably Chirp 2. The page now keeps a blind order across reloads (269d6ad), so this cannot recur. What the notes say:
- E: the background pad is great; K's latter half has E's musicality.
- D: "weirdly AI-generated" (low-bitrate sheen), though he likes its chimey, hand-percussive sound; K reminds him of D.
- C: cool moments in its latter half. J is cool.
- H: the similarities are back. He is tired of the beat and wants more abstract sections.
- L is "more of what I'm talking about". M is cool but too scattered rhythmically.
- Method: the blind listening test is a good way to consolidate feedback rounds.

Read for the next round: abstract sections over one repeated loop; pads that read as musical; reinterpreted grooves over literal ones; not rhythmically scattered; no codec sheen. He wants to be surprised and said to take it into left field.

## Round 4: the take as a piece (sent 2026-12-12)

Round 3 looped two bars of a 179 s take, and the founder wanted abstract sections. `research/sketches/form.py` labels each 200 Hz frame of the take from the evidence as beat, hum, whistle, noise or gap, joins the labels into sections, and gives each whole bars at the performed tempo (`--bars` defaults to 36; the founder's take comes to 41 bars, 90 s, about two thirds abstract; beat sections at half weight, at least 4 bars and even). Beat sections get their own pattern and fill, chosen for groove rather than density: the old window score summed every on-grid hit, so the densest window won (27 hits, 20 of them snares, on the 44 to 77 s section), and `groove` now caps hits and rewards downbeat kicks and backbeat snares (that section's pattern now has 16 hits). Abstract sections carry the sung notes, pitch contour, level above the floor, hits and the take's audio time-stretched to fit, and each palette renders them with its own `render_section`, written by Sonnet designers and reviewed. The thresholds were read off this one take.

Sent: six 90 s pieces (breath roll 1; formula, pulsar, prepared and chaos roll 2; a mix taking beats from formula and pulsar in turn, hums from breath, the whistle from prepared and the noise from chaos) plus the founder's own material in the same form, and one blind A/B pair of round 3's prepared 2 loop before and after a top-end fix (energy above 8 kHz 10.1% to 0.1%, centroid 2,680 to 571 Hz). Measured, not heard (`sections.py`): every hum and whistle section follows the sung notes (melody 0.24 to 0.62 against the founder's own 0.34 to 0.43) with at most 0.2% of its energy above 8 kHz; round 3's 8-bar renders are bit-identical except prepared's; the whole render, analysis included, takes 23 s and is deterministic. Known: the 26.4 s beat section ends in about half a second of silence in pulsar and chaos (that pattern's last beat is nearly empty); breath's strikes in the hums may read as a thump; chaos's long hum flickers on the flux count (8.4 events a second), which may or may not be audible; the abstract sections are much darker than the beat sections; chaos's 26.4 s beat measures about 9 dB under its other sections. Verdicts go in `docs/LISTENING-ROUNDS.md`.

## Formula in Rust (session 3, 2026-12-12)

`takedown_drums::formula` is the formula sketch as a render contract backend: the counter is a pure function of the absolute output sample, the integer formulas read the ControlTrack's hits and the phrase lane's plucks, and nothing allocates after `prepare`. The path in is thin and still runs through Python: `loop.py` finds the loop, `research/sketches/formula_export.py` applies the roll's remapping and writes the hits and plucks per 16th slot with the roll's machine settings, and the lens in `drums::formula` turns that into a ControlTrack. `takedown render EXPORT.json --voice formula --out X.wav` plays it (`research/README.md`, "Formula in Rust"). The plan's `takedown render IN.wav` from a take waits for a Rust loop lens.

Parity, measured (Claude cannot hear; every check here is by measurement):
- **Round 3's 8-bar loop, rolls 1 and 2:** 844,800 of 844,800 bytes equal the sketch's before the DC blocker, at both rolls. After it, the output matches within 6e-8 once 0.2 s have passed. The sketch's blocker starts from rest at the loop's start, and the voice's carries over from the cycle before. The spectrograms differ by at most 3e-5 dB (`research/out/sketches/rust-formula/rust-{1,2}.png`). Rounding velocity and brightness to the track's 7 bits changes no byte of this loop. So the Rust renders are the round 3 formula renders, at a fixed -6 dB instead of normalised to a 0.9 peak.
- **Four kinds of roll on a synthetic loop** (`crates/drums/tests/fixtures/formula.json`): as performed, half-time, double-time and built on the fill. The byte streams are bit-exact except in windows after an approximate pluck, which cover 0%, 3%, 0% and 12.5% of the samples. In those windows a remapped roll moves a bass note's start or changes the note without a pluck, and a track can only re-pluck. Round 3's loop has none.
- **The contract's laws:** block-size invariance over `FIXED_BLOCKS` and two more patterns, restart from every segment, silence after activity. Clippy and fmt are clean.

The gate pool is ready: `research/out/sketches/rust-formula/gate/index.html`, with Rust, Python and a control at rolls 1 and 2, and the founder's sounds as the reference row. Rust and Python are identical after 0.2 s (within 1 LSB in 16 bits), so that A/B can only come out even. The difference is at each loop restart: Python's file opens with a 13 ms DC step that Rust's has not. The control plays his hits shuffled in role, velocity, brightness and length with the times kept. It lies 6.2 and 5.2 dB from the real renders by mean band difference, where rolls 1 and 2 lie 8.5 dB apart. Whether it sounds worse is the founder's to say.

**Where the contract bent** (none of it changed `core` or the contract; this is the list the contract batch waits for):
1. **Terms with no event.** The ghosts, blips and second-half buzz run off the counter, not off any hit, so a voice silent after its activity has to cut them. The voice outputs zero from the segment's `quiet_from`, and the lens keeps it active by extending each hit to the next event within a bar (`RING_S`, 0.25 s, otherwise). A section or energy lane, or a span voice for a groove, would say this directly.
2. **No role names in the voice.** `BoundTrack` exposes role indices but not names, so the lens hands the voice its kick, snare and hat indices at construction.
3. **The grid is static.** Tempo, swing, loop length, where the loop starts and the second-half switch are voice parameters. The track has no tempo map, section or position-in-loop lane. A take whose tempo moves, or a form with sections, needs one.
4. **Hits are quantised.** The voice places each event on the nearest 16th, so the track's sample times matter only to the nearest slot. Feel lives in the swing, not in the hits.
5. **Pitch latched at gate on.** A pluck reads `pitch_st` at its `NoteOn` or `Retrigger`; `NoteOff` does nothing (a note rings until the next pluck, as in the sketch). For audio and `.mid` to agree, the lens holds the pitch flat over each span, so the lower-median key (core-types §2.8, NoteView) is the latched note and no bend is needed. A hit that carries pitch would remove the phrase lane from a drum voice.
6. **Circular state needs a primer.** The sketch's tables wrap, so a loop heard from cold differs in its first beats. The lens renders an extra cycle before the one that counts.
7. **No normalisation.** A voice never sees its whole render. The voice plays at a fixed -6 dB after its DC blocker, which keeps any byte stream under full scale: the blocked stream reaches 1.45 on round 3's loop.
8. **The roll's remapping happens before the track.** Half-time, double-time and fill-repeat are applied in the Python export, not by a lens stage. A Rust loop lens would own them.

## Assumptions

Every assumption is a dated entry in `docs/DECISIONS.md`. The ones most worth a look:
- **Core design.** Attempt A (renderer lens) won the panel with B's track shape and edits and C's persistence grafted on; the design's 33 assumptions are listed in one entry. Notable: no gate curve (the gate is spans with Detached, Retrigger and Legato links); hits and spans carry an anchor separate from their firing time; the render contract lives in `render`, not `core`; every persisted field is written and unknown fields are refused.
- **Deferred.** The MIDI projection (`quantise`, the MPE lattice, `reattach_anchors`) waits for the midi crate; its types exist because interpretations persist a `MidiBinding`.
- **Evidence.** Pitch candidates are stored and decoding is a pure function the lens calls; pitch and voicing are decoded separately (pYIN's joint model gave 27.6% voicing false alarms); f0 runs at capture rate rather than on a 16 kHz copy; evidence may hold NaN in the four columns where a value can be undefined.
- **Fixes made on the way.** The counter noise had a fixed zero at index 0 of stream 0 for every seed; two f32 values did not survive a JSON round trip through serde's enum paths, so all JSON now goes through `core::project::json`.

## Next

Reordered on 2026-11-10 after the re-evaluation (`docs/research/09-re-evaluation.md`). Sound first; `core` is frozen until something uses it.

1. **Round 4 heard (2026-12-12).** Would use: Formula, Prepared (flagged), Mix (flagged). Close: Breath, Pulsar (flagged). No: Chaos. Notes, measurements and what they show are in `docs/LISTENING-ROUNDS.md`. In short: formula's melody is his own hum and does not change on a reroll; form.py merges his normal and abstract beatbox; the dense ending's hum is invisible to the pitch tracker. On the whole he wants a wider tonal palette (more trap, among other things), more tuning and polish, and asks whether Week 0 is done. The next step is his call.
2. ~~**Fix the gain-dependent onset detector** and add a noise-floor primitive.~~ Done 2026-12-12 (analyser v2): onsets no longer depend on gain, a take that starts in room tone gets no onset at 0, and `floor::noise_floor_db` gives the level above the take's floor (`above_floor_db` in `cli analyze` frames). Still open from this item: the fan tone called voiced (a voicing question, not an onset one) and the quiet-stretch onsets, which the fix alone barely moves (14 to 12 picks under 20 dB above the floor) and which are the lens's to drop.
3. **Iterate the sketch by ear (open; round 4 starts it):** a texture voice for breath and noise (the noise passage is material, not error), continuous mapping in place of hard roles, more of the mouth as exciter. Compare Plaits blind against purpose-built voices before depending on it.
4. **Port what wins to Rust.** Formula is done (session 3, above): bit-exact against the sketch, with its contract bends written down. Its gate page waits for the founder. Still to come: a Rust loop lens, so `takedown render` takes a take instead of a Python export; the session glue (mix, play, stems per role); then MASTER-PLAN's order after session 3 (Pulsar voice stage 1, piano chords in, the texture bed, the contract batch, the modal voice).
5. ~~**Re-baseline MASTER-PLAN** after the verdict.~~ Done 2026-12-12 (v1.3): sessions instead of weeks, the gate on the first Rust voice with a control render and recorded reasons, a re-baselined risk register.
6. **Golden set, reordered.** Record the raw material when convenient (three input levels, a throat-bass item, two seconds of room tone first); annotate only what a decision needs.
7. **Smaller items.** The confirmed defects in 09 (edit edge cases, hit-cache validation, evidence cache key, `score.py --threshold`); decide the live monitor's causal path before the lens depends on offline shapes. (Toolchain: on 1.100.1 since 2026-12-12; bump again when 1.101 ships.)
8. **Features.** The scoped list (instrumentation and effects, UI, capability, workflow) is in `docs/research/10-feature-scope.md`.
