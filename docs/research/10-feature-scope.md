# Feature scope, 2026-12-12

Scope for what comes after round 3: instruments and mangle, the app, engine capability, workflow, left field. It comes from five scouts (one per lens) and five critics who cut, revised or kept each proposal. A cut proposal is listed under Cut and nowhere else. A revised one uses the critic's pitch. The CLAUDE.md hard rules and "Do not propose" list bind everything here. Where this note disagrees with `docs/MASTER-PLAN.md`, the plan wins until a DECISIONS entry says otherwise.

Every proposal below was reviewed. None is marked unreviewed. Nothing here has been heard: Claude cannot hear, so each "first sketch" ends in a file the founder judges by ear, and each says what Claude measures instead.

## 1. Where we stand

- `docs/STATUS.md` has the numbers. Evidence (analyser v2) is done: pitch, loudness, onsets relative to the take's floor, gain-independent (F1 92.4 at 0 to -30 dB on AVP).
- The Rust engine does not exist yet. `core` and the render contract are frozen and tested (171 test functions; `cargo test --workspace -q` runs 170 and ignores 1 exhaustive test); `drums`, `midi` and `app` are stubs. All sound so far is throwaway Python in `research/sketches/`.
- Round 3 verdicts (2026-12-12): 5 would use (Prepared 2, Formula 1, Formula 2, Breath 1, Pulsar 2), 7 close, 1 no (Chaos 1). Formula 2 and Pulsar 2 carry "couldn't make this another way", as do Chirp 2, Chaos 2 and Breath 2.
- His taste, as read: abstract sections over one repeated loop; pads that read as musical; reinterpreted grooves, not literal ones; not rhythmically scattered; no codec sheen. He tired of the beat by sample H. He wants to be surprised.
- Round 4 (`form.py`, the take as a 41-bar piece, about two thirds abstract) is groundwork only and has not been heard. Another process is writing it now, so nothing here edits `research/sketches/` until it lands.
- He judges stretches of a piece, not whole renders ("C's latter half", "K's latter half"). The listening page worked, but its blind shuffle was not saved, so B and L are still ambiguous.
- Decision this note rests on: the next gains are in the shape of the whole piece (pads, sections, seams), not another palette. Rust ports start with one winner, built against the frozen contract, and record where it bends.

## 2. Top picks

Ranked, sound first. Effort: S under a day, M one to three days, L a week or more. "Frozen change" means `core` or the render contract.

### 1. Hum pad, smallest version (capability, with the pad gap flagged by three critics)

- **Why.** "The background pad in E is great" is his clearest positive. Hums are where the take has pitch, and no round 4 section gives a hum a sustained voice of its own.
- **First sketch.** For each hum or whistle section, take the key from `best_key` and voice a held pad on the section's own notes: root, fifth and one colour tone. Render it as the take's breath through resonators (extend `palettes/breath.py`), with the hum's contour bending or opening it. Offer the second-best key as a reroll. Write the note list as text so he can play it on his piano.
- **Effort.** M.
- **Touches.** `research/sketches/loop.py` (`best_key`, `hum_notes`), `form.py`, `palettes/breath.py`.
- **Frozen change.** None. The contract takes one pitch lane per track, so each chord tone is a derived track made by the lens.
- **Judged by.** Listen to the hum sections as pads. Does the harmony sit with the hum or fight it? Claude measures pad level against the beat sections and pitch agreement with the hum.
- **Not in scope.** Chord progressions, until a static pad is liked.

### 2. Seams between sections (capability)

- **Why.** Round 4 butts sections together with tails up to 4 s and a static gain per section. Seams are the weakest part of the form and the likeliest place for a hard cut to sound like a codec artefact or a DJ drop.
- **First sketch.** In `form.py`, render each boundary with three treatments: the current butt-join, a tail crossfade (outgoing tail ducked under the next first hit), and a take-derived rise or roll into the next section. Export 6 or 7 clips of 4 bars each side. Claude measures level step and spectral flux across each seam.
- **Effort.** M.
- **Touches.** `research/sketches/form.py` `render_piece`, a new `seams.py`, palettes' `render_section` hooks.
- **Frozen change.** None while it is a sketch. If a treatment wins, tail ownership across a boundary collides with the contract's 50 ms silence reset and goes into the contract batch (feature in section 3).
- **Judged by.** Which seams make the next section feel earned, and which sound like a DJ drop. Builds and drops are the trite risk, so the crossfade and a held pitch are the likelier winners.

### 3. One crossed section: the hum as rhythm, the beat as melody (left field)

- **Why.** The most direct answer to "tired of this beat" and "reinterpreted grooves". The same evidence is read in the other domain. Formula 2, Pulsar 2 and Chirp 2 won as "couldn't make this another way" because they reinterpret.
- **First sketch.** One `crossed` section type in `form.py` for the round 4 take. Drum onsets come from loudness-swell peaks in the hum stretches only (pitch-wobble peaks are out as too scattered), quantised to an 8th grid at the performed tempo, at most 6 hits a bar, accent from swell height. The bass takes pitches from the beat's centroid ranking, mapped to 5 scale degrees in one octave, one note per half bar. Render 4 bars between two normal sections through `formula:2` and `pulsar:2`, plus the mouth reference.
- **Effort.** S to M.
- **Touches.** `research/sketches/form.py`, no palette edits.
- **Frozen change.** None.
- **Judged by.** Steady enough to nod to? Does it read as a different groove? The "couldn't make this another way" flag.

### 4. Sheen audit for D (instruments)

- **Why.** He heard D as "weirdly AI-generated, low-bitrate" and still likes its chimes. The listening WAVs are plain int16 with no codec, so the cause is in the synthesis or the write path. Whatever it is will be ported unless it is found first, and it gates the modal voice.
- **First sketch.** On a copy of `prepared.py` outside `research/sketches/`, remove one suspect at a time: int16 versus float32 with dither, 2x versus 4x oversampling (one suspect, not a conclusion), Rubber Band stretch versus none, the 0.46 fs mode cut, the 0.7 soft clip. Measure spectral holes above 16 kHz, band-limited bursts, pre-echo at transients and tail noise floor. Output a table and one A/B pair to `research/out/`.
- **Effort.** S.
- **Touches.** A new script under `research/`, writing to `research/out/`.
- **Frozen change.** None.
- **Judged by.** Blind A/B of two renders, with and without the leading suspect. Claude only finds candidates; the ear confirms. A kept measure (HF holes, flicker) goes into `measure.py` as a standing sheen check.

### 5. Formula voice in Rust, bit-checked against Python (instruments and workflow, merged)

- **Why.** Formula 1 and 2 are both would-use, Formula 2 is "couldn't make this another way", and integer maths on a counter is the cheapest voice to port: no resonators, no state beyond the counter, block-size invariance by construction. It is also the first honest test of the frozen contract.
- **First sketch.** `takedown render IN.wav --voice formula` writes a WAV. Port Formula 2 first, then roll 1. The counter is a pure function of absolute sample index, clocked from tempo and swing passed as static voice params (a DECISIONS entry). Integer formulas per role, a 12 Hz DC blocker, 8-bit hold and bit depth as the grit. Decide how a hit maps to MPE notes so audio and `.mid` round-trip. Acceptance: bit-exact or near-exact samples against the Python render for the same hit list, a block-size-invariance test, then one blind A/B.
- **Effort.** M.
- **Touches.** `crates/drums` (no new crate; CLAUDE.md's v0.1 list stands), `crates/render` contract (use only), `crates/cli`.
- **Frozen change.** None unless the port proves one; log it in DECISIONS if so.
- **Judged by.** One blind A/B of the Rust and Python renders: can he tell them apart? Spectrogram parity is the guard. Taste favours musicality over fidelity, so the A/B decides.

### 6. Piano chords in (left field)

- **Why.** He plays piano. The hum's key is a guess from a Krumhansl fit; his hands are the least-guessing source of harmony. Tonal input as expression is already in the plan, and the chord-tuned breath bed was his favourite part.
- **First sketch.** `--chords chords.mid` for `loop.py` and `form.py`: read one chord per bar from a single-track SMF (about 80 lines), override the key and per-bar root, third and fifth. Render `breath:1` and `prepared:2` over a 4-bar loop. Use an I-vi-IV-V stand-in in A minor until he records the real file in Reaper.
- **Effort.** M.
- **Touches.** `research/sketches/loop.py`, `form.py`, palettes' chord tables; later `crates/midi` parser.
- **Frozen change.** None.
- **Judged by.** The same palette with the hum-derived key and with his chords. He plays the progression first, then listens.
- **Condition.** Import only. No piano roll in the app.

### 7. Verdict record, section chips and marks (workflow and UI, merged)

- **Why.** The round 3 shuffle was lost and he judges stretches. One schema fixes both and seeds a ledger.
- **First sketch.** Every listening page writes `manifest.json` (letter, palette, roll, seed, source hash, commit). Copy verdict emits JSON as well as the current text. The round 4 page gets jump chips per section from `form.json` and a keep/drop mark per section. One verdict JSON per round under `docs/verdicts/`: render, letter map (recorded or inferred), palette, roll, verdict, unique flag, marks, note. Seed round 3 from his notes, with B and L marked inferred. A small `taste.py` only prints the joined table (verdict against existing `measure.py` and `diversity.py` columns) to `research/out/`.
- **Effort.** S.
- **Touches.** `research/sketches/render.py` and `page.html` (after round 4 lands), `research/README.md`, `docs/verdicts/`.
- **Frozen change.** None.
- **Judged by.** He clicks Copy verdict after round 4 and Claude decodes every letter with no inference. Free-form hotkey stamps are out unless he asks.

Next after these: second take and `takedown check` (section 3, workflow), then Pulsar stage 1 and the texture bed.

## 3. By lens

### Instruments and mangle

**Pulsar voice, in two stages (revised).** Pulsar 2 is would-use and not makeable another way. Stage 1: a hit voice with the rate envelope inside the voice (start rate, drop to a static bass pitch given as a voice param, lift back), pulsaret width from brightness at the hit, and a mask. No contract change. Check the thud length first; the sketch's kick began as a half-second siren. Stage 2, only if stage 1 is liked: a span-reading variant takes `pitch_st` from the curve (range -64 to 192) so a roll fuses into a tone across a gate span. Keep aliasing as part of the sound. Effort M. Judge roll 2 in Rust against the Python render, then one roll that crosses into pitch.

**Texture bed: breath and noise (revised).** Strongest payoff after the pad, and the noise passage is material, not error (STATUS item 3). Build it as a span voice after Formula and Pulsar. Version 1: a long Legato span from the lens over breath and noise sections, a noise bed with resonators tuned to a static chord param (the noise has no pitch, so tuning comes from the hum or chord), brightness following the bright and breath curves, and the kick hits carving it inside the voice. Defer the take-slice magnitude and phase scheme until the round 4 Python version is heard. Record exactly how the 50 ms silence reset and the tail rule bend. First sketch: the 14 s noise passage as an A minor bed under the loop. Effort M. Frozen change: render contract, at the point it hits the reset.

**Modal voice (revised, last of the four ports).** Prepared 2 is would-use and the chimes are what he likes. Gated on the sheen audit and the contract batch. Step 1: render prepared 2's struck string through the Plaits modal and string engines and a first Rust stiff-string core, blind against the Python render; he picks. Step 2: one preset only, a struck prepared string with rubber, bolt and coin variants, tuned to the current bass note. Step 3: the chord halo as a span voice for bars 5 to 8. Chimes and hand percussion only if step 1's preset is chosen. Write the resonator from the maths; check any Mutable Instruments licence before reading their code. Effort L. Frozen change: both (per-hit pitch and a chord).

**Contract batch (revised, not scheduled by date).** Needs are seen in the sketches: hits that carry pitch, a section or energy lane, a time-varying param, and a tail that survives the silence reset. It starts only when Formula and Pulsar each have a written list of contract bends, plus the texture bed's note on the 50 ms reset. Then one reviewed change: `RENDER_CONTRACT_VERSION` bump, a DECISIONS entry, an update to `docs/design/core-types.md`, MIDI projection, migration and render-key tests rerun. In order: hits that carry a pitch (or opt into reading the curve at trigger), a section or energy lane, a tail rule. A time-varying chord param only if the modal voice cannot live with static ones. Per-bar chirp gain stays a lens-authored value. Open call: whether the lens or the evidence owns sections. Pass: the bed and the modal voice render with no hand-fitted per-render constants. The founder never hears it.

**Held back from the Instruments scout:** Chaos and Chirp (close, and Chaos 1 was the only no). Not ported until a second roll decides them.

### The app and its UI

**Piece picker (revised, after round 4 is heard).** Extend the listening page with a per-section row: for each section of the mixed piece, 2 or 3 alternative palettes (only would-use or close), each with 1 s of lead-in. He picks one per section and copies the recipe string for `form.py --piece`. Cap at about 12 files; he wants fewer, more diverse samples, not a bank. Effort M. Judged: is the picked piece better than the best single-palette piece?

**Plugin smoke spike (revised, drag-out dropped).** The spike has been promised four times and gates every plugin-shaped UI choice. A throwaway `spikes/plugin-smoke` crate: a nice-plug VST3 and CLAP with an empty egui window, opened and closed 50 times in Reaper 7 on macOS and Windows. Record the canonical nice-plug and egui-baseview repositories and commit pins in DECISIONS (egui-baseview moved in June 2026; nice-plug has limited macOS testing). Check `cargo search eframe` before pinning, since MASTER-PLAN says 0.37 and mirrors show 0.36. Run it in a session with no sound work competing. Effort M. Ends in no sound; it ranks below the picks and is scheduled, not ranked. Drag-out waits for an app.

**Roll by mouth (revised).** Left field, kept as a research script. A Python script maps a 1 s mouth gesture to a few coarse parameters of one palette on one section (density from onset count, brightness from centroid), with a hash only for the remainder of the roll. Render three gestures and one repeat. A hash alone gives no sibling relation, so the mapping carries the audible link. He judges whether the three renders read as related to what he did and whether the same gesture twice gives the same render. Effort S. Dice do not exist as an app feature yet.

**Capture check, offline (revised).** `takedown check <wav>`: reads an existing take and prints the floor in dB, peak, clip count, and whether the take's hits clear the 25 dB margin the onset picker needs. No cpal, no UI. Live capture waits for an app or plugin. He records the golden-set items in Reaper (three input levels, a throat-bass item, two seconds of room tone first) and runs the check. Effort S. Touches `crates/cli`, `crates/evidence` floor.

### Engine capability

**Better segmentation, made checkable (revised).** Section labels use thresholds read off one take, and the 2026-12-12 DECISIONS entry says a pulse-regularity test did not separate beatboxing from noise. Make segmentation checkable, not smarter: a `sections.py` mode prints the label timeline with per-stretch features (pitched fraction, hits per second, flatness, level above floor) and a margin per label so near-threshold stretches are flagged. Run it on the founder's take (labels should match `form.py`) and on one new 90 s take of mixed mouth sounds. He reads the timeline against the take and marks wrong stretches. New section types (vowel, trill, lip roll) only if the second take forces a stretch into the wrong label. AVP is not a fair test, since it has no sections. Effort M.

**Arrangement dice: scatter guard and three transforms (revised).** Answers "reinterpreted over literal" and "not scattered" (M). Add a density measure per pattern (hits per bar, syncopation, entropy of the 16th grid) and calibrate it on his verdicts: M against L and J. Add half-time, double-time and ghost-drop transforms to `loop.py` as options on the existing sibling rolls, with the guard as a soft penalty on selection, never a clamp. Render two rolls of one palette that differ only in transform and compare with `diversity.py` motion distance. He judges whether they feel like two arrangements of one idea. Section locking waits for the app. Effort M.

**Stems, MIDI and markers for a whole piece (revised, merged from four proposals).** One export step, sketch-side only, no Rust. Per-role and per-section-kind dry stems, sample-aligned to the take's t=0, plus an MPE `.mid` written from each palette's final emitted events (not the take's onsets, since rolls retime hits), verified with `mido` within one control frame at 200 Hz. A plain tempo and section marker list (109 BPM for this take). If a palette cannot expose its events, say so in STATUS and skip it. Step 2 only if alignment holds and he wants it: a minimal `.rpp` writer (tracks, items, tempo), tested in Reaper 7 on both OSes, with a DECISIONS entry noting this reopens the dropped Reaper companion. Check that `form.py` can render per-role stems before promising them. Effort M. Judged: he drags the files into Reaper against the dry take and plays the `.mid` through Serum. One caveat for the Rust midi crate later: round trip needs a piece-level time map, and `Interpretation` holds one take.

**Tuning and room tone (revised, merged).** Two parts, both options. (a) A tuning switch on the research palettes: 12-TET against 5-limit just intonation around the hum's tonic, as one A/B on `breath:1` and `prepared:2` over one section. (b) One deliberate stunt render: measure the fan tone's frequency and harmonics from the quietest 7 s (STATUS says only "most likely the ceiling fan", near 59 Hz; it could be mains hum), print nearest note and cents offset, render one drone from the take's room tone and one pad tuned to it against A minor. Export the offset as an MPE bend value so the DAW can follow or ignore it. Do not make it the default: a 59 Hz tonic sits between Bb1 and B1 and will clash with his piano. Drop the "fan as second clock" idea unless the measurement shows a stable pulse. Effort S. Judged: does the room make the section sound like a place?

### Workflow

**Second take and a short recording card (kept).** All section labels came from one take. Trim `docs/RECORDING-PROTOCOL.md` into a 10-line performer card (mic distance, plosive angle, peaks below -6 dBFS, no click bleed, two seconds of room tone first, long abstract passages included). He records 5 minutes, not 20. `form.py` runs on it unchanged and the thresholds are checked. Optional variant: one take recorded while a round 4 piece plays in closed-back headphones; test bleed first. No two-take mode in the code. Effort S.

**Taste table (revised, folded into the verdict record).** See pick 7. Add at most one codec-sheen column (HF energy gaps, since D was called low-bitrate) and one onset-irregularity column (since M was called scattered). Delete either if it does not separate those two renders. With 13 verdicts nothing can be validated, so the output is labelled hints and is never a gate.

### Left field

**Second thoughts: the decoder's rejected pitches (revised, measure first).** The evidence stores the top three f0 candidates per frame (`N_CANDIDATES` 3, `cand_hz`, `cand_p`), so the premise holds; but they are raw per-frame candidates, not a Viterbi runner-up path, and most will be octaves or subharmonics. Step 1: a read-only dump from `takedown analyze`, then count runs of at least 80 ms where candidate 2 or 3 is stable, voiced above a probability floor, and not within 50 cents of an octave, a 3:2 or a 2:3 of candidate 1. Step 2 only if at least 5 s qualify: a quiet second resonator voice in breath's bank at those runs; three WAVs (path 1, ghost only, both). Under 5 s, cut and record the count in STATUS. A second pitch track in `ControlTrack` would touch the frozen core; the sketch is lens-side. Effort M. Judged: harmony, or an octave pedal?

**Foreknowledge: pre-swells (revised, research-only).** The offline whole-take analysis knows every hit before it plays. Hits only, no pad pre-echo (reverb and delay are the DAW's). In the existing palettes, add an optional "pre" event 120 to 300 ms before chosen hits, synthesised per voice (a reversed, low-pass-swept version of the voice's own hit, not applied to a summed signal). Apply to 0, 25 and 50 percent of hits, chosen at section boundaries and the last hit of a bar. Note in DECISIONS whether the Rust version fits as an earlier `at` on a new hit kind or needs a core change. Effort S. Judged: anticipation, or reverb in reverse? Chirp 2's "rewind" got close.

**Modulation WAVs (revised, one script).** A 30-line `curves_wav.py` outside `research/sketches/`, writing two unipolar 48 kHz WAVs from the take's evidence: loudness above floor and brightness, each rescaled to the 5th to 95th percentile into 0..1 and smoothed 20 ms, plus a 5-line Reaper wiring note (Param modulation, Audio control signal). He wires `brightness.wav` to one Surge or Serum filter cutoff and says whether it feels like his mouth. No cli export until he says he used it. Effort S.

### Gaps the critics named (not proposals yet)

These came from the critics, not the scouts. Each is small and several belong in a session below.

- **A longest-run cap in `form.py`:** no beat world runs more than N bars, and a beatless pad-led section follows. Measured as longest run of the same world. Directly serves "tired of this beat" at H.
- **Abstract sections with no grid:** granular or spectral-freeze textures from the breath, noise and whistle sections. J and L are what he liked.
- **Time-stretch of the take's evidence:** play the curves (not the audio) at half speed, double or reversed to drive a slow section.
- **Rhythm from breath:** exhale length as accents, for a rhythmic spine from a gesture he does not think of as rhythm.
- **A "surprise" slot per round:** one render from a deliberately unrequested idea, labelled only after he listens, so the ledger records how often left field lands.
- **Fewer, more diverse renders per round:** a pool of about 6 chosen with `diversity.py`, plus a held-back reference and the control row.
- **Listening page:** loop a section, A/B two letters at the same time position, keep playback position when switching.

## 4. Cut

- **Per-voice mangle chain:** a seven-stage framework before any Rust voice exists is infrastructure ahead of sound; mouth-driven depth is a lens mapping inside each voice. Extract shared stages when two shipped voices duplicate code.
- **Formant choir:** `vowel_x` and `vowel_y` exist in `ControlTrack` but no code in `crates/evidence` computes them, and a choir is close to the "AI-generated" failure he named at D. Revisit when a vowel feature earns its place by measurement.
- **Room voice (the room as instrument):** the 59 Hz "fan" is a guess, the floor primitive is a level measure not a spectral one, and it depends on the last-in-line modal core. Kept only as the measurement in the tuning item above.
- **Take screen (egui, read-only):** L effort that ends in a picture; ports thresholds read off one take, doubling maintenance. A CLI sections print does the job.
- **Section repair (relabel, split, join):** needs a new `Edit` variant while core is frozen; no evidence yet that labels fail on a second take.
- **Live input (minimum statistics floor, causal onsets):** nothing audible, no monitor to serve until v0.2, and a likely regression to 80 to 85 F. The need stays recorded in STATUS and DECISIONS.
- **Learned timbre-to-parameter mapping:** L effort, changes `HitEvent`, overfits one mouth, one mic, one room, and rewards fidelity over musicality. The licence note stands: official RAVE models are CC non-commercial and cannot ship under GPL-3.0; record that in `LICENSES.md` as a listening reference only.
- **Two takes in conversation:** needs a project type over several takes in frozen core, and one take has not yet made a piece he likes in full.
- **Answer take:** duplicates the second take, adds a two-take mode and a bleed problem, and drifts toward layers.
- **Tagged CLI release:** nothing to ship until `cli render` exists. Revisit after pick 5.
- **Room-print impulse response:** blind T60 from mouth hits and a fan is noisy; the result is a generic IR ReaVerb already does better, and reverb is the DAW's job.
- **Taste compass (verdict-steered dice):** 13 labels, a partly unmapped letter set, and it pulls toward what he already likes, against "left field".
- **Imitate-to-steer:** L effort, MFCC distance finds numerically close, not musical, renders; duplicates the plan's CMA-ES sound matching; a US patent (9390695) on searching synthesizers by vocal imitation is unreviewed.
- **Partial cuts inside kept items:** drag-out (waits for an app), free-form hotkey stamps, pad pre-echo, pitch-wobble rhythm triggers, chord progressions in the first hum pad, the fan as a second clock.

## 5. Sequencing

Round 4 has not been heard. Session 1 assumes it has landed and is still in `research/out/`; if it changes the picture, the session changes with it. Each session ends in files he can open.

**Session 1: pads and the crossed section (round 5 sketch).**
- Hum pad (pick 1) and the crossed section (pick 3) inside `form.py`, plus the longest-run cap from the gaps list.
- Sheen audit (pick 4) in parallel, run on a copy; its table and one A/B pair join the round.
- Ends in: round 5 page with a pad render, a crossed-section render, the A/B pair and a held-back round 4 reference. A blind pool of about 6.
- Claude measures: pad level and pitch agreement, hit cap and steadiness of the crossed section, the sheen table. The ear judges musicality.
- DECISIONS entries: the longest-run cap value, the crossed section's grid and cap.

**Session 2: seams, the verdict record, a second take.**
- Seams (pick 2) as 6 or 7 clips.
- Verdict manifest, section chips and marks (pick 7), edited after the round 4 page is stable. Seed `docs/verdicts/` from round 3.
- The recording card, so a second take can be recorded before session 3. Offline `takedown check` as a small Rust step.
- Ends in: the seam clip page with the manifest, so the shuffle is saved this time, and the card for him to try.
- Claude measures: level step and spectral flux at each seam; a decode check of every letter.

**Session 3: the first Rust voice.**
- Formula 2 in `crates/drums` behind the contract, `takedown render`, a block-size-invariance test, bit-parity against the Python render (pick 5). Write the list of every place the contract bent.
- DECISIONS: tempo and swing as static voice params, and how a hit maps to MPE.
- Ends in: a WAV from `takedown render` of his take, next to the Python render, for one blind A/B.
- Claude measures: sample parity, block-size invariance, spectrograms. The ear decides whether it is the same instrument.

After session 3, in order: Pulsar stage 1, then piano chords (pick 6) once he has recorded a `.mid`, then the texture bed, then the contract batch from the written bend lists, then the modal voice (blind against Plaits). The plugin smoke spike gets its own session with no sound work. Segmentation checks and the second take's timeline run whenever that take exists.

## 6. Calls for the founder's ear

Only he can make these. Phrased as listening questions.

1. In the pad render, does the pad sit with your hum, or does it fight it? If it fights, is the key wrong or the voicing?
2. In the crossed section, can you nod to it? Does it feel like a different groove from the beat, or like the same beat scrambled?
3. In the seam clips, which treatment makes the next section feel earned, and which sounds like a DJ drop? Is a dropped-in rise ever welcome, or never?
4. In the D A/B, which version is closer to what you liked in D (the chimes) without the sheen? If neither, say where the sheen sits: attack, tail or top end.
5. After the Rust Formula 2: can you tell it from the Python one? If you can, is the Rust one better or worse?
6. When you hear the room-tuned pad against the A minor pad: does the room make it sound like a place, or just out of tune against your piano?
7. Would you play a short progression on your piano for the engine to follow, or does that feel like it breaks the idea that the mouth is the instrument?
8. How long can one beat run before it bores you? Your "H" was about 8 renders deep, not a number of bars. Give a bar count, and the cap goes in `form.py`.
9. Will you record a second take of 5 minutes of deliberately mixed mouth sounds, with two seconds of room tone first? It tests everything the thresholds assume.
10. Left field: did anything in the crossed section, the second-thought voice or the pre-swells surprise you, in either direction? That tells Claude where to go further.
