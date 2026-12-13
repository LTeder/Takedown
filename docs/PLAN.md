# Takedown: plan

Last revised 2026-12-13.

The authoritative plan. Where another doc conflicts with it, this wins, except a `docs/DECISIONS.md` entry dated after the plan's last edit. Current state is in `docs/STATUS.md`; what the founder's ears have taught is in `docs/LISTENING.md`.

## 1. What Takedown is

An open-source Rust tool. You bark an embarrassing beatbox fill, hum a squeal, breathe a whoosh, and it renders something that belongs on a JPEGMAFIA, Death Grips, SOPHIE or Aphex Twin record. Percussive and noisy sounds come first. Tonal input is an expression source, not something to transcribe: the founder plays piano and does not need voice-to-notes. It also writes the same performance as MPE MIDI, so a hit can trigger Serum or a drum rack instead.

**The interface thesis.** The translation from voice to machine sound is subjective. The product is the minimal interface that gives the widest range of expression: a few sliders, dice per aspect with locks, a palette selector, play, export. You nudge and reroll until it sounds right. Recording, comping, arranging, mixing, reverb and OTT are the DAW's job.

**What makes it different.** Takedown listens to the whole take offline, decides what each sound is (hit, pitched, noise), and renders a designed sound. The body is synthesised, the character comes from a per-voice mangle stage, and the voice's own transient, loudness, brightness and breath shape every hit. The voice is never heard as a voice unless asked for as raw material.

**Nearest tools** (surveyed October 2026, not re-checked):
- Vochlea Dubler 2 (voice to MIDI) and DubBox (beatbox to sampled drums, loop, stems): detection and sample triggering, at $69 to $99.
- Neutone Morpho, DDSP-VST and RAVE: real-time timbre transfer through a fixed model; no MIDI out, DDSP-VST abandoned, RAVE weights non-commercial.
- TRIA (research): beatbox rhythm plus a kit prompt to drum audio, no MIDI step.
- The gap: designed (not sampled, not morphed) sound driven by the mouth's gesture, with audio and MPE `.mid` describing one performance.

## 2. Decisions

| Topic | Decision | Why |
|---|---|---|
| Language, shell | Rust. Pipeline CLI first, then an eframe window, then a nice-plug VST3 + CLAP plugin | Founder preference; stack checked October 2026 |
| Licence | GPL-3.0-or-later everywhere. Surge XT is a reference, never copied | Founder wants libre |
| Priority | Percussive and noisy first, tonal as expression. No note-transcription goal | Founder plays piano; the target is drum and texture design |
| Aesthetic | Hyperpop, industrial, glitch, braindance (SOPHIE, Death Grips, JPEGMAFIA, Aphex Twin); wants trap and more tuning and polish too. Musicality and rhythm over literal fidelity. Eager in the sound path, conservative in evaluation | Detail and verdicts: `docs/LISTENING.md` |
| Effects boundary | Mangle is synthesis, polish is the DAW's. In the engine: drive, wavefold, hard clip, bitcrush, filter screams, pitch envelopes, transient shaping, ring-mod. In the DAW: reverb, delay, compression, OTT, EQ, limiting | The target sounds are made by distortion and modulation |
| Canonical object | `ControlTrack` (200 Hz curves, triggers, gate spans), compiled by a lens from parameter-free `Evidence`. The renderer never sees notes. MPE `.mid` is its serialisation; audio is a backend rendering it | Audio and MIDI must never disagree |
| Voice as material | The take itself, sliced at onsets and mangled, may sit under synthesised bodies. Not a sample library | "Your bark is the raw material" is not a sampler |
| Sound engine | Assemble: own voices behind the render contract, Mutable Instruments DSP (MIT) where it earns its place, an own conditioning layer and mangle chain | The control and mangle layers are the product |
| Palettes | Claude authors voices and palettes; the founder judges by ear. A palette is a sound world plus a way of using the performance | See `docs/LISTENING.md` |
| Randomness | Seed tree, per-aspect dice, per-slider locks, draws inside a palette. A reroll must change the arrangement, not only the dials | A die that barely moves is dead |
| Pitch | DSP only (pYIN/Viterbi). Retrain SwiftF0 or PESTO on clean data only if DSP fails on hum or noise | No shippable off-the-shelf f0 checkpoint |
| Neural rendering | None for now. Later: sound matching onto the project's own engine (CMA-ES first, learned second) | Sound matching trains on voice alone, which is clean data |
| Drum roles | In the lens: kick by low-band punch, snare and hat by brightness, beats 2 and 4 in a loop. A per-user kNN head only if the lens fails | Measured in `docs/DECISIONS.md` (Hit roles) |
| Evidence | Parameter-free observations at 200 Hz; onsets relative to the take's own floor, so input gain does not matter | Every slider move must be lens work, never re-analysis |
| Project state | Directory (`project.json`, `audio/`, `cache/`); audio content-addressed by blake3; plugin host state under 100 KB | Reaper undo carries plugin state |
| Training data | Pragmatic: prefer clean, redistributable sets; pretrained checkpoints allowed when the founder judges them fine; provenance in `LICENSES.md` | Founder's call, October 2026 |
| Hosting | GitHub | Codeberg's 2026 terms reject mostly-LLM-authored repositories |
| Never | AAX, ARA, cloud, telemetry, a sample library, DAW features, polyphonic voice input, MIDI 2.0 | |

## 3. Principles

1. The renderer never sees notes. Backends take a `ControlTrack`; fidelity, glide, retrigger, quantise and register are lens properties.
2. One object, two outputs. `ControlTrack` to audio and `ControlTrack` to MPE `.mid` describe one performance, and the `.mid` reads back within quantisation.
3. Rendering is block-size invariant. The driver in `render::contract` owns the block loop and calls the hooks (`prepare`, `reset`, `cell`, `trigger`, `run`) at fixed absolute positions; smoothing is a function of absolute sample index.
4. Evidence is observation, the lens is opinion. Nothing a slider changes lives in Evidence.
5. Time: audio in integer samples at capture rate, curves on a fixed 200 Hz grid, onsets as sample positions, musical time as a lens.
6. Seeds are a tree and noise is counter-based (`hash(seed, stream, sample_index)`). Rerolling one aspect never disturbs another; a lock means "do not re-derive this child".
7. Edits are time-anchored, never index-anchored.
8. Backends reset at silence; a partial re-render starts at the nearest unvoiced gap of 50 ms or more.
9. Reproducible per (evidence hash, backend id and version, platform class). Golden audio gets a tolerance across macOS and Windows.
10. Nothing allocates on the audio thread.
11. Mangle is per voice and ordered (drive, fold, crush, filter, clip). There is no global effects bus.
12. Licence register from the first commit. No Surge code, no non-commercial weights or training data.

## 4. Architecture

### Objects and pipeline

```
Take           immutable audio + capture metadata; id = blake3(PCM)             built
Evidence       per-frame observations at 200 Hz, keyed by analyser version      built
Hit            onset-anchored event: at, anchor, role, vel, bright, breath, dur built
ControlTrack   200 Hz curves + gate spans + hits                                built
RenderBackend  prepare, reset, cell, trigger, run; called by the driver only    built (Formula)
SeedTree       per-aspect seeds; counter-based noise                            built
LensSettings, Edit, Interpretation, Layer, Project                              built in core, no consumer yet
Voice, Palette a backend plus its mangle chain and body preset                  not built
```

```
take.wav -> evidence (built) -> lens (hits, loop, hum and bass built) -> ControlTrack
         -> voice (Formula built) -> WAV                      (takedown render take.wav)
         -> MPE serialiser (midi built)  -> .mid                       (beside the WAV)
```

`takedown render take.wav` runs the whole path in Rust and writes the WAV and the `.mid`. The Python export the Formula voice once read remains only to regenerate its parity fixture.

### Crates

| Crate | State |
|---|---|
| `core` | built, frozen: time, ids, hits, `ControlTrack`, seeds, project, edits, migrations |
| `evidence` | built: pitch, loudness, brightness, onsets relative to the floor, noise floor |
| `render` | built: the contract, driver, offline worker, test kit |
| `lens` | built: hits, roles, tempo, the loop ("Take to loop in Rust"), hum notes, key and bassline ("Hum to bass in Rust") |
| `drums` | built: the Formula voice, bit-exact against its sketch; the arrangement of a lens `Loop` for a variant (`formula/arrange.rs`) and the export it shares with the Python parity path, turned into its `ControlTrack` (`formula/lens.rs`) |
| `cli` | built: `takedown analyze`, `takedown render take.wav` |
| `midi` | built: the SMF writer and reader and `quantise`, for any `ControlTrack` |
| `app` | removed; returns as a crate at milestone 7 |

The general Rust lens (milestones 1 and 2) is the `lens` crate beside `drums`; with "One command" it replaces Formula's export reader as the track's source. Roles live lens-side, not in `drums`. Later crates: `notes` (segmenter, key, groove), `infer` (tract, only if a model earns its place), `plugin` (nice-plug, thin), `ui` (widgets shared by app and plugin, depending on `egui` only), `py` (PyO3, if Python needs in-process calls).

### Stack

Toolchain pinned to the latest stable and bumped soon after each release. Dependencies are added when the first code uses them. Planned: eframe/egui, cpal (input only), nice-plug and egui-baseview (commit-pinned, they churn), mi-plaits-dsp (MIT, git-pinned, 48 kHz internal plus rubato), tract-onnx if a model is ever needed, rtrb, arc-swap, midir, realfft, hound, blake3. Avoid `ort` in-process, nih-plug, HexoDSP (AGPL), RAVE (non-commercial). Python is research only (numba, Rubber Band through pedalboard); nothing from it reaches Takedown.

### Sound engine

- **Conditioning layer:** repaired f0 (octave repair, confidence gating, hold through unvoiced spans), per-take percentile normalisation (p5 to p95) of loudness, brightness, breathiness, response curves, asymmetric slew, non-causal smoothing offline.
- **Mod matrix** at 32-sample blocks with per-sample ramps; MPE semantics internally (pitch offset, pressure = loudness, timbre = brightness), so the `.mid` falls out of the same mapping.
- **Bodies:** Plaits engines (FM, VA, wavetable, wavefolder, noise, modal, string, analog kick, snare, hat); own voices as needed (subtractive, harmonic plus noise, noise texture, take slices).
- **Hits:** loudness to accent, brightness to tone and decay, duration to decay; optionally the hit's own 5 to 30 ms transient as exciter into a modal body ("Mouth amount"). Timing is sample-accurate.
- **Options, with licences:** Plaits in Rust (MIT, all 24 engines, three macros each, git dependency only). Rings, Clouds, Elements, Braids: MIT in C++, no Rust ports, so a port is 2 to 3 weeks each. Surge XT and the sst-* libraries: GPL-3.0, research oracle only. fundsp (MIT or Apache-2.0): a parts bin, not the skeleton. HexoDSP: AGPL, avoid.
- **Drums without samples:** kick is a sine with an exponential pitch sweep, a click and drive; snare is two modal tones plus band-passed noise with separate decays; hat is metallic oscillators or noise, high-passed. Plaits' analog and synthetic drums cover the same ground and take loudness as accent.
- **Findings that carry from the sketches:** a gain a voice must fit from its own render has to be authored by the lens, since the lens cannot hear; unsigned 8-bit voices need a DC blocker (12 Hz in Formula); limiting a summed mix is a bus effect and stays out. Plaits has not been compared blind against purpose-built voices; do that before depending on it.
- **Later:** Rings-style resonator, Warps-style cross-modulation, Clouds-style granular, sound matching.
- **Honest limits:** acoustic kits, sampled-cymbal hats, dusty record texture, ensembles.

### Evidence and ML

- DSP only: f0 and timbre at capture rate, onsets relative to the take's floor. The offline floor needs a running (minimum-statistics) version for a live monitor.
- Conservative in `takedown analyze` and the scoreboards; eager in the lens (lower voicing threshold, hold pitch). Candidates are stored so the lens can re-decide without audio.
- Model only if earned: if DSP fails on hum or noise, retrain SwiftF0 or PESTO on clean data. If several curves fail, one causal multi-task CRNN trained as a student of the DSP.
- Sound matching later: CMA-ES fit of curve-to-parameter splines against the real engine on 10 to 20 s of a take, then a learned mapping; this is what Mouth amount grows into.
- Shipped weights come from redistributable training data; pretrained checkpoints are for evaluation unless the founder judges them fine.

## 5. Milestones

Two people. Claude writes the code and authors the sounds; the founder records, listens, decides. Claude cannot hear, so each milestone ends in files the founder can open, and Claude checks sound by measurement and says so. `core` and the render contract stay frozen until a real voice, lens or app needs a change. Milestones 1 to 4 are "the pipeline": take in, WAV and `.mid` out, Rust only.

**1. Take to loop in Rust.** A Rust lens ports what the Python sketches do to get from a take to a loop: onset events, hit roles (kick by low-band punch, snare by what lands on beats 2 and 4, hat by brightness), tempo and beat, the 16th grid and swing, the pattern and the fill (`render.py`, `loop.py`). Checked against the Python's output on a synthetic take, and on the founder's take locally. Roughly 600 to 800 lines. Risk: every threshold was read off one take; a second take recorded by the founder (`docs/RECORDING-PROTOCOL.md`) is the real test. Match Python's behaviour, not its bits: bit-matching would lock in thresholds tuned on one take.

**2. Hum to bass in Rust.** Hum notes, key fit, snapping, bass plucks on kicks and note changes (`loop.py`). About 200 lines. Checked against the Python's notes on the founder's take. `evidence::decode` already gives f0; the key fit is new.

**3. One command: `takedown render take.wav`.** WAV in, evidence, lens, Formula, WAV out, no Python. The Python export stays only to regenerate the parity fixture. An end-to-end test on a synthetic beatbox WAV (hit count, tempo within tolerance, non-silent output) and a CI smoke step. The parity-only flags (`--cycles`, `--last-cycle`, `--no-dc-block`) leave the user-facing command. About 250 lines with milestone 2's assembly.

**4. MPE `.mid` beside the WAV.** `crates/midi` writes and parses MIDI from the `ControlTrack`: hits on GM drum keys with velocity and CC74 brightness; bass plucks as MPE notes (pitch bend, pressure, timbre). Standard MIDI file writer, parser, and a write-parse-compare property test, as the hard rule requires. About 350 to 450 lines. With this the pipeline is complete. The first listening question it earns: on a second take, is the result usable? (Asked on a slider page over the Formula loop. The answer was no, "slop nothingness": see milestone 5.)

**5. Sound worlds the take plays.** Synthesis models that read the whole take offline (its audio, evidence and onsets) and turn it into many distinct sounds, with no grid, loop or notes unless a world chooses one. This is the founder's direction after the Formula loop lost: "a dimensional increase in the variety of sounds that are being produced from this one sample", synthesis and modelling, compute no object. Four worlds are built as sketches (`research/sketches/world_*.py`): struck objects (banks of hundreds to thousands of modes, which take Prepared's struck strings further), strings (waveguides with sympathetic strings and buzzing obstacles), a feedback web (coupled loops tuned to the hum) and section worlds (a different engine for each section of the take, the mixed piece's idea). A fifth, each hit refitted as a modal object, did not pass review and stays a sketch. On the sound-worlds page strings won (2 of 3 would use), the feedback web and section worlds came close, and struck objects lost (`docs/LISTENING.md`). He then asked to shape sounds himself, so the worlds get their depth through the workbench (`research/sketches/workbench.py`): record or load a take, crop and read it, and move each world's knobs, saving presets and marking renders. His presets and marks steer which world is deepened and ported first, and what new worlds are tried. Then a Rust port as an offline voice that reads the take, which needs CLAUDE.md's `ControlTrack`-only and round-trip rules rewritten for it (the founder's call, `docs/DECISIONS.md`). Prepared's sheen audit and the resonator licence check carry over.

**6. The take as a piece in Rust.** Sections (beat, hum, whistle, noise) and per-section voice routing (the mixed piece won), the breath pad as a span voice, and the contract change batch: one reviewed change with a `RENDER_CONTRACT_VERSION` bump, gated on the written bends of Formula and the next voice (see `docs/design/core-types.md`). Likely content: hits that carry a pitch, a section or energy lane, a tail that survives the 50 ms reset. Open: whether the lens or the evidence owns sections. Passes when the pad and the next voice render with no hand-fitted per-render constants.

**7. The window app.** The workbench's shape in Rust: take, reading, world with its knobs and presets, renders; it reads the same knob specs and presets (`docs/DECISIONS.md`, the workbench). From the old plan's v0.1 app: an eframe window; record from cpal or drop a WAV; waveform with onsets, loudness and f0 overlay and per-segment class colouring; world selector with its starting points and knobs (as the workbench settles them, not the old six sliders); variation dice; A/B; play; export WAV plus MPE to a folder. No text entry beyond preset names and notes. The knobs and the hit event are reshaped by the first Rust voices, not designed ahead of them. Definition of done: record a fill in the app, pick a world, roll the variation and move knobs with a re-render as fast as the workbench's, play it, export WAV and MIDI, drag them into Reaper, and have the MIDI trigger the same hits in a drum rack or Serum. A 10-minute take renders under 600 MB RSS (the 306 MB peak was measured under the old analyser and must be re-measured).

**8. Plugin and live monitor.** nice-plug VST3 + CLAP, pinned; capture via the vocal track's input; the app's panel reused as the editor; a causal monitor (FFT-YIN plus onset, about 20 to 25 ms at fmin 100 Hz; its own path, since the offline analyser looks 40 to 60 ms ahead); the `notes` lens with time-anchored edits, scale lock, quantise strength and swing; a Reaper Lua action returns. The plugin smoke spike comes first and gets its own working stretch with no sound work: a throwaway nice-plug VST3 and CLAP with an empty egui window, 50 open and close cycles in Reaper 7 on both OSes, commit pins recorded in DECISIONS. It has been deferred repeatedly and gates every plugin-shaped UI choice. Threading and failure modes from the architecture review:
- Audio thread: the mic goes to an `rtrb` ring drained to disk; playback reads the published render through `arc_swap`, indexed by host transport position minus the anchor. Retired `Arc`s must be freed off the audio thread.
- One process-wide worker pool shared by every plugin instance, jobs carrying a cancel flag and a generation number.
- Host state is a small JSON under 100 KB; audio is content-addressed on disk.
- Drag-out needs an OS drag source started synchronously from baseview's own mouse handler (about 200 vendored lines); the `drag` crate starts the session on the host's view and will not work inside a plugin as is.
- Input must be armed and monitoring on; I/O latency offsets the anchor. Test by looping a click back and comparing with Reaper's own item (within 1 ms).
- Ableton's handling of aux inputs on VST3 instruments is unverified.

Python sketches are for trying an idea before it is ported. The pipeline exists and is frozen; sound is tried as sound worlds (milestone 5), and milestones 6 to 8 are re-planned around the first world the founder picks. Every listening test states its question (`docs/LISTENING.md`).

## 6. Later

Picks from the feature scope that are not in a milestone:
- A genre-legible kit (tuned 808, hat rolls, claps, tuned to the hummed key), from the founder's "more trap ... more tuning and polish".
- Installed instruments as a world's body: pedalboard loads VST3 and AU instruments offline (his AAS synths render). Raised by the founder and set aside for now.
- Chord import: a single-track `.mid` of one chord per bar sets the key and per-bar root, third and fifth; import only, no piano roll.
- Seams between sections: butt-join, tail crossfade and a take-derived rise, compared by level step and spectral flux, then by ear.
- A crossed section: the hum read as rhythm and the beat as melody, capped and quantised.
- Pulsar voice: a rate envelope inside the voice (check the thud length first), then a span-reading variant.
- Chaos and chirp voices: ported only if a second variant decides them.
- Arrangement dice: a density and scatter guard plus half-time, double-time and ghost-drop transforms.
- Tuning: 12-TET against just intonation around the hum's tonic; the room's 59 Hz tone measured and offered as an MPE bend, never the default.
- Stems per role and per section kind, aligned to the take, plus an optional minimal `.rpp` writer (reopens the dropped Reaper companion; needs a DECISIONS entry).
- `takedown check take.wav`: floor, peak, clip count, whether hits clear the 25 dB margin.
- Segmentation made checkable: a label timeline with per-stretch features and margins, run on a second take.
- Modulation WAVs: loudness and brightness as 0..1 audio files to wire to a filter in Surge or Serum.
- Second thoughts: a quiet voice on the decoder's rejected pitch candidates, only if at least 5 s of runs qualify.
- Pre-swells: a reversed, swept copy of a voice's own hit 120 to 300 ms ahead of chosen hits.
- Gridless texture sections: granular or spectral-freeze textures from the breath, noise and whistle stretches. The noise passage is material, not error.
- A cap on how long one beat runs, at the bar count the founder gives (`docs/LISTENING.md`, open questions).
- Later engine work: Rings, Warps and Clouds-style ports, sound matching, scat articulation, region reroll, AU through clap-wrapper, macOS notarisation, a CC0 community dataset.

## 7. Not doing

- Per-voice mangle framework before two voices duplicate code: each voice owns its chain; extract shared stages afterwards.
- Formant choir: no vowel feature exists in evidence, and a choir risks the "AI-generated" sound the founder named.
- The room as instrument: the 59 Hz source is a guess; kept only as the tuning measurement above.
- A read-only take screen: a picture of thresholds read off one take; the CLI label print does the job.
- Section repair (relabel, split, join): needs a new edit variant in frozen core and nothing shows labels failing on a second take.
- Live input work (running floor, causal onsets) before a monitor exists: nothing audible, likely regresses onset F1.
- Learned timbre-to-parameter mapping: overfits one mouth, mic and room, and rewards fidelity over musicality. Official RAVE models are non-commercial and cannot ship under GPL-3.0; listening reference only, recorded in `LICENSES.md`.
- Two takes in conversation, an answer take: need multi-take projects in core and drift toward layers.
- A tagged CLI release before `takedown render take.wav` exists.
- A room-print impulse response: noisy, and reverb is the DAW's job.
- Taste compass (verdict-steered dice): too few verdicts, and it pulls toward what he already likes.
- Imitate-to-steer: MFCC distance finds close, not musical, renders; duplicates sound matching; a patent on vocal-imitation synth search is unreviewed.
- Partial cuts inside kept items: drag-out before an app exists, free-form hotkey stamps, pad pre-echo, pitch-wobble rhythm triggers, chord progressions in the first hum pad, the fan as a second clock.

Also never: everything in CLAUDE.md's "Do not propose".

## 8. Risks

Open risks, each with its cheapest test.

| Risk | Cheapest test |
|---|---|
| Renders sound like a mouth, not a machine | A Mouth-amount sweep on the first voice that uses the mouth as exciter (Prepared) |
| The performance is not audible: what the hits are barely shows in Formula | Prepared against a shuffled-hit control, blind, with a stated question |
| Hit roles confuse snare and hat (lens: 61% on AVP, 92% kick recall) | Roles on the second take; fallbacks in order: continuous (soft) role mapping with dice, a per-user kNN head, body-by-brightness |
| Thresholds read off one take (sections, onsets, tempo, roles) | A second 5-minute take of mixed mouth sounds, then the pipeline's unattended output on it |
| False onsets in quiet stretches and noise (12 picks under 20 dB above floor; 90 onsets in a 14 s noise passage) | Drop them in the lens; check rise and strength on the second take |
| Voicing flicker, a 59 Hz room tone called voiced, whistle untracked above 1,100 Hz | The eager lens setting plus the floor primitive, then the second take |
| Mic and room dependence of brightness and breathiness | Second take on another mic |
| Capture chain: plosives clip laptop mics and flatten the velocity peak, mic distance moves the low band that finds kicks, headphone click bleed becomes onsets, a stereo file with one live channel loses 6 dB | `takedown check`; peaks below -6 dBFS and room tone first, per `docs/RECORDING-PROTOCOL.md` |
| Hearing the result changes the performance | Record a take while a render plays |
| The founder's ears are the scarce resource and adapt to what they hear | About 6 diverse renders per test, a held-back reference, a control, a saved blind shuffle |
| Dice decouple sound from performance ("random drums on my rhythm") | Roll 20 times, count the usable ones; keep the hits' timing and loudness fixed under a reroll |
| Mangle without the DAW's OTT and limiter sounds thin alone | Judge renders in Reaper with his usual chain |
| Golden audio differs between macOS and Windows | Tolerance-based comparison; render the same interpretation in CI on both |
| The 50 ms silence reset cuts sustaining mangle (feedback, ringing filter) and sounds like an unexplained gate | The pad voice's written bend; the contract batch's tail rule |
| Codec sheen ("low-bitrate") heard in one voice, cause unknown, and it would be ported | Remove one suspect at a time on a copy of the Python voice (int16 versus float32, oversampling, stretch, mode cut, soft clip) and compare blind |
| A Rust port loses what the ear liked or bends the frozen contract | Sample parity where a sketch exists; a written bend list per voice |
| Plugin UI broken in Reaper on one OS | The plugin smoke spike |
| Ecosystem churn in egui, baseview, nice-plug | Commit pins, weekly `cargo update` canary |
| Edits do not survive re-derivation | A one-page edit-semantics spec before `notes` exists |
| Unsigned macOS builds are blocked for others; a bundled app needs a microphone permission string | Notarisation before any binary is shared |
| AI-written code has uncertain copyright in some jurisdictions, which weakens GPL enforcement | The founder's call; record provenance in `LICENSES.md` |
| Peak memory for a 10-minute take was measured under the old analyser | Re-measure with `/usr/bin/time -l` |

Pivots:
- If renders sound like a mouth at every Mouth setting, cut the exciter path and make hits trigger plus parameters.
- If hit roles stay unreliable past what the dice can rescue, give the role head a model, or replace roles with body-by-brightness.

## 9. Lessons

- Plumbing was built before anything made sound: 17,000 of 20,900 Rust lines were types and contract before the first sketch. Sound comes first; a work stretch should end in something the founder can hear.
- A port check was sent as a listening test (the Formula port check). Correctness is settled by measurement and reported. A listening test states its question, what each answer would change, and contains something new.
- One loop wears out. The founder tired of the beat by the eighth render; judge stretches of a piece, and give it abstract sections.
- Similar renders read as one. Six palettes that sounded alike counted as one idea, and dice that moved 0.12 to 0.26 were dead. Measure distance between variants before showing them.
- A page shipped with a broken script, so a listening test was lost. Open every page and check the shuffle is saved before handing it over.
- Analyser numbers were tuned on the data they were scored on (onset F1 on AVP). Treat them as optimistic until a held-out take scores them.
