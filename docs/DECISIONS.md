# Decisions

Append-only log. One entry per decision that is not obvious from the code. Newest at the bottom. Each entry: date, decision, why, what it rules out.

## 2026-10-20: Rust, GPL-3.0-or-later, Reaper-first
Chosen over JUCE/C++ and over permissive licensing. Surge XT is a reference oracle only (GPL-3.0-only would pin the project). Reaper is the sole test host until v0.2.

## 2026-10-20: Percussive and noisy first; tonal is expression, not transcription
The founder plays piano. Voice-to-clean-notes is not a goal. Target palette: SOPHIE, Death Grips, JPEGMAFIA, Aphex Twin.

## 2026-10-20: Minimal standalone first, plugin in v0.2
The nudge-and-reroll loop needs a live window. No looper, layers, piano roll or Reaper companion in v0.1.

## 2026-10-20: The renderer never sees notes
Backends take a ControlTrack only. MIDI is a serialisation of the same object and must round-trip.

## 2026-10-20: Mangle is synthesis, polish is the DAW's
Per-voice drive, fold, crush, filter scream, pitch envelope, transient shaping, ring-mod live in the engine. Reverb, delay, compression, OTT, EQ stay in Reaper. No global effects bus.

## 2026-10-20: Training-data policy is pragmatic
Prefer clean, redistributable sets and record provenance; pretrained checkpoints are not forbidden. See LICENSES.md.

## 2026-10-20: Research docs live under docs/research and are expected to rot
They are planning artifacts. CLAUDE.md, MASTER-PLAN.md, LICENSES.md and this file are the maintained rules. The master plan is expected to shrink into ARCHITECTURE.md and ROADMAP.md as code lands.
## 2026-10-20: Workspace lint and toolchain baseline
Edition 2024, MSRV 1.90, stable toolchain via `rust-toolchain.toml`. Clippy `all` + `pedantic` at warn in `[workspace.lints]`, with the numeric-cast and doc lints that fight DSP code allowed; CI will run `-D warnings` so warn locally means fail in CI. `unsafe_code` is warn, not forbid, so a justified `unsafe` block with a comment stays possible. `cargo test` profile uses opt-level 2 so DSP and property tests run at useful speed. Rules out per-crate lint drift.

## 2026-10-20: Research environment pinned to Python 3.13 via uv
`research/` is a non-package uv project (`.python-version` 3.13, `uv.lock` committed, mir_eval pinned to 0.8.2 exactly, numpy and scipy locked by `uv.lock`). 3.13 rather than 3.14 for wheel availability across the scientific stack. Python is an evaluation tool only; nothing in the shipped binary depends on it.

## 2026-10-20: Dataset fetch pins Zenodo MD5 plus our own SHA-256
`research/fetch_data.py` is standard-library only and verifies size, the MD5 Zenodo publishes and a SHA-256 recorded on first fetch (2026-10-20). A changed upstream file fails loudly instead of silently changing eval numbers. Archives are kept under `research/data/archives/` so re-extraction needs no network; each dataset unpacks into its own directory with path-escape checks. Both datasets are 44.1 kHz, which exercises the non-integer 220.5-samples-per-control-frame case from day one.

## 2026-10-21: Core types from a three-way design panel
`docs/design/core-types.md` holds the result and its reasoning. Three independent designs (renderer, round-trip and persistence lenses) were attacked by three judges with concrete breaking scenarios; no fatal breaks, and attempt A had the fewest major ones (6 against 7 and 8), none in its render contract. A is the base, with B's track shape, MIDI projection and edit semantics and C's persistence rules grafted on. The assumptions the panel made, each a decision the founder did not take:

1. Attempt A is the base design, and B's track shape, MIDI projection and edit semantics plus C's persistence rules are grafted onto it, because A had the fewest unresolved major breaks and none in its render contract.
2. `RenderBackend`, `BoundTrack` and the driver live in `takedown-render::contract`, as MASTER-PLAN §4.3 places them, depending on core only so they can become a crate later; all three attempts had put them in core.
3. The plan's `process(ctl, at, out)` and `reset(seed, at)` become driver-called hooks `reset(track, seeds, at)`, `cell`, `trigger` and `run`, so block-size invariance, reset placement and latency compensation are guaranteed once by the driver instead of by every backend.
4. ControlTrack has no gate curve: the gate is a monophonic list of spans with Detached, Retrigger and Legato links, which matches monophonic voice input and makes gate and NoteOn/NoteOff one source of truth.
5. NoteOn and Retrigger carry no pitch; NoteView derives each note's key from the pitch curve as the rounded lower median.
6. Hits and spans carry an `anchor` (the evidence onset, their identity) separate from `at` (firing time), and seeds, take slices and edit targets key on the anchor.
7. Exciter and voice-material slices are derived from the anchor, clamped to the event's duration and to a per-backend maximum (30 ms for exciters), so `Hit` stores no slice reference and MIDI need not carry one.
8. Hit voices route by role, with no voice slot in the track; hit voices never read curves, so each hit carries its own 7-bit velocity, brightness, breath and mouth.
9. The renderer plays the lens's full-resolution track and the `.mid` is its `quantise`, so audio and MIDI agree within quantisation; `midi_exact` is deferred.
10. `quantise` lives in core and the SMF/MPE codec in `takedown-midi`.
11. The default export map is 960 PPQ at 120 BPM, and until HostAnchor arrives in v0.2 the founder sets the export tempo to the Reaper project's tempo.
12. The SeedTree and LensSettings sit on the Interpretation for both Lens and Imported sources, and MidiBinding stays outside the interpretation key.
13. Region rolls fold only into per-event seeds by anchor; voice seeds are constant per voice.
14. Per-trigger noise is indexed from the trigger's `at`, voice-level noise from the absolute sample.
15. An imported `.mid` is stored decoded at `controls/<id>.json` with anchors re-attached, the original file is kept at `midi/<id>.mid`, and only Lens sources take edits in v0.1.
16. The project directory adds durable `renders/`, `controls/`, `midi/`, `palettes/` and `teach/` alongside the plan's `audio/` and `cache/`; only `cache/` is deletable.
17. LensSettings is versioned by the project schema version, not by its own version field.
18. Every persisted field is written explicitly, every persisted struct denies unknown fields, every on-disk change bumps the schema, and newer files are refused.
19. Keys omit only frozen reproducing values, and new fields arrive through a migration that writes that value into old files.
20. Keys come from a small hand-written canonical encoder with exhaustive destructuring, never from JSON text or a generic serde serialiser.
21. serde_json's `float_roundtrip` feature is enabled workspace-wide and keyed state holds no f64.
22. RenderKey is built from the running lens, backend and contract versions plus the evidence and hits content actually used; platform class is provenance outside the key; each layer keeps one render per output rate.
23. Ids, names, slider and aspect locks, edit ids and the palette name are outside keys; edit order is inside.
24. Two takes with identical PCM are one take; the first record's metadata is kept.
25. Accepted sample rates are 1 kHz to 1.536 MHz.
26. Voices and layer renders are mono in v0.1.
27. AddHit merges with any hit within its tolerance by forcing that hit's role instead of adding a second hit.
28. Edits apply to the lens draft before timing feel and perceptual-centre pre-roll move `at`, with a 25 ms default tolerance, 20 ms split snapping and a 10 ms minimum piece.
29. Curves floor amplitude at −120 dB, while the MIDI pressure lattice floors at −63.5 dB inside notes.
30. Local ids are project counters that are never reused, and seed roots and project ids are supplied by the app.
31. Evidence provenance params hold fixed analyser constants only; a user's range calibration is a lens parameter.
32. Evidence columns are optional per analyser, so analyser v1 may omit vowel and class hints.
33. Role names are `[a-z0-9_]{1,32}` and the default role-to-key map is GM drums, with `perc` as the fallback.

## 2026-10-21: MIDI projection deferred to the midi step
`ControlTrack::quantise`, the MPE wire lattice (`pitch_to_wire` and friends) and `reattach_anchors`, with their property tests (design §3.4 quantise and reattach rows, all of §3.7), land with the `midi` crate in weeks 3 to 4, where they are first used. Their types (TempoMap, TimeMap, RoleMap, MpeProfile, MidiBinding, QuantiseReport) land now because `Interpretation` persists a `MidiBinding`. Nothing in v0.1 steps 3 to 6 exports MIDI, and a schema bump is cheap before the first real project exists.

## 2026-10-21: Edit application calls the spec left open
Made while implementing `apply_edits` (`crates/core/src/edit.rs` documents each):
1. When several hits share the nearest anchor, a hit edit targets only the first in canonical order.
2. ForcePitch writes the frames whose first sample lies in the span (the NoteView rule), not frames whose centre time does; the latter can miss every frame of a short note at 44.1 kHz. `st` is clamped to [-64, 192]; a non-finite `st` is `Dormant(OutOfRange)`.
3. ForceRole is `NoOp` when the hit already has the role. ForceRole and AddHit are `Dormant(OutOfRange)` when a new role would exceed `MAX_ROLES`.
4. AddHit tries to merge before the range check, so an AddHit just past the end still merges with a hit inside its tolerance. Merging into a hit that already has the role is `NoOp`.
5. MuteSpan also removes hits that fire inside the span (differs from "anchored inside" only once timing feel moved `at`). Splitting a straddling span anchors the second piece at the mute's end; a span clipped only at its start keeps its anchor.
6. SplitAt in silence is `NoTarget` even with a boundary within 20 ms; a snap that would leave a piece under 10 ms is `TooShort` and does not fall back to a fresh split; a boundary already at `at` counts as `Applied` so outcomes stay stable under re-derivation.
7. ForcePitch and MuteSpan are `Applied` whenever their span overlaps the track, even if nothing changes.

## 2026-10-21: Counter noise derives its second mix from mix(a), not a ^ stream
`NoiseStream` value(n) = mix(mix(n + a) ^ b) is 0 exactly at n = mix⁻¹(b) - a. With b = mix(a ^ stream) that index sat within `stream` of 0, so `seed.noise(0).u64_at(0)` was 0 for every seed (the render agent's toy caught it as a constant Mangle draw). b is now mix(mix(a) ^ stream ^ salt), which moves the single zero to a seed-dependent index near 2^63. The frozen noise fixture was re-pinned before anything was persisted; `noise_has_no_fixed_zero` guards it.

## 2026-10-21: Render contract calls the spec left open
1. Trigger ordinals count every track event with the same (lane, anchor), routed to the voice or not, so routing never moves a seed.
2. When the first activity starts after 10 or more quiet frames, the plan's first segment is empty ((0, 0)); a voice with no activity has `end = 0`.
3. `SliceSource::read` returns output samples from `rescale_ceil(start)` to `rescale_ceil(end)`; the bank reads each merged union once; empty or unreadable slices are `None`; one slice id per trigger.
4. `render_offline` publishes the absolute output position as progress and checks `cancel` before every block, the first included.
5. `Driver::start` clamps an out-of-range segment index; `process` before `start` writes zeros.
6. The render test generator reshapes the shared track plan (one fixed sparse 10-minute case instead of random ones, fewer tiny tracks and end-running hits) so that over a third of renders have several active segments; the raw generator gave 17%.
7. `testkit` is a cargo feature turned on for render's own tests by a self dev-dependency, so `cargo test -p takedown-render` needs no flags.

## 2026-10-21: Evidence may hold NaN in four columns
The DSP analyser reports undefined values (spectral shape of silence, harmonic units with no pitch candidate) as NaN. Core's `Evidence` accepts NaN in CentroidHz, BrightnessHarm, TiltDbOct and CppDb only; every other column must be finite and infinities are always refused. `Evidence::new` canonicalises NaN to the explicit bit pattern 0x7FC0_0000 (Rust does not promise `f32::NAN`'s bits across versions or targets), so content hashes stay deterministic. This deviates from design §2.5, which required all values finite.

## 2026-10-21: All JSON Takedown writes goes through `core::project::json`
An exhaustive check of all 2^32 f32 bit patterns found two (±7.038531e-26) whose shortest decimal lies exactly between two f32s when read as f64; serde reads f32 through f64 inside tagged and untagged enums (`Edit::ForcePitch.st`, `ParamValue::Float`) and `serde_json::Value`, so they came back as the neighbouring float and changed an InterpKey after reload. `project::json` writes those two values with a longer exact decimal and is otherwise byte-identical to serde_json; `Project::to_json` and `.tkev` headers use it, and `from_json` decodes from text, never from a `Value`. Any future JSON writer (hit cache, teach files, imported tracks) must use it too.

## 2026-10-21: Persistence calls the spec left open
1. Evidence onsets must be sorted non-decreasing with `at < take_frames`; Evidence equality is bitwise.
2. `Interpretation::validate` cannot see evidence headers or imported tracks, so `check_evidence` and `check_track` do those checks where the data is at hand.
3. Render keys treat the backend list as a set: order is irrelevant and a duplicate is an error.
4. `Project::save` refuses an invalid project and never overwrites an existing `.bak`; `from_json_with` takes a step list so test-only migration chains can run; `migrate` writes `schema_version` after each step itself.
5. `TimeMap` rounds ties half up; a tick before the origin maps to sample 0.
6. A NaN or infinity fed to `TakeHasher` poisons the rest of that hash (capture bug, rejected at `finish`).

## 2026-10-21: Evidence stores pYIN candidates; decoding is a separate pure function
The evidence crate stores per frame the top three pYIN troughs (frequency and probability) and the total voiced probability. Viterbi decoding (`evidence::decode`) reads only those, takes every opinion as a `DecodeParams` field (range prior, step size, octave-jump penalty, switching cost, voicing threshold) and re-decodes a 10-minute take without touching audio, so the lens can call it per slider move. It lives in `evidence` rather than `render` because `cli analyze` needs a default decode for evaluation; the lens will own the parameters. Top-3 loses the probability mass of further troughs; on Vocadito that cost nothing measurable.

## 2026-10-21: Pitch and voicing are decoded separately, not in pYIN's joint HMM
pYIN's joint model scores unvoiced states at `(1 - p) / n_bins` each, so any frame with a candidate far above `1 / n_bins` decodes voiced: 27.6% voicing false alarm on Vocadito. Scoring unvoiced states at `1 - p` fixed false alarms but let the unvoiced layer's pitch memory drift (RPA fell from 98.7 to 87.7). The decoder now runs a pitch-only Viterbi (unvoiced mass spread over all bins as a floor, so the path holds through gaps) and a separate two-state voicing Viterbi with threshold 0.5 and switch probability 0.01. Vocadito: RPA 98.7, VR 90.3, VFA 6.7.

## 2026-10-21: Octave-jump penalty is an explicit transition, not a prohibition
Transitions are a triangular kernel of +/-2.155 semitones per 5 ms frame (pYIN's 35.92 octaves/s) plus near-octave links at 1e-3 of a local move's weight. A one-frame octave blip cannot win; a sustained octave disagreement can be corrected. Range prior default 55 to 1100 Hz (lens setting; the founder's range calibration replaces it).

## 2026-10-21: f0 runs at capture rate in v0.1, not on a 16 kHz copy
MASTER-PLAN 4.6 says f0 at 16 kHz. Running YIN at capture rate avoids a resampler dependency and its drift for now; a 10-minute 48 kHz take analyses in 8.3 s with 306 MB peak RSS. Downsampling for f0 is an optimisation to take if analysis time matters in the app.

## 2026-10-21: Evidence analysis constants
All fixed, all part of `ANALYZER_VERSION` 1: candidate range 40 to 2000 Hz; YIN integration window 25 ms centred on the frame; loudness window 23.2 ms (A-weighted mean square, dBFS, floor -120); spectral window 46.4 ms for centroid, tilt (third-octave band regression 100 Hz to 8 kHz, mean power per bin) and CPP (quefrency 60 to 880 Hz, regression over the same range); undefined values (silence below -90 dBFS, no pitch candidate for harmonic units) are NaN. Centroid in harmonic units divides by the most probable candidate, which is parameter-free; dividing by the decoded f0 instead is lens work.

## 2026-10-21: Onset candidates and the default pick
Evidence keeps every SuperFlux local maximum (24 bands/octave, 30 Hz to 17 kHz, lag 2 frames, max over 10 ms before and 20 ms after, strength above a 150 ms trailing mean) refined by backtracking to where the 2 ms energy envelope (dB) crossed 30% of the rise from its 60 ms floor to the hit's peak, plus that rise in dB. SuperFlux's 50 ms post-max and the 15%-of-peak backtrack from docs/research/08 both put onsets 20 to 40 ms late on two-part beatbox sounds (a soft "p" before the loud "kh"). The default pick in `onset::pick` (threshold 1.1, 60 ms refractory, and inside 100 ms of a kept onset only candidates rising at least 25 dB) is for `cli analyze` and evaluation; the drums crate owns the real decision. The post-max, backtrack and pick values were chosen while looking at AVP, so AVP numbers are optimistic; the golden set is the honest test.

## 2026-10-21: Fixes from an independent review of the evidence crate
- Pitch transitions use one normaliser for every row. Per-row normalisation (as in librosa's `transition_local`) made the range edges attractors, so held pitch through a long unvoiced gap fell by octaves; now 220 Hz holds through 400-frame gaps. When no frame has an in-range candidate, f0 is 0 throughout.
- Non-finite input samples are treated as 0 (one NaN otherwise erased onsets for 150 ms).
- CPP smooths the power cepstrum over 1 ms of quefrency (CPPS-style); on a voice-like tone with a 40 dB floor it varies under 1.5 dB across 218 to 222 Hz. In noiseless synthetic tones it still varies by 2 to 3 dB because sidelobe dips dominate; real voices always have a floor.
- Spectral centroid stops at 16 kHz so it does not scale with capture rate (it read 765 Hz at 44.1 kHz and 901 Hz at 192 kHz for the same tone).
- The tilt fit includes the nominal 8 kHz third-octave band (centre 8063 Hz) as documented.
- A WAV with sample rate 0 is an error, not a panic.
- Kept on purpose: audio before the take is silence, so a take that starts mid-sound (or on loud room tone) has an onset candidate at its first frame; AVP files begin with a hit at 0.000 s. Instant attacks read up to 1 ms early (centred 2 ms envelope box); shifting by half a box made AVP timing slightly worse.

## 2026-10-21: `takedown analyze` CSV contract
`analyze` writes one row per 200 Hz frame (stdout unless `--frames`) and, with `--onsets`, every onset candidate with its strength, rise and a `picked` flag from the default pick, so threshold sweeps need no re-analysis. Undefined values are empty fields. The decoded `f0_hz` is defined on every frame and `voiced` says whether to use it; `score.py` follows the MIREX convention (negative frequency for unvoiced frames) so RPA and RCA measure the pitch track independently of voicing. The CSV is an output format for evaluation only, not a store. Scoreboards and CSVs go to `research/out/`, which is gitignored. Argument parsing is hand-rolled; three flags did not justify a parser dependency.

## 2026-10-21: Minimal CI with the weekly canary folded in
One workflow, one job per OS (macos-latest, windows-latest): fmt check, clippy with `-D warnings`, build of all targets, then tests, with `RUSTFLAGS=-D warnings` and Swatinem/rust-cache. The toolchain is plain stable to match `rust-toolchain.toml`, so a new stable release with new clippy lints can turn CI red without a code change; pin a version if that gets noisy. The weekly `cargo update` canary from CLAUDE.md is the same job on a Monday schedule with `cargo update` first, rather than a second workflow. The Python eval harness is not in CI: the datasets are 280 MB and the scoreboard has no committed baseline yet.

## 2026-10-21: Toolchain pinned to Rust 1.99.1
The first CI run failed on both OSes: runners install the current stable (1.99.1, 2026-10-13) while this machine had 1.94.1, and clippy 1.99 adds lints (`chunks_exact_to_as_chunks`, `manual_checked_ops`, `assert_is_empty`). `rust-toolchain.toml` now pins `1.99.1`, so local and CI lint identically and a new stable cannot turn CI red overnight; CI installs whatever the file pins. Bumping the toolchain is a deliberate commit that fixes the new lints in the same change. This supersedes the "plain stable" line of the CI entry above; the weekly canary still updates dependencies, not the toolchain.

## 2026-10-21: Fixes from an independent review of core types and the render contract
1. **Trigger seeds key on role, not firing order.** `SeedTree::trigger_seeds(voice, group, anchor, ordinal)` takes a `TriggerGroup` (`Phrase` or `Role(&RoleName)`) instead of a `Lane`. A hit derives `... .derive("lane/hits", anchor).derive(role, 0).derive("ordinal", n)`, where n counts earlier hits of the same role at the same anchor in canonical order; phrase events keep their chain and ordinal (spans cannot reorder, so their order is structural). Before, n counted every hit at the anchor in (at, role, ...) order, so pre-roll, timing feel or a Reaper nudge of one layered hit re-rolled its sibling. This deviates from §2.3 (signature and the ordinal rule) and supersedes item 1 of "Render contract calls the spec left open"; ordinals still ignore routing. Frozen fixture: `seed/tree/trigger/{body,mangle}` (a hit trigger with no role) are retired under the fixture's new-name rule; `seed/tree/trigger/hits/kick/*` pins their replacement and `seed/tree/trigger/phrase/*` pins the phrase chain, whose values equal the old code's. `RENDER_CONTRACT_VERSION` stays 1: hit output changed, but no render exists outside tests yet (the same call as the noise re-pin).
2. **Versioned files check their version.** `migrate::load` (version required, then `TooNew`, migration steps, strict typed decode) now backs `Project::from_json_with`, `ControlFile::from_json` and `TeachFile::from_json`; the last two return `DocumentError`, treat an older version as a `Gap` until steps exist, and a repeated teach label is `Key(DuplicateKey)`. `HitCacheFile::from_json(bytes, expected)` reads `container_version` first: any other version, older or newer, is `VersionMismatch` and is not decoded, a missing one `MissingVersion`, another key's set `KeyMismatch`; each is a cache miss. Their three new `to_json`s write compact JSON through `project::json`.
3. **MIDI bindings are validated.** `Interpretation::validate` calls `MidiBinding::validate`, which is `MpeProfile::validate`: role keys at most 127 and injective with the fallback mapped; both lanes ordered inside the member channels 1..=15 and disjoint, the phrase lane at least 3 wide; the four expression CCs distinct and none of data entry, increment or decrement, the NRPN and RPN selectors (6, 38, 96 to 101) or the channel mode messages (120 to 127); bend range 1..=127, RPN 0's one data byte. Excluding channel 0 (the lower zone's master), the reserved CCs, CC distinctness and the bend ceiling go beyond the review's list. `TimeMap` needs no check (its constructor, which deserialisation goes through, checks PPQ and tempi); `MpeProfile.version` is not checked.
4. **Repeated JSON keys are refused.** `core::strict::{map, set}` reject a repeated map key or set element; every persisted map (takes, palettes, renders, rolls, `RoleMap.keys`, `Provenance.models` and `params`, `ClassifierStamp.params`) and set (`SeedTree.locked`, `LensSettings.locks`) uses them. A `serde_json::Value` keeps only the last of equal keys, so `migrate::load` runs `strict::check_unique_keys` over a migrated document's original text.
5. **`alloc_id` cannot panic.** It returns `Result<u32, ProjectError>` and `IdsExhausted` at `next_id == u32::MAX` (§2.14 has `-> u32`). `validate` still accepts `u32::MAX`: such a project loads but cannot grow.
6. **`SliceSource` must be position pure:** each output sample depends only on (take, absolute output index). The bank keeps reading unions, because reading per slice would copy overlapping VoiceMaterial slices (up to 60 s each) against the 600 MB budget and §2.15's one resampled take in memory. `testkit::slice_purity_violation` audits an implementation; `contract_slices.rs` shows an edge-fading source failing it and visibly changing a neighbour's slice.

## 2026-11-09: Founder approved the first pass's departures from the master plan
The founder reviewed and approved three changes, now folded into MASTER-PLAN v1.2 so the plan and the code agree: (1) backends implement hooks (`prepare`, `reset`, `cell`, `trigger`, `run`) that the `render::contract` driver calls, instead of `process(ctl, at, out)`, so block-size invariance and latency are guaranteed once by the driver; (2) the `ControlTrack` gate is a list of spans linked Detached, Retrigger or Legato rather than a 200 Hz gate curve, and hits carry an `anchor` (identity) separate from `at` (firing time); (3) f0 runs at capture rate, with 16 kHz resampling left as a speed optimisation. CLAUDE.md's block-size rule now names the driver instead of `process()`.

## 2026-11-09: Toolchain policy is "latest stable, bumped promptly"
The founder prefers pinning to the latest release and bumping often over staying on an old pin. `rust-toolchain.toml` stays pinned (so local and CI lint identically and CI never turns red overnight), but the pin follows stable: bump it soon after each release and fix new lints in the same commit. 1.99.1 is still the latest stable on this date. The same preference applies to dependencies: the weekly canary runs `cargo update`, and lockfile bumps that pass should land rather than wait.

## 2026-11-09: Evaluation stays discreet; eagerness is a lens setting
After listening to the first take, the founder wants two things that pull apart. For sound, pitch detection should be more eager, guessing even where a pitch is implausible. For evaluation, the founder wants the analyzer's discretion visible, so accuracy and design can be tuned by listening tests. The architecture already separates them: evidence stores pitch candidates and voiced probability, `decode()` is a pure function with the voicing threshold as a parameter, and `f0_hz` is defined on every frame. So `cli analyze`, the scoreboards and `research/eval/listen.py` keep the conservative defaults. Eagerness becomes a lens control (a lower voicing threshold, holding pitch through unvoiced frames) that never changes what evaluation reports; which slider carries it is decided with the lens. Onsets split the same way: the default pick stays the evaluation baseline, and the drums crate decides how many candidates become hits. Listening checks (a click stem and a pitch sine played against the take) count as evaluation alongside the mir_eval numbers, especially for takes with no annotation.

## 2026-11-09: The Week 0 pre-check plays the founder's own synths through MIDI
MASTER-PLAN §5 suggests a Plaits-via-Python or Surge patch for fills, and SwiftF0 → MPE → an FM patch for hums. `research/sketches/precheck.py` instead writes MIDI that the founder plays through synths and distortion of their choice in Reaper. That needs no Python synth binding, the founder's own patches are closer to the sound they want, and it rehearses the export the midi crate will own (hits as drum notes, phrases as MPE). Pitch comes from Takedown's own decoder rather than SwiftF0: it was accurate by ear on the founder's first take, and it keeps a model out of the repo.

Roles come from teach takes when given (about ten of each sound): a hit takes the majority role of its three nearest taught hits on z-scored log brightness, spectral tilt and log decay. On AVP's 28 improvisations that agrees with the labels 74.4% of the time when taught from each performer's isolated kicks, snares and closed hats, and about 73% from 10 per role. Without teach takes, three brightness clusters give 53.8%; always guessing the commonest role gives 40.8%. Snare versus hat is the main confusion; the drums crate's MFCC-based head is where E1's 85% has to be earned. A hat that rings past 180 ms is open (AVP closed hats: 75th percentile 165 ms; open hats: 25th percentile 185 ms).

The MIDI is hand-written SMF type 1 at 120 BPM and 960 PPQ, Reaper's default tempo, so a throwaway script needs no MIDI dependency. Checked with mido: note times within 0.2 ms of the hits, and pitch rebuilt from the MPE bends within 1 cent of the decoded f0. Nothing in the script is a contract for the midi crate.

## 2026-11-10: The Week 0 listening test uses sounds Claude synthesises
Supersedes the 2026-11-09 entry "The Week 0 pre-check plays the founder's own synths through MIDI". The founder's call: assembling patches in Reaper tests the founder's taste in other people's synths, and Claude could not evaluate the result; "your sound creation is ultimately what's required here." So the test is now `research/sketches/render.py`, which renders a take to audio through palettes written in `research/sketches/sketch.py`, and a listening page. `precheck.py` (MIDI out) stays as an optional export; nothing depends on it. Consequence for the plan: palettes are authored by Claude first and judged by the founder's ear, not hand-tuned by the founder (MASTER-PLAN §2 and §5 still say the latter until the re-baseline).

## 2026-11-10: Calls made in the sound sketch
Throwaway Python, so none of this binds the Rust engine; recorded because the listening verdict will be about these choices.
- **Three palettes:** rubber (clean pitch-drop kicks, FM snaps, bubbles, an FM bass), crushed (clipped, folded, bit-crushed, with the mouth's transient layered in), struck (the mouth's own transient excites membrane, comb and glass resonators). Roll 1 is a designed default; later rolls are seeded variations and may turn some hits into short ratchets. Synthesis runs at twice the take's rate. Mono. No bus effects.
- **Which onsets are hits.** An onset is a phrase accent when a pitched stretch of 300 ms or more starts within 60 ms of it, or when it falls inside a pitched stretch. It is dropped when its peak is under 18 dB above the take's floor, or when strength is under 1.5 and rise under 22 dB. On AVP's improvisations 97% of annotated hits stay hits (the rest are mostly pitched "bmm" kicks, which become bass notes) and the drop rule removes 30 unannotated onsets for 2 real ones.
- **Roles.** Kick by low-band punch (the upper of two clusters of how far the hit lifts 60 to 200 Hz above that band's floor in the take, if the clusters sit 6 dB apart), then snare against hat by two clusters of log centroid. 61% against AVP's labels with 92% kick recall; three-way clustering on brightness, tilt and decay got 60% but only found the founder's breathy kicks when low-band punch was used. Splitting kick from snare by brightness inside the punchy group made it worse (55%).
- **The phrase is eager,** as the founder asked: a frame is tonal if the decoder called it voiced or gave it a voiced probability of 0.25 or more, provided it is 15 dB above the take's floor (which silences the fan tone). Gaps under 60 ms are bridged; runs under 80 ms dropped.
- **Listening files** are normalised to -16 LUFS (BS.1770, gated) and soft-clipped above 0.7 so palettes compare at equal loudness. For listening only.
- **A control render** permutes role, velocity, brightness and length among the hits, keeping their times. It tests whether the performance is audible in the result.
- **Verification is by measurement** (levels, attack timing, spectrograms, the page driven in a browser). Claude cannot hear the output; every sound judgement is the founder's.

## 2026-11-10: Re-evaluation: what is accepted
Twelve Sonnet reviewers and twelve skeptics re-evaluated the repository (`docs/research/09-re-evaluation.md`, raw findings in `09-findings.md`). Accepted: sound work comes before any more infrastructure; `core` and the render contract are frozen (no new tests or reviews) until a real voice, lens or app needs a change; the onset detector's dependence on input gain is a bug to fix next, together with a noise-floor primitive in evidence; unattended sessions should end in something the founder can listen to. Not accepted: deleting built machinery (migrations, the edit language, the exact-float writer), which costs nothing to keep. Deferred to the founder: re-baselining MASTER-PLAN, the golden set's order, the name. Until the plan is re-baselined, a DECISIONS entry dated after the plan's version wins where the two conflict.

## 2026-11-10: Round 2 of the listening test renders loops, not the whole take
The founder's verdict on round 1: "none of the three samples hit the mark. the crushed sounds the best tonally, but i think all three lack musicality and are not sufficiently rhythmic", with small usable sections in each. The founder then suggested more unconventional synthesis (aggressive filtering, wavetable, FM, west coast) and "generating a loop or palette based on the input but not strictly attempting to match it", accepting that this loosens the performance-to-sound feedback the final product needs. `research/sketches/loop.py` therefore takes the performance as material and feel rather than a score: beat tracking (a velocity-weighted pulse train, autocorrelation with a broad prior around 100 BPM, Ellis's dynamic-programming tracker) finds the tempo of the beatboxed stretches; the best-scoring two bars (hits on the 16th grid, kicks on downbeats, snares on 2 and 4) become the pattern and another two the fill; hits keep the performed swing and half of their remaining timing deviation; the most melodic 10 s of humming becomes a bassline in its Krumhansl-fitted key that plucks on the kicks. On the founder's take: 109 BPM, swing 0.21 sixteenths, A minor, 8 bars of 17.6 s.

## 2026-11-10: In a loop, the snare is the sound on beats 2 and 4
The founder's backbeat sound is loud between 1 and 8 kHz with little above (high-band ratio about -10 dB), while the off-beat hats sizzle above 8 kHz (about -2 dB); round 1's brightness split had called the backbeat a hat, which left the loop with no backbeat. Within the beatboxed stretch the pattern comes from, the non-kick hits now split at the midpoint between the median high-band ratio of the pattern's backbeat hits and that of its off-beat 8ths, and the backbeat side is the snare. This is a lens decision that uses metre; it does not help in general (a plain two-cluster split on the same ratio scores 60.8% on AVP against 61.0% for the centroid split), so it is used only where a bar exists. Kicks are still found by low-band punch.

## 2026-11-10: Six palettes designed by Sonnet agents, checked by measurement
Six Sonnet designers each wrote one palette in `research/sketches/palettes/` with a different approach (westcoast: complex oscillators, wavefolders and low-pass-gate pings; fmmetal: feedback phase modulation on one inharmonic ratio family; filterscream: wavetables and driven resonant filters, acid bass; voicecross: the founder's own sounds vocoded, ring-modulated and resampled; plugins: Ultra Analog Session, Lounge Lizard Session and Airwindows hosted through pedalboard, patches found by measured search; glitch: a tight crushed kit with ratchets, stutters, half-time and dropouts on the grid). A second Sonnet agent per palette checked determinism, the rules (no bus effects, no sample libraries) and bugs, and fixed three: a click at the end of fmmetal's voices, voicecross's "octave down" layer that went an octave up, and a DC offset from plugins' asymmetric clippers. Known and accepted: plugins is not sample-identical between runs (Ultra Analog keeps free-running state; differences around -46 dB); Surge XT is not installed (an old Surge 1.0 component is, and loads as a two-parameter effect), so plugins uses the AAS instruments; most palettes put 20 to 40% of their power below 100 Hz against 13% in the founder's own sounds, a taste call left to the ear.

`research/sketches/measure.py` is the proxy for listening: punch (hit peak over what was already sounding), drone (how often the 30-150 Hz band stays near its loudest), on-grid share of transients, and whether rendered level and brightness follow the performed ones. On the corrected loop, roll 1 of every new palette has 2 to 3 times round-1 crushed's punch (11.5 to 20.3 dB against 6.2) and about twice its on-grid share (50 to 62% against 26%), and follows the performed brightness (0.41 to 0.69 against 0.12). None of that says the sound is good; it says the renders are tight and responsive, so the founder's ear is spent on character.

## 2026-11-10: A region reroll need not be audible on a hit that is all take
`region_reroll_locality` asserted that rerolling a hit's seeds always changes the audio. Proptest found a hit at full mouth amount with no breath: the toy backend then plays only the take's slice, which no seed touches (and with no take, silence), so the reroll is rightly inaudible. The audibility checks (region and Mangle rolls) now apply only to hits with some synthesised body (mouth under 127 or breath above 0). The renderer is unchanged; the shrunk case is kept in the proptest regressions file.

## 2026-12-12: Round 2's listening page was broken; page writers now check their script
The founder could not use round 2's page in LibreWolf or Edge. A `//` comment added in round 2 landed in the middle of a one-line loop and commented out its closing brace, so the page's script never parsed: no rows, no audio, in any browser. Round 2's in-browser check had run before that edit. Both page writers now go through `render.write_page`, which runs `node --check` on the filled-in script when node is installed and stops the run if it fails.

## 2026-12-12: Loops wrap their tails, and renders are compared by a sameness measure
Renders used to be cut at the loop's last sample, which dropped the final tails and made the page's repeat click. `loop.wrap` now folds everything past the loop's end back onto its start, so the last bar's tails ring into the first when the loop repeats; every palette's output goes through it.

The founder heard round 2's nine samples as too similar to each other. `research/sketches/diversity.py` measures that with two classic music-similarity measures: timbre as a single Gaussian over MFCCs compared by symmetrised KL divergence (Mandel and Ellis 2005), and motion as fluctuation patterns (Pampalk 2006), each scaled so the median pair of the pool is 1.0. On round 2 it recognises every palette's two rolls as nearest neighbours, so it sees palette identity; it shows the six palettes' timbres spread widely while their motion stays close, because all six play the same pattern, groove and bass. It picks the subset most unlike each other for sending, and checks new work against what came before. It says nothing about whether anything is good.

## 2026-12-12: Round 3 is six ideas, each with its own relationship to the performance
Round 3 changes more than timbre. Each of six ideas has its own sound world and its own way of using the take: prepared (Cage-style prepared piano strings struck by the mouth hits, as performed), chirp (dispersion: allpass chains and spring resonators, with chirp ratchets), bytebeat (integer formulas clocked so the counter's bits fall on the 16th grid, the pattern as bitmasks), chaos (nonlinear feedback networks kicked by each hit, the pattern in half-time), breath (the take's own breath, room and noise as a tuned bed the groove carves), and pulsar (pulse trains whose rate sweeps from roll into pitch, after Roads). Each must evolve in bars 5 to 8. As in round 2, one Sonnet designer writes each and a second Sonnet agent reviews and fixes it. numba is added to the research environment for per-sample feedback loops; nothing from it reaches Takedown.

## 2026-12-12: Toolchain 1.100.1; dependencies nothing uses yet are dropped
The pin moves from 1.99.1 to 1.100.1 (released 2026-11-25). Clippy 1.100 flags two index loops in `evidence` (`needless_range_loop` in the SuperFlux band loop and the pitch-candidate loop); both now iterate directly, with the same arithmetic. Cargo 1.100 warns about unused dependencies by default: the app stub's `takedown-core` dependency and the workspace entries for `takedown-drums`, `takedown-render` and `takedown-midi` (declared, never used through the workspace table) are removed. Each comes back with the first code that uses it.

## 2026-12-12: Round 3 second pass, sibling rolls, and one sample per idea
After the first pass, Claude read the spectrograms and the measure: chaos settled into steady harmonic tones after every kick (its "chaos" measured 0.33 from round 2's westcoast in timbre), prepared held a 200-400 Hz drone under everything, pulsar's kick was a half-second siren where the brief asked for an 80 ms thud, and every palette's roll 2 sat 0.12 to 0.26 from its roll 1, a near copy. A second Sonnet pass per palette, each reviewed against the diff, fixed those and made roll 2 a sibling: `params(rng)` picks one of two or three designed variants (a different relationship to the groove: half-time, double-time, three against four, a five-beat chirp train) and jitters within it, so a reroll changes the arrangement and not only the dials. A reroll that sounds the same is a dead die; that matters for the product's dice, not just for this page. Rolls now sit 0.42 to 1.34 apart.

Reviewers removed a soft knee that chaos had placed on its summed mix (limiting on the sum, against the rules). Chirp keeps one static gain per bar for bars 5 to 8, fitted once from its own render so the second half is not quieter; it is applied to events, not to the summed signal, and a Rust port would have to author it, since the lens cannot see audio. Formula keeps a 12 Hz DC blocker on its sum: its voices are unsigned 8-bit, so without one the output sits off zero.

The bytebeat idea is named `formula` (its designer's name, kept). Six samples went to the founder, one per idea, choosing each idea's roll so the set's closest pair is as far apart as possible (0.82): the founder asked for fewer, more representative sends, and the greedy farthest-point pick had taken both formula rolls and no chirp. The page carries both rolls of every idea plus round-1 crushed as the tonal reference the founder preferred.

## 2026-12-12: Onsets are found relative to the take's own floor; the floor is a primitive
The re-evaluation's gain bug is fixed. SuperFlux compresses each band as `log10(1 + m)`; that `1` was tuned on 16-bit integer samples, and on float samples in [-1, 1] the knee sat near -29 dBFS for white noise, inside normal recording levels (the founder's take and AVP both sit 40 to 50 dB below it at their floors). Most of the detection function was near-linear, so it shrank with gain while the pick threshold stayed put: AVP recall at ±25 ms was 93.5, 80.6, 42.7 and 7.3% at 0, -10, -20 and -30 dB.

Each band is now compressed relative to its own floor, `log10(1 + max(m, floor) / (floor * K))`, where the floor is that band's 10th-percentile magnitude over the take and `K` puts the knee 45 dB above it. Gain and FFT length cancel in the ratio, so the detection function no longer depends on recording level or capture rate (the old knee also moved between 44.1 and 48 kHz). Below a band's floor everything reads as the floor, and so does the silence before the take, which removes the picked onset at 0 in a take that starts in room tone. The margin was swept on AVP at full level: 20, 30, 40, 45 and 50 dB gave F 81.5, 86.8, 91.0, 92.4 and 92.4; 45 keeps recall (96.0) where 50 trades it for precision. The cost: a hit needs to peak about 25 dB above its bands' floor to pass the default pick (23 dB was missed in a synthetic test, 26 dB found). The founder's hits sit 30 to 46 dB up.

The floor is offline: the detector holds every frame's band magnitudes until the take ends (about as much memory as the audio). A live monitor will need a running floor (minimum statistics) in its place; the per-band design takes one without other changes.

The primitive asked for, level above the take's noise floor, is `floor::noise_floor_db`: the 10th percentile of frame loudness (the percentile the research lens has used since round 1), ignoring digital silence. It is a pure function of the stored `LoudnessDbA` column, so the lens computes it from saved evidence and `core`'s frozen column set and file format do not change; `Analysis::noise_floor_db` holds it for a fresh analysis, and `cli analyze` writes `above_floor_db` per frame. No threshold on it was added to the default pick: on the founder's take the fix alone moves the picks that peak under 20 dB above the floor only from 14 to 12, and dropping those is a lens decision (the research lens drops onsets under 18 dB already). `ANALYZER_VERSION` goes to 2 and the provenance records the floor percentile and margin, so cached v1 evidence is not reused. `score.py avp --gain-db G` scores scaled copies, so gain dependence stays measurable.

## 2026-12-12: Round 4 renders the whole take as a piece
Round 3's verdict asked for abstract sections and less of one beat, so `research/sketches/form.py` renders the whole take in its own order: each beat section with its own pattern, each hum, whistle and noise passage as an abstract section that the palette renders in its own world (`render_section`). This is rendering what the founder performed, in the order performed; it is not an arranger, and nothing in it is a looper, layers or a piano roll.

The calls, all research-lens choices for this take and open to change:
- **Labels from evidence, thresholds read off the founder's take.** Pitched for 40% of the surrounding second means hum (whistle above 500 Hz); 7 hits a second over 4 s means noise (the founder's densest beatboxing peaks at 6.5, the noise passage averages 7.3); 1.5 a second over 2 s means beat. A pulse-regularity test did not separate beatboxing from noise on this take (autocorrelation peaks of 0.02 to 0.06 for both), so density decides.
- **Bars.** Beat sections count at half weight per second, since their patterns repeat and the founder asked for more of the abstract; at least 4 bars, even, since a pattern that changes every 2 bars is restless. Abstract material plays at no less than 0.75 of the take's speed and is cropped to its most pitched (or, for noise, densest) window instead of rushed: at 0.45, as a plain proportional fit gave, a hummed melody runs at twice its speed. The founder's take gives 41 bars, 90 s, about two thirds abstract.
- **One tempo and swing** for the piece, from the beat section whose 2-bar window scores best.
- **Each section's level is pulled to within 6 dB of the median section's**, as a static gain per section, for listening; like the final loudness match it is not part of the sound and the product will not do it.
- **`Section.fit`** is the take's audio over the section, time-stretched to the section with pitch kept, using Rubber Band through pedalboard (GPL, already in the register for research only). Palettes may use it as an exciter or modulator; the mouth reference plays it, so the founder can hear their own material in the same form.
- **Lead rolls** for the single-palette pieces follow the round-3 verdict: formula, pulsar and prepared lead with roll 2, breath with roll 1 (its pad); beat sections alternate the lead and the other roll. One mixed piece takes each kind of section from the palette whose verdict suits it: beats from formula and pulsar in turn, hums from the breath pad, the whistle from prepared, the noise from chaos.

## 2026-12-12: The docs are brought up to the code, and MASTER-PLAN v1.3 re-baselines after three rounds
A Sonnet workflow updated the docs: one editor per doc, an adversarial verifier after each, and a final check that the docs agree with each other. Every number was traced to code, a scoreboard in `research/out/` or a DECISIONS entry. What it decided:
- **`docs/design/core-types.md` follows the code.** Core and the render contract are frozen, so where the design panel's text and the code differed, the code won. Examples: `SeedTree::trigger_seeds` takes a `TriggerGroup` (already recorded above under "Trigger seeds key on role"); `Evidence` allows NaN in four columns; `Interpretation::validate` leaves the take and rate checks to `check_evidence` and `check_track`; `Project::alloc_id` returns `Result`. Items the doc specifies and the code lacks (quantise, `reattach_anchors`, `takedown-midi`, the render lens) are kept and marked "not yet implemented".
- **The licence register covers the research Python dependencies.** numpy, scipy, matplotlib, mir_eval and the transitive packages in `research/uv.lock` were added, all research-only and never linked. The Rust transitive row was rechecked with `cargo metadata --offline`, and every crate offers a permissive option. unicode-ident carries Unicode-3.0 data terms, which are GPL-compatible but should be acknowledged if a binary is ever distributed.
- **MASTER-PLAN v1.3.** The 2026-11-10 addendum asked for §2, §5 and §6 to be re-baselined once the founder had listened; he has judged three rounds.
  - §5 now counts sessions, each ending in a file he can listen to, instead of weeks. Sessions 1 to 3 come from `docs/research/10-feature-scope.md`.
  - The v1.2 week-4 gate is retired as written, since round 3 judged loops of one take with no Mouth amount and no dice. The gate now sits on the first Rust voice: a blind pool of the Rust render, the Python render and a control render, with a reason recorded for each verdict. The v1.2 pivots stand.
  - Week 0 is marked done on round 3's evidence. Gate E1 stays as written and is marked partly met.
  - Risks 12 to 15 are added: the trite loop, codec sheen, thresholds read off one take, and a Rust port losing the sound or bending the contract. Risk 11 names the founder's listening time.
  - The hard rules, §1, §3, §7 and §8's architecture are unchanged.

  This entry is the record of the revision. The founder can overrule any of it.

## 2026-12-12: Listening rounds follow a written protocol
After round 3 the founder said the blind page "was well-structured" and "a good way to consolidate feedback rounds". `docs/LISTENING-ROUNDS.md` now holds the protocol and a verdict log for every round. The protocol covers:
- designer and reviewer agents, with measurement before anyone listens;
- the blind page with a saved shuffle;
- the scale (no, close, would use, plus the "couldn't make this another way" tick);
- the copy-out format.

Working rules, open to the founder's change:
- **About six renders per round, one per idea,** picked with `diversity.py --pick`. A second roll goes in only when the reroll is what is being tested. Round 3 sent 13, and he tired of the beat by H.
- **Pages are opened from disk.** They preload all their audio and work from `file://`; round 2's failure was a script that never parsed, not the scheme. If a page ever has to be served, the server must answer range requests. `python -m http.server` does not: it answers a `Range` request with 200 and the whole file.
- **Round 3's letters are inferred, and logged as inferred.** "Low bitrate-style" on D is an open item until the sheen audit finds its cause.

## 2026-12-12: The feature scope, and the calls it rests on
`docs/research/10-feature-scope.md` scopes what comes after round 3 through five lenses: instruments and per-voice mangle, the app, engine capability, workflow and left field. Each lens had a Sonnet scout, and a Sonnet critic that tried to cut each proposal. The scope holds the ranked picks, the cuts and the reasons, three sessions of sequencing, and listening questions only the founder can answer. The calls:
- **The next gains are in the shape of the piece, not another palette.** In order: a hum pad, seams between sections, one crossed section (hum as rhythm, beat as melody), a longest-run cap on any one beat, and a sheen audit for round 3's D.
- **The first Rust voice is Formula 2, in `crates/drums`.** The v0.1 crate list stands. Tempo and swing reach it as static voice params, so the contract is unchanged. How a hit maps to MPE notes is decided before the port, so audio and `.mid` round-trip.
- **The contract batch is gated, not dated.** The change to the render contract and core starts only when two things exist: a written list of contract bends from each of Formula and Pulsar, and the texture bed's note on the 50 ms silence reset. The likely content is hits that carry pitch, a section or energy lane, and a tail rule. It lands as one reviewed change with a `RENDER_CONTRACT_VERSION` bump.
- **The sheen audit comes before any port of the prepared voice.**
- **Verdicts become data** (planned, session 2). Each page writes a `manifest.json`, and verdicts live under `docs/verdicts/`, one JSON per round, with each letter mapping marked recorded or inferred. There is no automatic picker steered by verdicts: with 13 labels it would pull toward what he already likes, against left field.
- **Thirteen proposals are cut**, each with its reason in §4 of the scope. Among them are live input, a learned timbre mapping, a formant choir and section repair. RAVE's official models are CC non-commercial: a listening reference at most, never shipped.

## 2026-12-12: Round 4's beat patterns are chosen for groove, and five palettes learn abstract sections
- **Groove, not density.** `loop.window_score` sums every on-grid hit, so the densest two-bar window won. On the 44 to 77 s section that meant 27 hits, 20 of them snares: the "scattered" feel the founder named on M. `form.groove` re-scores each candidate pattern:
  - minus 0.6 for each hit past 18 in two bars;
  - plus 1.5 for each downbeat kick, up to 2;
  - plus 1.0 for each backbeat snare, up to 4;
  - minus 3 when the pattern has fewer than 2 kicks.

  The fill is the best-scoring window at least 8 beats away. The weights were set by reading the patterns they pick, not tuned against a verdict; that section's pattern now has 16 hits. `loop.py` is unchanged, so round 2 and round 3 renders do not move.
- **`render_section` in breath, formula, pulsar, prepared and chaos.** Each was written by a Sonnet designer and fixed by a Sonnet reviewer. Each renders hum, whistle and noise sections in the palette's own mechanism:
  - synthesised, not played back: `Section.fit` is used only as an exciter or control (breath scrambles it to air; the others use notes, contour, level and hit transients);
  - no bus effects; every tail hands over into the next section.

  `render_loop` now takes any even bar count of 4 or more, keying its "bars 5 to 8" rules to the second half of the loop. At 8 bars it is bit-identical to round 3, checked by re-rendering round 3's loop. The exception is prepared, below.
- **Prepared's top end is cut.** On round 3's loop, its hats and snares rang sparse inharmonic lines out to 22 kHz, the likeliest source of the "low bitrate-style" note on D. Modes are now capped at 9.5 kHz and lose gain and ring time above 5 kHz, and three low-passes follow the drive. The loop's energy above 8 kHz goes from 10.1% to 0.1%, and its centroid from 2,680 to 571 Hz. That is darker than intended, and the chimes on D were what the founder liked, so a blind A/B of the loop before and after goes with the round. This goes against the scope's "one suspect at a time" for the sheen audit: if the A/B prefers the old loop, the audit takes the suspects apart.
- **What was sent.** Six pieces (one per idea plus the mix), the reference, and the pair. Each piece is 90 s, so the round is about ten minutes of listening, the upper end of the six-render target.

## 2026-12-12: Formula in Rust: what the voice reads, how it maps to MPE, and what stays static
Session 3 ported the formula sketch to `takedown_drums::formula` (STATUS, "Formula in Rust", lists the parity numbers and the contract bends). The calls the code does not explain:
- **How a hit maps to MPE, so audio and `.mid` round-trip.** The voice reads only what the planned MIDI projection carries:
  - From each hit, its time, role, velocity and brightness. These project to a note on the role's key (GM drums through `RoleMap`), its velocity and CC74.
  - From each bass pluck, its gate time and the pitch at gate on. A pluck projects to a phrase-lane note whose key is the lower median of the span's pitch frames.
  - The lens holds the pitch flat over each span, so that key is the latched note and no pitch bend is needed.
  - It reads nothing from breath, mouth, `amp_db`, the vowel curves or a hit's length (the length only keeps the voice active), so a `.mid` written from the track and read back renders the same audio.
- **Tempo, swing and the roll are static voice parameters, not track data.** They are: ticks per second, seconds per 16th, swing, slots in the loop, the sample where the loop starts, and the roll's machine settings (kick family, operators, ratios, hold and bit depth). The `.mid` carries the tempo in its tempo map. It has no slot for swing or the roll, so a `.mid` alone re-renders this voice only together with the project or export that holds them. Moving them into the track (a tempo map, a section lane) is contract batch work.
- **The thin path in is an export, not a take.** `takedown render` reads JSON written by `research/sketches/formula_export.py`: the hits and plucks per 16th slot after the roll's remapping, read back from the sketch's own tables, with 7-bit velocity and brightness. The plan's `takedown render IN.wav` waits for a Rust loop lens. The export is read through `core::migrate::load` with `schema_version` 1.
- **Parity is bit-exact on the byte stream, with one stated tolerance.** Before the DC blocker the voice must equal the sketch byte for byte. After it, the outputs agree within 1e-5 once 0.2 s have passed, because the sketch's high-pass starts from rest at the loop's start and the voice's carries over from the previous cycle. Where a remapped roll moves a bass note's start or changes its note without a pluck, the voice re-plucks, and the export marks that pluck approximate. The committed fixture masks the windows after such plucks; round 3's loop has none.
- **The level is fixed at -6 dB after the DC blocker** (`OUTPUT_GAIN`). The sketch scales each whole render to a 0.9 peak, which a voice cannot do. A one-pole high-pass keeps a signal within twice its input's range, so half level never passes full scale. The blocked stream reaches 1.45 on round 3's loop, and the voice's peak there is 0.73.
- **The voice is active from one event to the next within a bar.** Each hit lasts until the next event if that comes within a bar, otherwise 0.25 s. Each pluck's gate lasts until the next pluck, at most a bar. The ghosts and buzz run through a loop as in the sketch, and a silence longer than a bar lets the voice go quiet and the driver reset it.
- **Two cycles by default.** The sketch's tables wrap, so the first cycle primes the state the second starts from; `--last-cycle` writes the cycle the sketch renders.
- **The gate pool is built, not judged.** The page puts Rust, Python and a control at rolls 1 and 2 behind the founder's own sounds. The control is his hits shuffled in role, velocity, brightness and length, times kept, played by the Rust voice. Rust and Python are identical past the first 13 ms, so their A/B can only come out even. What the gate learns from this voice is whether the control sounds worse.
