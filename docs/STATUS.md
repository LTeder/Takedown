# Status

Where things stand now. Edited in place; history is in git. What comes next is in `docs/PLAN.md`.

## What works

| Capability | What it does | Where | Verified by |
|---|---|---|---|
| Evidence and `takedown analyze` | pYIN pitch with separate voicing decoding, A-weighted loudness, brightness, CPP, SuperFlux onsets picked relative to the take's own noise floor (analyser v2); writes a per-frame CSV and onset candidates | `crates/evidence`, `crates/cli` | Vocadito and AVP scores below, scored by `research/eval/score.py` (mir_eval) |
| Render contract | A backend sees only a `ControlTrack`; the driver owns block size, segments, restarts and silence after activity | `crates/render` (`render::contract`) | Property tests: block-size invariance, chunked equals monolithic, restart from every segment; mutation-checked against seven deliberate bugs; a 5,000-case soak |
| `takedown render take.wav` | A take in, one loop of the Formula voice (bytebeat on the 16th grid) out as `OUT.wav`, and the same loop as MPE MIDI in `OUT.mid`, through evidence, the lens (loop and bassline), the variant's arrangement (`formula::arrange`) and the contract's driver; no Python. `--bars`, `--variant` (as-played, half-time, double-time, fill) | `crates/cli`, `crates/drums`, `crates/lens`, `crates/midi` | The same samples as the old Python-export path on both takes and both heard variants; Formula against its sketch (below); an end-to-end test and a CI smoke step on the synthetic take. Measured, not heard |
| MPE `.mid` | `takedown-midi`: a hand-written Standard MIDI File writer and reader for any `ControlTrack` (hits on drum keys with velocity, CC74, CC2 and pressure; gate spans as MPE notes with bend, pressure and CCs), and `quantise`, the one lossy step. The pipeline's file is GM drum keys at the loop's tempo, 960 PPQ | `crates/midi`, `crates/drums` (`midi_binding`, `loop_track`) | Property tests at 1,500 cases each: decode of encode equals quantise, encode is a fixed point, quantise is idempotent; a Formula loop read back from its `.mid` renders bit for bit as its quantised track |
| Lens: hits, roles, tempo, loop, hum and bass | From a take's evidence and samples: onset events (hit, phrase accent, dropped), kick, snare and hat, the beatboxed regions, tempo and beats, the 16th grid, the 2-bar pattern and fill, swing, the loop's hits, and from the 10 most pitched seconds the hum's notes, their Krumhansl key and a bassline plucked on the loop's kicks and note changes. `cargo run --release -p takedown-lens --example loop -- TAKE.wav` prints them | `crates/lens` | Against the sketches (below), measured |
| Python sketches | Whole-take replay, loop finder, take-as-a-piece, the replay's three palettes plus five more (formula, prepared, pulsar, breath, chaos), measurement scripts, listening page generator, and the slider listening page (`listen.py`: the Formula loop of a take re-rendered live as swing, decay, grit and crush move) | `research/sketches/` | Measured by `measure.py`, `diversity.py`, `sections.py`; judged by the founder's listening (`docs/LISTENING.md`) |
| Tests | On 2026-12-12, `cargo test --workspace`: 305 passed, 0 failed, 2 ignored (the exhaustive 2^32 `f32` round-trip in `persistence_props.rs` and an `ignore` doc example in `core/src/strict.rs`). The four property tests CLAUDE.md requires exist. CI runs fmt, clippy, build, test and a `takedown render` smoke run on the synthetic take on macOS and Windows | `crates/*/tests`, `.github/workflows/ci.yml` | |

Formula parity:
- The founder's loop, both variants (as played, double-time): 844,800 of 844,800 bytes equal the sketch's before the DC blocker. After it, the output matches within 6e-8 once 0.2 s have passed (measured; the test asserts under 1e-5) (the sketch's blocker starts from rest, the voice's carries over from the previous cycle).
- Four synthetic arrangements (`crates/drums/tests/fixtures/formula.json`): bit-exact except in windows after an approximate pluck, which cover 0%, 3%, 0% and 12.5% of samples. A remapped arrangement can move a bass note's start, and a track can only re-pluck. The Rust arrangement (`formula::arrange`) gives the export's hits and plucks exactly on all four.
- The `.mid` (`crates/drums/tests/midi.rs`, both founder takes): it holds every hit and pluck the WAV plays, read back within half a tick (one sample on both takes, whose 16ths fall near ticks; up to 10 samples on the fixture's 150 BPM grid). Read back, it renders exactly as the track quantised to its ticks; on both takes that is the track's own render, sample for sample, and on two of the fixture's four arrangements it differs within half a tick of the moved hits.
- `takedown render take.wav` against the old path (the Rust loop and bassline through `lens_compare.py --pickle`, `formula_export.py` and the voice): identical samples on both takes, as-played and double-time. 2.6 s and 119 MB peak on the first take, 3.2 s and 145 MB on the second (release build, `/usr/bin/time -l`).
- Output is a fixed -6 dB after the DC blocker, because a voice never sees its whole render.

Lens parity (the Rust lens against `render.py` and `loop.py` reading the same evidence):
- Synthetic take (`crates/lens/tests/fixtures/lens.json`, from `research/sketches/lens_fixture.py`; 36 s: six bars at 104 BPM with swing 0.2, a hum, quiet clicks, a noise bed with bursts, four bars at 92 BPM): 93 events (79 hits, 7 accents, 7 dropped for peaking under 18 dB above the floor), two beat regions, loops of 4, 8 and 16 bars. Every event kind, role, tonal run, beat, window and pattern entry equal, and every loop hit on the same 16th with the same source and role; tempo and deviations within 1e-9. Swing departs from the sketch on purpose (read over the whole beat region): 0.211 against the take's own 0.2 (the sketch read 0.197), so loop hits on odd 16ths move by half the difference. Every discrete decision holds when the evidence is nudged by 1e-4 relative (`margins.rs`), a hundred times the largest difference seen between platforms. Both lenses give every synthesised drum hit its true role. The hum gives 5 notes in A minor and 13, 23 and 43 bass plucks at 4, 8 and 16 bars: notes equal in start and end, pitch within 1e-4 semitones, key equal, plucks equal in start, end and note. The fill search's last window has its own unit test against the sketch's expression, since the take's fill does not fall there.
- The founder's first take (`research/sketches/lens_compare.py`): 433 of 433 event kinds, 370 of 370 roles, 51 of 51 roles after the backbeat split, 81 of 81 loop hits on the same 16th with the same role; tempo, swing, region, windows and split equal. The second take: 627, 501, 49 and 104, all equal. The hum: 11 notes, A minor and 26 bass plucks on the first take; 31 notes, Eb minor and 42 plucks on the second; every note's start and end, the key and every pluck's start, end and note equal, pitch within 8e-7 semitones (the sketch reads the CSV's decimal text, the lens the f32), and the plucks equal the sketch's bassline run over the Rust loop's hits too. The takes are where the other drop rule (weak in both strength and rise) is checked: 20 and 36 of their dropped onsets are dropped by it alone; a synthetic sound landing between the pick's strength threshold (1.1) and the rule's (1.5) was not found.
- The Rust-found loop of the first take rendered by Formula, against the loop the sketches found in November (`loop.pkl`, analyser v1), roll 1: same tempo, 72 hits on the same 16th and role (81 against 80), all 26 bass plucks among the old loop's 28, RMS within 0.2 dB. On `diversity.py`'s sameness measure each is the other's nearest neighbour, 0.16 apart (0.20 for roll 2; 1.0 is the median pair of a pool that includes the second take's renders), and almost all of that is motion (timbre 0.01): the swing, which was then read from the pattern, 0.05 against 0.21. Measured, not heard. Files under `research/out/sketches/lens-compare/`.

Not built: any voice but Formula, the window app, the plugin.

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

- Voicing collapses in noise: with white noise added, voicing recall is 82.2 at 20 dB SNR and 21.7 at 10 dB, because pYIN's voiced probability falls under the fixed 0.5 threshold. A per-take relative threshold recovers only half (45).
- A steady tone near 59 Hz in the founder's take (probably the ceiling fan) is called voiced: 1,453 frames, 7 s, median loudness -71 dB. Same root cause.
- Quiet-stretch onsets: 12 picked onsets peak under 20 dB above the take's floor. The lens drops those under 18 dB and those weak in both strength and rise (32 onsets on the first take, 58 on the second); the detector alone barely moves the count.
- The first take's loop now swings 0.067, read over its whole 12 s beat region; the founder heard and liked a loop at 0.21, read through analyser v1 from five pattern hits (the same region read 0.14 through v1). Whether the lighter swing costs what he liked is unheard.
- The second take's loop has no fill: its steady stretch holds one 2-bar window, so the loop plays its pattern four times. A fill from elsewhere (the roll that follows, or another stretch of the take) is lens work. The roll itself fits no 16th grid; triplet grids are not read.
- The 14 s noise passage at the end of the take gets 90 onsets that peak almost as high as real hits (28 dB above the floor against 32). They rise less (25 dB against 32) and are weaker (7% against 43% have SuperFlux strength over 5), so rise and strength can separate them.
- The whistle is unvoiced above the decoder's 1,100 Hz ceiling.
- Formula shows little of the performance. In the Formula port check the control (his hits shuffled in role, velocity, brightness and length, times kept) was not audibly worse. Whether the performance is audible is the question for the next voice (Prepared).
- Formula's melody is the hum, so its variants barely differ in abstract sections: a dead die. Two rerolls are identical and the third differs by 2.8 dB, against 10 to 12 dB between palettes.
- `form.py` merges the normal and the abstract beatbox. The normal part sits on the 16th grid (0.62 of hits within 25 ms), the abstract part does not (0.42 to 0.46), and `form.py` imposes a groove on both.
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

The founder's first take (`research/data/golden/takedown0.wav`, 179 s, 24-bit, 48 kHz: the file the sketches read, also in his Reaper project as `01-261109_1228.wav`), the second take (`takedown1.wav`, 232 s), and the loop (`01-261109_1228-loop/loop.pkl`) with the exports made from it (`rust-formula/formula-*.json`), which the Rust voice reads, exist only in gitignored folders on the founder's machine. Every threshold and verdict is about the first take. The committed fixtures are synthetic. Copy the takes somewhere off this machine, or commit a small export of the loop, before changing the machine.

## Next

The pipeline (milestones 1 to 4) is done. The question it earns, asked on the slider page (`research/sketches/listen.py`): on the second take, is there a setting the founder would use as one section of a track, and if not, what holds it back? His answer steers what follows (`docs/LISTENING.md`, section 5): would use starts "Voices that show the performance" (`docs/PLAN.md`) from his settings; too repetitive puts a second part (a fill, an arrangement) first; groove puts the lens first; sound brings the next voice sooner.
