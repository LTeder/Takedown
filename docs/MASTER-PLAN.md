# Takedown: Master Plan v1.3

*2026-10-20. Supersedes research docs 00 through 04 where they conflict, and revises v1 of this plan after the founder's pushback. Distilled from the four research passes (research/01–04), the founder discussion recorded in research/00 §8, the four adversarial reviews (research/05–08), and the founder's direction on aesthetic and workflow. Decisions made after this date go in DECISIONS.md.*

*v1.2, 2026-11-09: the founder approved three changes from the first build pass (render hooks driven by a core-owned driver, gate spans instead of a gate curve, f0 at capture rate). They are folded into §3, §4.1 and §4.6 below; the reasoning is in docs/design/core-types.md and DECISIONS.md.*

*v1.3, 2026-12-12: re-baselined after three listening rounds. §2's aesthetic, palette, randomness and evidence rows, §4.3, §4.4, §4.5 and §4.6, all of §5 and all of §6 changed; the hard rules, §1, §3, §7 and §8's architecture did not. Folded in: the DECISIONS entries from 2026-11-10 and 2026-12-12 that change or extend the plan (each cited by date and title where it applies), the round 3 verdicts (`docs/STATUS.md`, `docs/LISTENING-ROUNDS.md`) and the scoped feature list (`docs/research/10-feature-scope.md`). §5 now counts sessions that end in a listenable file, not weeks. Round 4 has no verdicts yet, so nothing here rests on it. Where a later DECISIONS entry conflicts with this plan, the entry still wins.*

---

## 1. What Takedown is

An open-source Rust tool. You bark an embarrassing beatbox fill, hum a squeal, breathe a whoosh, and it renders something that belongs on a JPEGMAFIA, Death Grips, SOPHIE or Aphex Twin record. Percussive and noisy sounds are the priority. Tonal input is an expression source, not something to transcribe cleanly: the founder plays piano and does not need voice-to-notes. It also exports what it rendered as MIDI/MPE describing the same performance, so a hit can trigger Serum or a drum rack in the DAW instead.

**The interface thesis.** The translation from voice to machine sound is subjective. The product is the minimal interface that yields the maximal range of expression: a handful of sliders, dice per aspect with locks, a palette selector, play, and export. You nudge and reroll until it sounds right. Everything else (recording takes, comping, arranging, mixing, reverb, OTT) is Reaper's job.

**What makes it different from DDSP-VST, Neutone and Baby Audio Humanoid:** those resynthesise the voice through a fixed model in real time. Takedown listens to the whole take offline, decides what each sound *is* (hit, pitched, noise), and renders a designed sound whose body is synthesized and whose character comes from a mangle stage, with the voice's own transient, loudness, brightness and breath shaping every hit. The voice is never heard as a voice unless you want it as raw material.

---

## 2. Decisions

| Topic | Decision | Why |
|---|---|---|
| Language, framework | **Rust.** eframe standalone first; nice-plug VST3+CLAP plugin in v0.2 | Founder preference; stack verified viable 2026-10 |
| License | **GPL-3.0-or-later everywhere.** Surge XT is a reference oracle, never copied, so "or-later" holds | Founder wants libre |
| First shell | **Minimal standalone app:** record or drop a take, evidence overlay, sliders, dice, play, export. No looper, layers, piano roll or comping, ever in v0.1 | The nudge-and-reroll loop needs a live window; a CLI round trip kills it. Reaper does recording and editing better than we will |
| Priority | **Percussive and noisy first, tonal as expression.** No note transcription goal | Founder plays piano; the target palette is drum and texture design |
| Aesthetic target | Hyperpop, industrial, glitch, braindance: SOPHIE, Death Grips, JPEGMAFIA, Aphex Twin, "sounds like it came from Serum". Read from three verdicts: abstract sections over one repeated loop, pads that read as musical, reinterpreted grooves over literal ones, not rhythmically scattered, no codec sheen. Musicality and rhythm over literal fidelity; eager in the sound path, conservative in evaluation | Founder's stated palette; the reading is from `docs/LISTENING-ROUNDS.md` and is revised by each verdict |
| Effects boundary | **Mangle is synthesis, polish is the DAW's.** In the engine: drive, wavefold, hard clip, bitcrush and decimation, resonant filter screams, pitch envelopes, transient shaping, ring-mod and cross-mod against the voice. In Reaper: reverb, delay, compression, OTT, EQ, limiting | The target sounds are defined by distortion and modulation, not by a cleaner oscillator |
| Canonical object | **`ControlTrack`** (200 Hz curves + triggers) compiled by a lens from parameter-free `Evidence`. The renderer never sees notes. MIDI/MPE is its serialisation; audio is a backend rendering it | Audio and MIDI must never disagree; one object, two outputs |
| Voice as material | **Yes.** The take, sliced at onsets, pitched, crushed, folded and stuttered, as a parallel layer under synthesized bodies. Not a sample library | On-palette; "your bark is the raw material" is not a sampler |
| Sound engine | **Assemble.** Mutable Instruments DSP (MIT; Rust Plaits port with 24 engines incl. FM, wavefolder, noise, modal, string, speech, analog kick/snare/hat) plus an own conditioning layer, mod matrix, mangle stage, subtractive voice, harmonic+noise voice, noise-texture voice, voice-mangle voice. Rings-style resonator and Warps-style cross-modulation ported later | The control and mangle layers are the product; Plaits' three smooth macros per engine make dice and learned mapping work |
| Randomness | **Seed tree, per-aspect dice (body, mangle, timing feel, mouth amount, pitch reading), per-slider locks, draws constrained to a palette.** A reroll must change the arrangement, not only the dials: it picks among two or three designed variants, then jitters inside one (2026-12-12, "Round 3 second pass, sibling rolls, and one sample per idea") | Randomize is only useful inside a small, smooth, coherent space; round 3's rolls started 0.12 to 0.26 apart, a dead die, and after the fix sit 0.42 to 1.34 apart |
| Palettes | Named sets of voices, body presets and mangle ranges. **Claude authors them and the founder judges by ear** (DECISIONS 2026-11-10, "The Week 0 listening test uses sounds Claude synthesises"). A palette is a sound world plus a way of using the performance, not a timbre alone (2026-12-12, "Round 3 is six ideas"). Round 3's ideas are the starting set: prepared (struck prepared-piano strings), chirp (dispersion and springs), formula (integer formulas clocked to the 16th grid), chaos (feedback networks), breath (the take's breath as a tuned bed) and pulsar (pulse trains with a rate sweep). Rubber, Crushed, Glitch and Breaks from v1.2 are retired as names; crushed (round 1) stays as the tonal reference. The founder may still write their own | Round 1's three palettes missed (no musicality, not rhythmic enough); round 2's six sounded alike; round 3's 13 marked renders (six ideas, two rolls each, plus crushed 1) drew 5 would-use, 7 close, 1 no. The dice needs a space, and each idea is one |
| Pitch model | **DSP only in v0.1** (pYIN/Viterbi); retrain SwiftF0 or PESTO on clean data only if DSP fails on hum or noise | No off-the-shelf f0 checkpoint is shippable under the clean-data rule |
| Neural rendering | **None in v0.1.** v1: sound matching onto the project's own engine (CMA-ES first, learned second). DDSP only ever as an optional acoustic-instrument backend | Sound matching trains on voice alone, which is clean data; DDSP has nothing to learn for synth output |
| Drum classification | Per-user MFCC/envelope features with a nearest-neighbour head, confidence gating, soft role assignment that the dice may override | 84% on AVP with no model; stays clear of the CNN-specific claim in US11978473B1 (not legal advice) |
| Evidence | Parameter-free observations: top-3 f0 candidates with salience, voicing probability, loudness, brightness (harmonic units + tilt), breathiness (CPP), 2-D vowel embedding, onset candidates, per-frame class hints. Onsets are found relative to the take's own floor, so they do not depend on input gain or capture rate (analyser v2; 2026-12-12, "Onsets are found relative to the take's own floor; the floor is a primitive"). Level above the floor is `floor::noise_floor_db` over the stored loudness column | Every slider move must be lens work in milliseconds, never re-analysis |
| Project state | Directory (`project.json` + `audio/` + `cache/`); audio content-addressed by blake3; plugin host state under 100 KB later | Reaper undo carries plugin state; zips rewrite on autosave |
| Reaper companion | **Dropped from v0.1.** Export to a folder; the founder drags from Explorer. A Lua action returns with the plugin | Fifty lines of convenience with little value until the plugin exists |
| Monitoring | Dry voice only in v0.1. Causal YIN + onset monitor in the plugin (v0.2) | Hearing the instrument changes how you perform, but capture-first wins on accuracy |
| Hosting | GitHub | Codeberg's 2026 terms reject mostly-LLM-authored repositories |
| Never | AAX, ARA, cloud, telemetry, a sample library, DAW features, polyphonic voice input, MIDI 2.0 | |

---

## 3. Design principles

1. **The renderer never sees notes.** Backends take a `ControlTrack` only. Fidelity, glide, retrigger, quantise and register are lens properties.
2. **One object, two outputs.** `ControlTrack` → audio and `ControlTrack` → MPE `.mid` describe the same performance. MPE `.mid` → `ControlTrack` round-trips within quantisation, so an edited `.mid` re-renders through the same engine, and the hits can equally drive Serum.
3. **Block-size invariance.** Render output is bit-identical for any block segmentation. The driver in `render::contract` owns the block loop and calls the backend's hooks at fixed absolute positions, so every backend gets invariance from the driver rather than re-proving it. One renderer for offline and live; smoothing is a function of absolute sample index.
4. **Evidence is observation; the lens is opinion.** Nothing a slider changes lives in Evidence.
5. **Time base.** Audio in integer samples at capture rate; curves on a fixed 200 Hz grid in seconds; onsets as sample positions; musical time is a lens over a `HostAnchor`.
6. **Seeds are a tree, noise is counter-based.** `seed.derive(label, idx)`; noise = hash(seed, stream, sample_index). Rerolling one aspect or region never disturbs another. Locks are just "don't re-derive this child".
7. **Edits are time-anchored, never index-anchored.** Semantics written before the `notes` crate exists.
8. **Backends reset at silence.** Partial re-render starts from the nearest unvoiced gap of 50 ms or more.
9. **Reproducibility per (evidence hash, backend id+version, platform class).** Materialised WAVs are the durable artefact.
10. **Nothing allocates on the audio thread.** Capture goes to a ring drained to disk; renders publish by atomic swap; retired buffers free off-thread.
11. **Mangle is per-voice and ordered.** Each voice owns its mangle chain (drive → fold → crush → filter → clip, reorderable). No global effects bus exists in the engine.
12. **Licence register from commit one.** No Surge code copied; no non-commercial weights or training data; no tainted teachers.

---

## 4. Architecture

### 4.1 Canonical objects

```
Take           immutable audio + capture metadata + optional HostAnchor; id = blake3(PCM)
Evidence       parameter-free per-frame observations at 200 Hz, keyed by (take, analyzer version, model hashes)
Hit            onset-anchored event: time (samples), duration, loudness, brightness, decay slope, class scores, exciter slice ref
LensSettings   versioned: palette id, fidelity, glide/retrigger, register, mouth amount, timing feel, quantise, per-aspect seeds + locks
Edit           time-anchored override on lens output (ForcePitch, SplitAt, ForceRole, MuteSpan, ...)
Interpretation (take, evidence key, lens settings, backend ref + preset, seed, edits)
ControlTrack   200 Hz curves: pitch_st, amp_db, bright, breath, vowel[2]; gate spans linked Detached, Retrigger or Legato
               (NoteOn/Retrigger/NoteOff are derived from the links); Hit{at, anchor, role, vel, bright, breath, dur, exciter},
               where anchor is the evidence onset (identity, seeds) and at is when it fires
RenderBackend  trait: info(), prepare(rate, max_block), reset(track, seeds, at), cell(track, at), trigger(track, trig), run(track, start, out);
               called by the render::contract driver, never directly
Voice          a backend instance plus its mangle chain and body preset; a palette is a set of voices with ranges
Layer          (interpretation, materialised render keyed by interp hash + sample rate, gain, mute)
Project        directory: project.json (schema-versioned, migrations) + audio/ + cache/
```

`NoteView` and `HitView` are derived, read-only views of a `ControlTrack` for the MIDI exporter and the display; the MIDI importer produces a `ControlTrack`.

### 4.2 Pipeline

```
mic or dropped WAV ──▶ Take
   ──▶ evidence (DSP: pYIN/Viterbi top-3, voicing, loudness, brightness, CPP, vowel PCA, onsets, class hints)
   ──▶ lens(evidence, palette, settings, edits, seed tree) ──▶ ControlTrack
   ──▶ voices.process (bodies + mangle + voice-material layer) ──▶ WAV
   ──▶ MPE serialiser ──▶ .mid (hits with velocity and expression; phrases as MPE notes)
   export folder ──drag──▶ Reaper
   edited .mid ──▶ MPE parser ──▶ ControlTrack ──▶ voices ──▶ WAV
```

### 4.3 Crates

v0.1, seven crates plus a spike:

```
crates/
  core/      time, ids, Take, Evidence, Hit, ControlTrack, views, Interpretation, Layer, Project, migrations, SeedTree
  evidence/  DSP analysis, no models
  drums/     onset refinement, per-event features, per-user kNN head, doubled-sound merge, Hit events
  render/    lens(), RenderBackend, offline driver, conditioning layer, mod matrix, mangle chain,
             voices: Plaits (git-pinned mi-plaits-dsp, 48 kHz internal + rubato), VoiceMono, HarmonicNoise,
                     NoiseTexture, VoiceMaterial (take slices: pitch, crush, fold, stutter, reverse)
  midi/      MPE serialiser and parser, plain SMF
  cli/       takedown analyze | render | render-midi | batch; CSV/JSON for the eval harness
  app/       eframe + cpal (input only): record/drop, overlay, sliders, dice + locks, palette, A/B, play, export
research/    uv-pinned Python eval (mir_eval), golden set
spikes/plugin-smoke/   nice-plug VST3+CLAP + egui + input capture + drag-out, both OSes, throwaway
```

The first Rust voice (Formula 2, §5 session 3) lives in `drums` and the `render` contract; `drums` grows out of that voice, not ahead of it (STATUS, Next 4). The v0.1 crate list does not change.

Later: `notes/` (HMM segmenter, quantise, key, groove, after edit semantics are written), `infer/` (tract behind one trait, only once a model earns its place), `plugin/` (nice-plug, pinned, thin adapter), `ui/` (widgets extracted from `app` when the plugin needs them; `app` widgets depend on `egui` only, never `eframe`), `py/` (PyO3 when Python needs in-process calls).

### 4.4 Stack, verified October 2026

Toolchain: pinned to the latest stable and bumped soon after each release, 1.100.1 since 2026-12-12 (DECISIONS 2026-12-12, "Toolchain 1.100.1; dependencies nothing uses yet are dropped"). Workspace dependencies that no code uses are removed and return with the first code that uses them. Research only: numba and Rubber Band (through pedalboard, GPL) in the Python environment; nothing from either reaches Takedown.

eframe/egui 0.37, cpal 0.18 (input stream only; shared mode), nice-plug 0.4.2 + egui-baseview 0.9 for the v0.2 plugin (churning; pin to commits), tract-onnx 0.23 if a model is ever needed, rtrb, arc-swap, midir 0.11, mi-plaits-dsp (MIT, git dependency), rubato, realfft, hound, symphonia, blake3, serde, toml. Avoid: `ort` in-process, nih-plug, HexoDSP (AGPL), RAVE (NC code).

### 4.5 Sound engine

- **Conditioning layer:** clean f0 (octave repair, confidence gating, hold-through-unvoiced crossfading to noise), per-take percentile normalisation (p5–p95) of loudness, brightness, breathiness and vowel, response curves, asymmetric slew, derived vibrato and pitch deviation, non-causal zero-phase smoothing offline.
- **Mod matrix** at 32-sample block rate, per-sample ramps; MPE semantics internally.
- **Bodies.** Plaits engines (two-op and six-op FM, VA, wavetable, wavefolder/waveshaper, additive, particle and filtered noise, modal, string, inharmonic, chiptune, speech, analog and synthetic kick/snare/hat); VoiceMono (2 osc VA + wavetable, sub, noise, SVF, nonlinear ZDF ladder at 2× oversampling, formant filter, envelopes, glide); HarmonicNoise (DDSP's DSP half); NoiseTexture (multi-band filtered noise with resonant peaks, driven by loudness, brightness and breath; the whoosh and hiss voice); VoiceMaterial (the take itself, onset-sliced).
- **Mangle chain, per voice:** drive, wavefolder, hard clip, bitcrush and sample-rate decimation, resonant SVF with self-oscillation, pitch envelope (sweep depth and time), transient shaper, ring-mod or XOR against the voice or another voice. Reorderable. This is where Serum-ness, rubber and crush come from.
- **Hits.** Each hit's loudness → accent, brightness → tone and decay, duration → decay, and the hit's own 5–30 ms transient as exciter into a modal body or blended over a synthesized attack ("Mouth amount"). No two hits identical, so no round-robins. Timing is sample-accurate and pre-rolled so perceived attacks align.
- **Later:** Rings-style resonator and Elements-style exciters (MIT ports), Warps-style cross-modulation and vocoder (MIT port), granular voice-material (Clouds-style), morph pad, spectral morph in H+N form, layer-as-impulse-response convolution.
- **What the sketches settled and left open.** The Python sketches (`research/sketches/`) are throwaway and bind nothing in Rust, but three of their findings carry. A voice whose gain must be fitted from its own render (chirp's static gain per bar) needs that value authored by the lens, since the lens cannot see audio (2026-12-12, "Round 3 second pass"). Unsigned 8-bit voices need a DC blocker (formula's is 12 Hz). Limiting on a summed mix is a bus effect and stays out. Plaits has not been compared blind against purpose-built voices; do that before depending on it (STATUS, Next 3).
- **Honest limits:** acoustic kits, sampled-cymbal 909 hats, dusty boom-bap record texture, ensembles. The target palette does not need them.

### 4.6 Evidence and ML

- **v0.1 is DSP only** (see docs 08 §2 for the per-curve recipe). f0 and timbre features at capture rate; onsets relative to the take's floor, which is offline and needs a running floor (minimum statistics) for the v0.2 monitor (2026-12-12, "Onsets are found relative to the take's own floor"); resampling to 16 kHz for f0 is a speed optimisation to add if analysis time matters.
- **Roles in the sketches** are a lens choice with no kNN head yet: kick by low-band punch, then snare against hat by two clusters of log centroid, and inside a loop the snare is what lands on beats 2 and 4 (2026-11-10, "Calls made in the sound sketch" and "In a loop, the snare is the sound on beats 2 and 4"). 61% against AVP's labels with 92% kick recall. E1's 85% is still to be earned by the `drums` head.
- **Drums:** per-event MFCC + envelope features, per-user z-score, kNN with k=3, fit-time augmentation, confidence from distance ratio, 30–60 ms refractory window, "b + oom" merge. Roles are soft: the lens may reassign bodies under the dice. Teach flow in the app: perform each role a few times; a leave-one-out separability matrix comes free.
- **Model only if earned:** if DSP fails on hum or noise, retrain SwiftF0 or PESTO on clean data (VocalSet, Vocadito, NSynth, PTDB-TUG, the founder's CC0 golden set, self-made resynthesis set). If several curves fail, a single causal multi-task CRNN trained as a student of the DSP teacher.
- **Sound matching (v1):** CMA-ES fit of curve-to-parameter splines against the real engine on 10–20 s of a take, then a learned mapping. This is what Mouth amount and Timbre Follow grow into.
- **Licence rule, strict:** shipped weights only from redistributable training data. Pretrained checkpoints for evaluation only.

---

## 5. Build plan

Two people. Claude writes most code and authors the sounds; the founder records, listens, decides, reviews. Claude cannot hear, so every session ends in something the founder can listen to, and Claude checks sound by measurement and says so. Sound comes before infrastructure: `core` and the render contract stay frozen until a real voice, lens or app needs a change (DECISIONS 2026-11-10, "Re-evaluation: what is accepted"). Dates in v1.2 are dropped; work is counted in sessions. The scope behind the sessions is `docs/research/10-feature-scope.md`.

### Week 0: the existential pre-check (done, 2026-11-09 to 2026-12-12)
Run as Python sketches with sounds Claude synthesises, judged blind on a listening page (DECISIONS 2026-11-10, "The Week 0 listening test uses sounds Claude synthesises"). The founder's take is 179 s at 48 kHz: beatbox, hums, a whistle and a noise passage. `docs/LISTENING-ROUNDS.md` holds the protocol and every verdict.

| Round | What it played | Verdict |
|---|---|---|
| 1 (2026-11-10) | the whole take through three palettes (rubber, crushed, struck) | none hit the mark; crushed best tonally; no musicality, not rhythmic enough |
| 2 (2026-11-10) | an 8-bar loop at 109 BPM through six new palettes | half usable, half "a bit thin, a bit trite"; the set too similar |
| 3 (2026-12-12) | six ideas, two sibling rolls each, plus crushed 1 | 5 would use, 7 close, 1 no; 5 flagged "couldn't make this another way" (Formula 2, Pulsar 2, Chirp 2, Chaos 2, Breath 2) |
| 4 | the take as a 41-bar piece with abstract sections (groundwork committed, 2026-12-12 "Round 4 renders the whole take as a piece") | not yet heard |

Week 0's stop condition ("if none of it excites, stop") did not trigger: round 3 has five would-use renders and five flagged ones. The golden set was not recorded; its reordering is below.

### Weeks 1–2: foundation, evidence, hits (mostly done)
- Done: repo, GPL-3.0-or-later, licence register, CI on Windows and macOS with the weekly canary; `core` types and property tests; `evidence` DSP (analyser v2); `cli analyze`; `research/eval` scoring.
- Gate E1, where it stands (`docs/STATUS.md`): onset F1 at ±25 ms is 92.4 on AVP at 0, -10, -20 and -30 dB, tuned on AVP so optimistic; RPA 98.8 and octave errors 0.7 points on clean Vocadito. Not met or not measured: no golden set exists; voicing recall falls to 21.7 at 10 dB SNR and a room tone near 59 Hz is called voiced; 4-class hit accuracy at 10 shots needs the `drums` head, which does not exist (the sketches' lens gets 61% on AVP). E1 stays as written and is closed when the golden set and the head exist.
- Not done: `drums` (grows out of the first Rust voice, see below) and the plugin smoke spike.
- Golden set, reordered: record the raw material when convenient (three input levels, a throat-bass item, two seconds of room tone first) and annotate only what a decision needs. A second 5-minute take of deliberately mixed mouth sounds tests every threshold `form.py` read off the first.
- Plugin smoke spike: unchanged in content (nice-plug VST3 + CLAP, egui window, 50 open/close cycles in Reaper 7 on both OSes, pins recorded in DECISIONS, `cargo search eframe` checked before pinning). It has been deferred four times and gates every plugin-shaped UI choice, so it gets its own session with no sound work. Drag-out waits for an app.

### Sessions 1–3: sound, then the first Rust voice (replaces weeks 3–4)
Each ends in files the founder opens. Session 1 assumes round 4 has been heard; if it changes the picture, the session changes with it.

**Session 1: pads and the crossed section.** A hum pad on each hum or whistle section's own notes (breath through resonators, key from `best_key`); one crossed section, hum as rhythm and beat as melody, capped and quantised; a longest-run cap so no beat world runs unbroken; a sheen audit for round 3's D (one suspect removed at a time, on a copy). Ends in a round 5 blind page of about 6 renders with a held-back round 4 reference. Claude measures pad level and pitch agreement, the hit cap, the sheen table.

**Session 2: seams, the verdict record, a second take.** Seam treatments between sections (butt-join, tail crossfade, take-derived rise) as 6 or 7 clips; a manifest and verdict schema so the blind shuffle is saved, with section chips and marks on the page, and `docs/verdicts/` seeded from round 3 with B and L marked inferred; a 10-line recording card; an offline `takedown check` (floor, peak, clips, whether hits clear the 25 dB margin). Ends in the seam clip page.

**Session 3: Formula 2 in Rust.** `takedown render IN.wav --voice formula` in `drums` behind the render contract: the counter is a pure function of absolute sample index, tempo and swing are static voice parameters, with a block-size-invariance test and sample parity against the Python render for the same hit list. The session writes down every place the contract bent. Ends in a Rust WAV beside the Python one for a blind A/B.

**The gate, re-baselined.** The v1.2 week-4 gate (ten fills, each palette, three rolls, six renders track-ready and one not makeable another way) was never run as written: round 3 judged loops of one take, with no Mouth amount and no dice. Its nearest evidence is round 3's 5 would-use and 5 flagged renders. The gate that stands is on the Rust slice: the founder judges blind a pool holding the Rust render, the Python render and a control render (hits permuted in role, velocity, brightness and length, times kept), and records a reason per verdict. Continue if he cannot tell Rust from Python or prefers Rust, and the control render is audibly worse. Taste favours musicality over fidelity, so the ear decides. The v1.2 pivots stand: if renders sound like a mouth at every Mouth-amount setting, the exciter path is cut and hits become trigger plus parameters; if hit roles are unreliable past what the dice can rescue, the role head gets a model or roles give way to body-by-brightness.

**After session 3, in order:** Pulsar voice stage 1 (rate envelope inside the voice, thud length checked first); piano chords in, import-only MIDI that sets key and chords, once the founder has recorded a `.mid`; the texture bed (breath and noise as a span voice); the contract batch (below); the modal voice (prepared strings, blind against Plaits, gated on the sheen audit). Chaos and Chirp are not ported until a second roll decides them.

**The contract batch** starts only when Formula and Pulsar each have a written list of contract bends and the texture bed has its note on the 50 ms silence reset. It is one reviewed change: `RENDER_CONTRACT_VERSION` bump, a DECISIONS entry, `docs/design/core-types.md` updated, MIDI projection, migration and render-key tests rerun. The likely content, from the sketches: hits that carry a pitch, a section or energy lane, a tail that survives the reset. Whether the lens or the evidence owns sections is open.

### Finish v0.1 (unscheduled; opens after session 3)
- `app`: eframe window; record from cpal or drop a WAV; waveform with onsets, loudness and f0 overlay and per-segment class colouring; palette selector; six sliders (Mouth amount, Fidelity, Mangle, Timing feel, Register, Glide/Retrigger); dice per aspect with locks; A/B; play; export WAV + MPE to a folder. No text entry needed anywhere. The sliders and `HitEvent` are reshaped by the first Rust voices, not designed ahead of them.
- Later voices (Pulsar, texture bed, modal); the VoiceMono and HarmonicNoise bodies of §4.5 are built when a voice needs them; MPE parser and `cli render-midi`; perceptual-centre onset correction; `cli batch`.
- Property tests from §3 pass; a 10-minute take renders under 600 MB RSS. Analyser v2 holds every frame's band magnitudes until the take ends, so the 306 MB peak measured under v1 must be re-measured.

**v0.1 definition of done:** record a fill in the app, pick a palette, roll dice and nudge sliders with sub-second re-render, play it, export WAV and MIDI, drag them into Reaper, and have the MIDI trigger the same hits in a drum rack or Serum.

### v0.2: plugin and the monitor (about 6 weeks)
- `plugin`: nice-plug VST3 + CLAP, pinned; capture via the vocal track's input; shared process-wide worker pool; host state under 100 KB; drag-out via a vendored drag source started from baseview's own mouse handler; the app's panel reused as the editor.
- Causal monitor: FFT-YIN plus onset, provisional pitch with glide; about 20–25 ms at fmin 100 Hz.
- Reaper Lua action returns: selected item → app, latest export → take.
- `notes` lens with time-anchored edits, scale lock, quantise strength and swing, groove extraction from hit timing.

### v0.3 and v1
- Rings, Warps and Clouds-style ports; morph pad; sound matching; scat articulation (plosive → retrigger and accent, vowel continuation → legato); region reroll; "say it again" consensus; multi-task evidence model if DSP failed anywhere; AU via clap-wrapper; macOS notarisation; community dataset export with a CC0 contributor statement.

---

## 6. Risk register

Re-baselined 2026-12-12. Status is from `docs/STATUS.md` and the round 3 verdicts.

| # | Risk | Status, and the earliest cheap test |
|---|---|---|
| 1 | Renders sound like a mouth, not a machine | Not tested at several Mouth-amount settings; the Python sketches mostly use the mouth as timing and level, not as exciter. No round 3 note says a render sounds like a mouth. Test: the session 3 blind A/B and a Mouth-amount sweep on the first Rust voice |
| 2 | Hit classification confuses your snare and hat past 3–4 roles | Open. The lens gets 61% against AVP (92% kick recall); in a loop, metre splits snare from hat. Test: E1 with 5 and 10 shots once `drums` exists; soft roles plus dice as the fallback |
| 3 | Double triggers and "b + oom" merges mis-time fills; false onsets in noise and quiet stretches | Onset F1 92.4 on AVP, gain-independent. On the founder's take, 12 picks still peak under 20 dB above the floor and the 14 s noise passage gets 90 onsets. Dropping them is a lens call. Test: rise and strength on the second take |
| 4 | The dice space is lumpy, or a reroll sounds like the first | Round 3 found it: rolls 0.12 to 0.26 apart were dead dice. Palettes now carry two or three designed variants; rolls sit 0.42 to 1.34 apart. Test: `diversity.py` on every new palette, and rolling 20 times and counting usable results once a Rust palette exists |
| 5 | Mangle without the DAW's OTT and limiter sounds thin in isolation | Founder called round 2 half "thin, trite"; unresolved whether that is the sound or the missing master chain. Test: judge renders in a Reaper session with his usual chain |
| 6 | Curve jitter and voicing flicker cause warble; voicing in noise | Voicing recall 21.7 at 10 dB SNR; a 59 Hz room tone is called voiced; the whistle is untracked above 1,100 Hz. Hums are accurate by ear. Test: the eager lens setting and the floor primitive, then the second take |
| 7 | Plugin UI broken in Reaper on one OS | Untested; the smoke spike has slipped four times. Test: its own session, no sound work |
| 8 | Ecosystem churn in egui, baseview, nice-plug | Pin commits; weekly canary; toolchain follows stable. Unchanged |
| 9 | Edits do not survive re-derivation | One-page edit-semantics spec before `notes` exists. Unchanged; the edit code is built and frozen |
| 10 | Mic and room dependence of brightness and breathiness | Gain dependence is fixed (analyser v2); mic and room dependence is not. The founder's take is one mic and one room. Test: the second take and the golden set |
| 11 | Two-person bandwidth, and the founder's listening time | Seven crates, one window and one gate guard the first. The second is the real limit: each round costs one sitting. Fewer, more diverse renders per round (about 6, chosen with `diversity.py`), a blind page, a saved shuffle and a verdict record; he said the blind test is a good way to consolidate feedback |
| 12 | The sound is fine but trite: a loop, a beat, a bass | Round 3 verdict: tired of the beat by sample H; wants abstract sections. Round 4 and a longest-run cap are the response. Test: a piece judged by stretch, not by whole render |
| 13 | Codec sheen, a "low-bitrate" quality, in synthesis or the write path | Heard on round 3's D, cause unknown. It would be ported unless found first. Test: the sheen audit, then a standing check in `measure.py` if a measure separates the renders |
| 14 | Thresholds read off one take | Section labels and onset rules come from one 179 s take. Test: a second take of mixed mouth sounds and a printable label timeline |
| 15 | A Rust port loses what the ear liked, or bends the frozen contract | Test: sample parity and a blind A/B on Formula 2; a written list of contract bends per voice before the contract batch |


---

## 7. Confirmations (resolved 2026-10-20)

1. **Training-data rule: pragmatic, not strict.** The founder's view is that weights-as-derivative is mostly ignored in practice and is not a concern at this stage. When a model is first shipped, prefer clean sets (VocalSet, Vocadito, NSynth, PTDB-TUG, the golden set) and retrain where cheap, but pretrained checkpoints are not forbidden. Record provenance in `LICENSES.md` either way.
2. **GPL-3.0-or-later, with Surge XT as an uncopied reference.** Confirmed.

---

## 8. Kickoff brief for the coding thread

> Building **Takedown**, an open-source (GPL-3.0-or-later) Rust tool: beatbox, hum or breathe into a mic and get designed electronic drum and texture sounds in the SOPHIE / Death Grips / JPEGMAFIA / Aphex Twin palette, plus MPE MIDI describing the same performance. Percussive and noisy sounds first; tonal input is an expression source, not transcription. v0.1 is a minimal eframe standalone (record or drop a take, evidence overlay, palette, six sliders, per-aspect dice with locks, A/B, play, export WAV + MPE to a folder). No looper, layers, piano roll or Reaper integration in v0.1; plugin via nice-plug in v0.2. Windows and macOS build in CI from day one; Reaper is the only test host.
>
> Architecture (`docs/MASTER-PLAN.md` §3–4 supersedes everything else in `docs/`): `Take` → parameter-free `Evidence` at 200 Hz plus `Hit` events → `lens(evidence, palette, settings, edits, seed tree)` → `ControlTrack` → voices (`RenderBackend` bodies + per-voice mangle chain + a VoiceMaterial layer from the take itself) → WAV; `ControlTrack` ↔ MPE `.mid` round-trips. The renderer never sees notes. Mangle (drive, fold, crush, filter scream, pitch envelope, transient shaping, ring-mod) is synthesis and lives in the engine; reverb, delay, compression and OTT are the DAW's. Seeds are a tree with per-aspect dice and locks; noise is counter-based. Project is a directory; audio is content-addressed.
>
> v0.1 crates: `core`, `evidence` (DSP only), `drums` (onset refinement, per-user kNN head, soft roles), `render` (conditioning, mod matrix, mangle chain, Plaits via git-pinned mi-plaits-dsp, VoiceMono, HarmonicNoise, NoiseTexture, VoiceMaterial), `midi`, `cli`, `app`, plus `research/eval` (mir_eval, golden set) and a week-1 plugin smoke spike. Week 0 is done as Python sketches (three listening rounds; see `docs/LISTENING-ROUNDS.md`). The gate now sits on the first Rust voice: the founder judges Rust, Python and a control render blind. Claude authors the sounds and cannot hear them; the founder judges by ear. Licence register from commit one: no Surge code copied, no non-commercial weights or training data, no tainted teachers.

