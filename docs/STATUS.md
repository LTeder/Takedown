# Status

Where things stand now. Edited in place; history is in git. What comes next is in `docs/PLAN.md`.

## What works

| Capability | What it does | Where | Verified by |
|---|---|---|---|
| Evidence and `takedown analyze` | pYIN pitch with separate voicing decoding, A-weighted loudness, brightness, CPP, SuperFlux onsets picked relative to the take's own noise floor (analyser v2); writes a per-frame CSV and onset candidates | `crates/evidence`, `crates/cli` | Vocadito and AVP scores below, scored by `research/eval/score.py` (mir_eval) |
| Render contract | A backend sees only a `ControlTrack`; the driver owns block size, segments, restarts and silence after activity | `crates/render` (`render::contract`) | Property tests: block-size invariance, chunked equals monolithic, restart from every segment; mutation-checked against seven deliberate bugs; a 5,000-case soak |
| Formula voice and `takedown render` | Formula (bytebeat on the 16th grid) behind the contract; `takedown render EXPORT.json --voice formula --out X.wav`. The input is still a Python export, not a take | `crates/drums`, `crates/cli`, `research/sketches/formula_export.py` | Parity against the Python sketch (below), measured, not heard |
| Python sketches | Whole-take replay, loop finder, take-as-a-piece, the replay's three palettes plus five more (formula, prepared, pulsar, breath, chaos), measurement scripts, listening page generator | `research/sketches/` | Measured by `measure.py`, `diversity.py`, `sections.py`; judged by the founder's listening (`docs/LISTENING.md`) |
| Tests | On 2026-12-12, `cargo test --workspace`: 179 passed, 0 failed, 2 ignored (the exhaustive 2^32 `f32` round-trip in `persistence_props.rs` and an `ignore` doc example in `core/src/strict.rs`). The four property tests CLAUDE.md requires exist. CI runs fmt, clippy, build and test on macOS and Windows | `crates/*/tests`, `.github/workflows/ci.yml` | |

Formula parity:
- The founder's loop, both variants (as played, double-time): 844,800 of 844,800 bytes equal the sketch's before the DC blocker. After it, the output matches within 6e-8 once 0.2 s have passed (measured; the test asserts under 1e-5) (the sketch's blocker starts from rest, the voice's carries over from the previous cycle).
- Four synthetic arrangements (`crates/drums/tests/fixtures/formula.json`): bit-exact except in windows after an approximate pluck, which cover 0%, 3%, 0% and 12.5% of samples. A remapped arrangement can move a bass note's start, and a track can only re-pluck.
- Output is a fixed -6 dB after the DC blocker, because a voice never sees its whole render.

Not built: the MPE `.mid` writer (`crates/midi` is a stub), a Rust lens from a take to a loop, any voice but Formula, the window app, the plugin.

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

## Open problems

- Voicing collapses in noise: with white noise added, voicing recall is 82.2 at 20 dB SNR and 21.7 at 10 dB, because pYIN's voiced probability falls under the fixed 0.5 threshold. A per-take relative threshold recovers only half (45).
- A steady tone near 59 Hz in the founder's take (probably the ceiling fan) is called voiced: 1,453 frames, 7 s, median loudness -71 dB. Same root cause.
- Quiet-stretch onsets: 12 picked onsets peak under 20 dB above the take's floor. The lens should drop them; the detector alone barely moves the count.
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

The first milestone in `docs/PLAN.md` is "Take to loop in Rust": port the loop finder and role assignment from the Python sketches into a Rust lens, so that `takedown render` reads a take and not a Python export. No new Python palettes are written until the pipeline (milestones 1 to 4) exists.
