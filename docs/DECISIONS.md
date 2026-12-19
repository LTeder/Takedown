# Decisions

This file holds the decisions in force that the code alone does not explain, grouped by topic. Each entry is dated when it was made or last revised. When a decision changes, edit or delete its entry; do not append a contradicting one. Git keeps the history. An entry dated after `docs/PLAN.md` wins over the plan until the plan is revised to match.

## Product and scope

### An outside review set the direction (2026-12-19)
The founder asked the thread the project was planned in to evaluate it from outside, and pasted its review back as direction. Its calls, each now in the plan or an entry below: the sound direction is right, so stop building product; the take is a seed and a conductor, not a score; the workbench is the product for now and the Rust pipeline a frozen library; pause all Rust (ports, the app, the plugin, the take as a piece); drop struck objects; no new knobs; a world reads the immutable take and is reproducible, and its MIDI is an export of the reading with no round-trip promise; sketches are verified to "not broken, audibly different"; never model taste; back up the takes and record five short takes on a second mic before tuning a threshold again; the licence and block-size rules bind shipped code, not sketch tools. Its next steps, in order, are section 5 of `docs/PLAN.md`.

Claude's refinements, where the review's sentence was short of what the work needs:
- Reproducible from the take's hash, settings and seed, and the code that made the render: the sketches change, and the workbench's cache already keys on the code.
- A knob is removed only when it is flat at his keeper and at every starting point of its world: a knob flat around one sound can carry another.
- The blind sheet's random half is drawn from the same filtered pool as its spread half, so the sheet asks one question (does picking for spread help?), not two.
- Everything committed stays GPL-3.0-or-later compatible, and nothing is copied from Surge XT: a sketch tool may run a program or weights that could not ship, but none of their code enters the repo.

### The take is a seed and a conductor, not a score (2026-12-19)
Voice-to-clean-notes is not a goal; the founder plays piano. A world plays the take: its hits, loudness, brightness and pitch conduct it, and nothing tries to reproduce or transcribe it. Percussive and noisy sounds were the first brief; the worlds read hum-led material best, and novelty beat drum-kit fit. The target palette is SOPHIE, Death Grips, JPEGMAFIA and Aphex Twin.

### The workbench is the product for now; Rust is paused (2026-12-19)
The workbench (`research/sketches/workbench.py`) is what the founder uses: take, reading, world, search, keep, export to Reaper. Ports of worlds, the take as a piece in Rust, the window app and the plugin wait until he keeps sounds he uses in tracks, from worlds that have stopped changing; the first port is then of the world he keeps most (`docs/PLAN.md`, section 5). When Rust resumes, the standalone comes before the plugin, as first planned. No looper, layers or piano roll. No Reaper companion before the plugin (a Lua action that returns renders comes with it; an `.rpp` writer would need its own entry); exporting renders to a folder Reaper's Media Explorer shows is not a companion. Reaper is the only test host.

### The pipeline is a frozen library (2026-12-19)
The Rust path from a take to WAV and `.mid` (milestones 1 to 4 in `docs/PLAN.md`) exists and is tested: evidence, lens, Formula, MIDI and `takedown render`. It is kept as it is and not extended. Evidence and `takedown analyze` stay in use: they are the control source the sound worlds read.

### Struck objects are dropped (2026-12-19)
Struck objects (`world_plate.py`) lost on the blind page (0 of 8 would use, 4 no) and drew 8 of his 99 workbench renders. The review dropped it, and fewer worlds is a smaller space to search. It leaves the workbench and the repository; git has it. Section worlds keep their own modal engine for plates and bars.

### Sound comes from synthesis models the take plays, offline (2026-12-13)
The founder heard the slider page (the Formula loop in three grooves, with swing, decay, grit and crush) and called it "slop nothingness": half-time and double-time "don't seem to reflect those terms", the sliders "do less than they would suggest", and none of it is musical, "utilitarian kind of basic effects". He asked to step back to the original plan, synthesis and modelling rather than loops, quantisation and note detection: an experimental tool that may spend a lot of compute for high fidelity, with "a dimensional increase in the variety of sounds that are being produced from this one sample". Hosting installed synths was raised (pedalboard loads his AAS instruments offline) and set aside by him for now. So:
- Sound is made by sound worlds: synthesis models (resonator banks of hundreds to thousands of modes, waveguide strings, feedback networks, section-by-section routing) that read the whole take (its audio, evidence and onsets) offline, as slowly as they need, with no grid, loop or notes unless a world chooses one. Each is a sketch, `research/sketches/world_*.py`; all render the same four stretches of the takes (`worlds_material.py`), so one page can compare them.
- A world may read the take's audio: the take is the user's own performance, not a sample library. Before a render goes on a page, it is checked not to be the take with an effect on it (mean magnitude-squared coherence with the take's stretch over 100 Hz to 4 kHz under about 0.1).
- A world reads the take's audio, so CLAUDE.md's "backends take a `ControlTrack` only" and "one object, two outputs" now bind the pipeline only; a world follows "A world reads the immutable take" (Architecture), decided with the outside review.
- The earlier call that after the pipeline the gains are in the shape of the piece is withdrawn: his verdict puts the gain in the sound itself. Section routing survives as one world.

### The founder shapes sounds in a workbench (2026-12-13)
After the sound-worlds page he asked to make presets himself rather than grade Claude's: "I could probably make some ones of my own that would be more useful to you than binary datapoints." The workbench (`research/sketches/workbench.py` serving `workbench.html` on 127.0.0.1) picks, records or loads a take, crops it, reads it (speed, transpose, and quantise with a strength, a swing and a found or tapped tempo: `take_prep.py`), and renders it through a world with that world's knobs and starting points (`world_api.py`). He keeps renders (copied to `out/workbench/kept/` under names that say what they are) and saves presets; `session.jsonl` logs every render, keep, preset and note, and is how his choices reach Claude.
- It is Python because the worlds are, and they are still changing: porting them now would freeze them. What carries over to the Rust app and the plugin is plain data and shape: each world's knob spec (`WorldSpec.to_json()`), the preset format (`takedown-preset`, version 1: world, knobs, variation seed, take, how it was read) and the page's order (take, reading, world, renders). A plugin can keep the same offline model: capture a take, render it, play the result.
- Quantising belongs to reading the take, is off by default, and moves the take's own audio slice by slice: cut 5 ms before each onset, moved toward its nearest grid line by the strength. A hit whose nearest line is the one before it (a flam) rides in that slice rather than being cut away; joins fade only where a slice moved, so strength 0 is the take untouched; swing delays the off-beats, found from the beat, so it does not flip with the crop; a gap a slice leaves is filled with the take's own quietest stretch, because the analyser reads digital silence as frames with no brightness and a world can fall silent on them. One tempo over a long free take cannot fit it, and the page says so when hits move more than a quarter of a step. The worlds stay gridless.
- Each world has four to six starting points, one per instrument it can be (its `base` choice knob, which the page sets only through "Start from"), and eight continuous knobs. Every knob is measured to change the sound across its range before it ships (the slider page's lesson), and a starting point renders exactly what the world's own command line renders for that setting.
- Keeping replaced the would-use, close and no marks: in his first session he marked nothing, saved one preset in 99 renders and asked for a quick way to keep the few worth keeping. A keep is a verdict that costs one key.
- Good sounds sit in narrow bands (his words), so the page is built for searching: Surprise me (a random starting point, variation and every knob), Nearby (every knob moved a little from where it is), Previous to go back, `,` and `.` to step through renders. Knobs travel on tapers set in each world's spec: log for multipliers with a wide ratio, so 1.0 sits near the middle; cube where the useful values are small (his keeper has both feedback-web pitch knobs under 1 semitone of 24).
- Playback runs on one clock, seconds into the take: each source carries its own speed and crop start, so switching between the raw stretch, the take as read, the render and the one before keeps the moment across a speed or crop change. Every source plays at the current render's loudness (a render held back from clipping would otherwise sound like a different sound), through a safety limiter. A change to how the take is read prepares it at once, so the view and the take as read update before the render does. Under the take as read and the render the page can play a click on each hit and a sine on the pitch the world hears, and it draws them with the grid and where quantise moved each hit: the reading is checked by ear and eye, as `eval/listen.py` checks a take.
- Record again (2026-12-19) answers the risk that hearing the result changes the performance: four count-in clicks half a second apart, 5 s recorded from the click's grid (the recorder keeps samples by the audio clock, not by when messages arrive), saved as a take, read and rendered with the settings on screen, played once, then round again until he stops it. The microphone stays open between rounds so nothing is asked twice. Each round is a take of its own, so a good one can be kept and read again.
- The overnight batch (2026-12-19, `batch.py`) draws the reading as well as the world: a 6 to 15 s stretch as read, speed log-uniform from 0.5 to 2× (the slider's 0.25 and 4× ends are rarely musical), a transposition of up to an octave either way on 60% of draws, quantise on 60% (1/8, 1/16 or their triplets, strength 50 to 100%, swing up to 30% on half the straight grids), and every knob uniform on its slider's travel. Its sheet's random half comes from the same filtered pool as its spread half, so the sheet asks only whether picking for spread helps. The pool keeps settings and features, not audio: thousands of WAVs would bury the workbench's caches, and every render can be made again from its settings.
- Distances are on a fixed scale (`audition.py`): 1.0 is the median pair of his first 110 workbench renders, so a number means the same in every batch, scan and sheet (`diversity.py` rescales to each pool). A near-duplicate is under 0.06, closer than 93% of the single-knob moves he made by hand (their median is 0.16).
- Punch and MIDI (2026-12-19). The kick layer and the `.mid` come from the sketches' lens (`render.py`, `loop.py`), which the Rust lens matches on every discrete decision, run on the take as read: kick by low-band punch, snare and hat by brightness. The layer is a click and a sine sub falling 19 semitones onto the key's root between 40 and 80 Hz: the project's key when one is set, else the reading's hummed key, else E. It is a stem of its own, written beside a kept render and mixed in the DAW, never baked into the world's render. The `.mid` holds the hits on General MIDI drum keys (36, 38, 42) on channel 10 and the hummed notes over the whole stretch on channel 1, at the reading's tempo when quantised, else 120 BPM.
- Tracks (2026-12-19). A track's tempo is part of the reading (`fit_bpm`): the take is played at the speed that brings its tempo to the track's, counting it in half or double time when that needs less change, because a found tempo is often an octave off and a beatbox groove reads either way. Whole bars (`bars`: 1, 2, 4, 8 or 16) start on the beat nearest the crop's start, found the way quantise phases its grid, and quantise then uses that beat, so a bar starts on a grid line. Two seconds of the take's room tone follow the last bar so a world rings out over near-silence rather than being cut, the first second left to ring and the second faded; a kept render of bars also gets the bars as a loop with the tail folded onto the start. The key is the kick layer's root and Fit to key's target; Fit to key moves the transposition by the smallest step that puts the hummed key on the track's key, or on its relative when the modes differ. Exports keep one folder (`--export`, default `out/workbench/kept/`), named with tempo, key and bars, since Media Explorer lists a folder's files and shows their names.
- Renders have their DC taken out before levelling (2026-12-19). The feedback web's renders sat 0.02 to 0.03 below zero throughout, his keeper included (-0.028): headroom lost and clicks at edits in a DAW. A failure filter would have thrown out his favourite world, so the DC goes instead. A 5 Hz one-pole high-pass leaves his keeper's band levels within 0.14 dB; it is not sample for sample any more.
- Renders run one at a time and are cached by take, settings and the code that made them (hashed when the server imports it); the page asks for the next render only when the last is back, so moving a knob never queues stale work. A render is levelled to -16 LUFS like the worlds page, except that the gain is held back so its peak goes at most 3 dB into the soft clip: a mostly sub-bass render would otherwise be driven hard into it.

## Licence and data

### Rust, GPL-3.0-or-later (2026-10-20)
Chosen over JUCE/C++ and over permissive licensing. Surge XT is a reference oracle only, because it is GPL-3.0-only and would pin the project; no code is copied from it.

### Licence and block-size rules bind what ships (2026-12-19)
Block-size invariance binds the render contract and shipped voices; a sketch renders offline in one pass. The licence rules bind what ships and everything committed: a sketch tool may run a program or weights that could not ship (a GPL-3.0-only server, non-commercial weights for comparison, installed instruments through pedalboard), recorded in `LICENSES.md`, as long as none of their code is copied into the repo.

### Training-data policy is pragmatic (2026-10-20)
Prefer clean, redistributable sets and record provenance; pretrained checkpoints are allowed when the founder judges them fine. `LICENSES.md` holds the register, including the research Python dependencies (research-only, never linked).

### Dataset fetch pins the upstream checksum plus our own (2026-10-20)
`research/fetch_data.py` is standard-library only. It verifies size, the MD5 Zenodo publishes and a SHA-256 recorded on first fetch, so a changed upstream file fails loudly instead of changing evaluation numbers. Archives stay under `research/data/archives/` so re-extraction needs no network. Both datasets are 44.1 kHz, which exercises the non-integer 220.5 samples per control frame from the start.

## Architecture

### In the pipeline, the renderer never sees notes (2026-10-20)
Backends take a `ControlTrack` only. MIDI is a serialisation of the same object and must round-trip: audio and `.mid` describe one performance. This binds the Rust pipeline and any backend behind the render contract, not a sound world.

### A world reads the immutable take; its MIDI is an export of the reading (2026-12-19)
A sound world reads the take as read (the immutable take cut, sped, transposed and quantised by the reading settings) as audio and evidence, as slowly as it needs. A render is reproducible from the take's content hash, the reading and world settings, the seed and the code that made it; the workbench keys its cache on exactly these. MIDI is an export of the reading, the hits and pitch the world was conducted by, written beside an exported render. There is no round-trip promise: a world hears more than MIDI carries, and the `.mid` does not re-render the world.

### Mangle is synthesis; polish is the DAW's (2026-10-20)
Per-voice drive, fold, crush, filter scream, pitch envelope, transient shaping and ring-mod live in the engine. Reverb, delay, compression, OTT and EQ stay in the DAW. No global effects bus; no limiting on a summed mix.

### Backends are hooks the driver calls; the gate is spans (2026-11-09)
The founder approved three departures from the first plan. (1) Backends implement `prepare`, `reset`, `cell`, `trigger` and `run`, and only the `render::contract` driver calls them, so block-size invariance and latency are guaranteed once. (2) The `ControlTrack` gate is a monophonic list of spans linked Detached, Retrigger or Legato, not a 200 Hz curve, and hits carry an `anchor` (identity) separate from `at` (firing time). (3) f0 runs at capture rate; resampling to 16 kHz is a speed optimisation to take only if analysis time matters (a 10-minute 48 kHz take analyses in 8.3 s, 306 MB peak, measured under analyser version 1).

### Core and the contract change in one reviewed batch (2026-12-12)
Contract and core change only as one reviewed batch with a `RENDER_CONTRACT_VERSION` bump, started when a real voice needs it and the bends of Formula and the next voice are written down (`docs/design/core-types.md`, section 4). Likely content: hits that carry pitch, a section or energy lane, a tail rule for the 50 ms silence reset that cuts sustaining mangle. The first Rust voice is Formula in `crates/drums`.

## Core types

### Core types came from a three-way design panel (2026-10-21)
`docs/design/core-types.md` specifies all 33 calls. The load-bearing ones:
- The gate is a span list and hits carry an anchor separate from `at`. Seeds, take slices and edit targets key on the anchor.
- A `NoteOn` carries no pitch; each note's key is the rounded lower median of the pitch curve.
- Hit voices route by role and never read curves; each hit carries 7-bit velocity, brightness, breath and mouth.
- Cache keys come from a hand-written canonical encoder with exhaustive destructuring, never from JSON text; `float_roundtrip` is on workspace-wide.
- The default export map is 960 PPQ at 120 BPM. Voices and renders are mono. Role names are `[a-z0-9_]{1,32}` and the default key map is GM drums with `perc` as fallback.

### Edit application tie-breaks (2026-10-21)
Seven tie-breaks in `apply_edits` are documented in `crates/core/src/edit.rs`. The ones that surprise: ForcePitch writes frames whose first sample lies in the span (centre-time misses short notes at 44.1 kHz) and clamps `st` to [-64, 192]; AddHit merges into a hit inside its tolerance before checking range; SplitAt in silence is `NoTarget`, and a snap that would leave a piece under 10 ms is `TooShort`. Edits are time-anchored, never index-anchored.

### Counter noise has no fixed zero (2026-10-21)
`NoiseStream` value(n) = mix(mix(n + a) ^ b) is 0 at one index. With b = mix(a ^ stream) that index sat near 0 for every seed, so the first draw was always 0. b is now mix(mix(a) ^ stream ^ salt), which puts the zero near 2^63. `noise_has_no_fixed_zero` and a frozen fixture guard it.

### Trigger seeds key on role group, not firing order (2026-10-21)
`SeedTree::trigger_seeds` takes a `TriggerGroup` (`Phrase` or `Role`) and counts the ordinal among earlier hits of the same role at the same anchor. Counting every hit at the anchor let pre-roll, timing feel or a nudge of one layered hit re-roll its sibling. Ordinals still ignore routing, so routing never moves a seed.

### Evidence may hold NaN in four columns (2026-10-21)
CentroidHz, BrightnessHarm, TiltDbOct and CppDb may be NaN (spectral shape of silence, harmonic units with no pitch candidate). `Evidence::new` canonicalises NaN to bits 0x7FC0_0000, because Rust does not promise `f32::NAN`'s bits across targets, so content hashes stay deterministic. Every other column must be finite; infinities are always refused.

## Render contract

### Render contract tie-breaks (2026-10-21)
- `SliceSource::read` returns output samples from `rescale_ceil(start)` to `rescale_ceil(end)`, with one slice id per trigger. A source must be position-pure: each sample depends only on (take, absolute output index). The bank reads each merged union once, because per-slice reads would copy overlapping 60 s slices against the 600 MB budget. `testkit::slice_purity_violation` audits an implementation.
- When the first activity starts after 10 or more quiet frames, the plan's first segment is empty; a voice with no activity has `end = 0`.
- `render_offline` publishes absolute output position as progress and checks `cancel` before every block, the first included.

### Reroll audibility applies only to hits with synthesised body (2026-11-10)
A hit at full mouth amount with no breath plays only the take's slice, which no seed touches, so a reroll is rightly inaudible. The audibility checks (region and mangle rerolls) cover only hits with mouth under 127 or breath above 0. The shrunk proptest case stays in the regressions file.

### Formula reads only what MIDI carries (2026-12-12)
This binds Formula, not the sound worlds (Product and scope). So that audio and `.mid` round-trip, Formula reads from a hit only its time, role, velocity and brightness (note on the role's key, velocity, CC74), and from a bass pluck only its gate time and the pitch at gate on (a phrase-lane note whose key is the span's lower median; the lens holds pitch flat per span, so no bend is needed). It reads nothing from breath, mouth, `amp_db`, vowel curves or hit length (length only keeps the voice active). A `.mid` written from the track and read back renders exactly as the track quantised to the file's ticks (`crates/drums/tests/midi.rs`, on the four fixture arrangements). That differs from the track's own render only within half a tick of each moved event, because the voice hears a hit from the sample it fires on: on the fixture's 150 BPM grid, two of the four arrangements differ (a hit moves up to 10 samples). On both founder takes no hit moves more than a sample and the read-back loop renders the same samples as the track.

### Tempo, swing and the variant are static voice parameters (2026-12-12)
Ticks per second, seconds per 16th, swing, loop slots, the loop's start sample and the variant's machine settings are voice parameters, not track data. The `.mid` carries tempo in its tempo map but has no slot for swing or the variant, so a `.mid` alone re-renders this voice only together with the project or export that holds them. Moving them into the track is contract-batch work.

### Voice output level is fixed at -6 dB (2026-12-12)
`OUTPUT_GAIN` applies after the DC blocker. The sketch scales each whole render to a 0.9 peak, which a voice cannot do. A one-pole high-pass keeps a signal within twice its input's range, so half level never passes full scale (the blocked stream peaks at 1.45 on the founder's loop; the voice peaks at 0.73).

### Formula parity is bit-exact before the blocker (2026-12-12)
Before the DC blocker the voice equals the sketch byte for byte (844,800 of 844,800 bytes). After it they agree within 6e-8 once 0.2 s have passed (the test asserts under 1e-5), since the sketch's high-pass starts from rest and the voice's carries over from the previous cycle. Where a remapped variant moves a bass note's start or changes its note without a pluck, the voice re-plucks and the export marks that pluck approximate; the committed fixture masks the windows after such plucks. The sketch's tables wrap, so the voice renders two cycles and the first primes the second (`takedown render` writes the second; `render_export --last-cycle` does the same for an export).

### Voice activity runs from one event to the next (2026-12-12)
A hit lasts until the next event if that comes within a bar, otherwise 0.25 s. A pluck's gate lasts until the next pluck, at most a bar. Ghosts and buzz run through a loop as in the sketch; a silence longer than a bar lets the voice go quiet and the driver reset it.

### One command: `takedown render take.wav` (2026-12-12)
The command analyses the take, finds its loop and bassline in the lens, arranges them for the variant (`formula::arrange`, the Rust port of `formula_export.py`'s half of the old path) and renders two loops through the contract's driver, writing the second: the loop the sketch renders, made to be looped (what rings past its end is at its start), since the voice's tables wrap and the first loop primes them; more priming loops change nothing. Loops before the written one differ from it, because the counter's polymetric terms count from its start, as in the sketch. Mono 32-bit float at the take's rate; `--out` defaults to `TAKE-takedown.wav` beside the take; `--bars` 4, 8 or 16 (default 8); `--variant` as-played (default), half-time, double-time or fill. On both founder takes it gives the same samples as the old path (Rust loop, Python export, voice) for as-played and double-time. The parity-only flags (`--cycles`, `--last-cycle`, `--no-dc-block`) left the command for `cargo run -p takedown-drums --example render_export`, which reads an export as the command once did; `formula_export.py` writes exports only for parity and to regenerate the drums fixture. The export format (`schema_version` 1, through `core::migrate::load`) is unchanged and is also what `arrange` builds.

### A Formula variant is a fixed relationship and machine setting (2026-12-12)
The sketch's roll 2 draws one of three variants and jitters its settings from a numpy generator Rust cannot reproduce, so the Rust variants are fixed. As-played is the sketch's roll 1 (`BASE`). Double-time is exactly the roll-2 setting the founder heard and liked (kick 1, ratios 5:3 and 8:5, mods 3 and 7, kick depth 13, hat bits 6 and 1, bass operator 2 at 4,500 counts, stutter 341, hold 2, 2 bits shed, tightness 0.55). Half-time and fill take the first option of each of the sketch's picks and the middle of each integer range (half-time: reset 100 from the first half; fill: segment 430); neither has been heard. Velocity and brightness go to 7 bits before the variant's "louder wins" comparison, as in the sketch, and rounding is half to even. The remap equals the sketch's on the four cases of the drums fixture, whose input loop and `rel`/`off` the fixture now records. Dice over variants belong to the app.

## MPE MIDI

### The `.mid` is the voice's track for one loop (2026-12-12)
`takedown render` writes `OUT.mid` beside `OUT.wav` from `formula::loop_track`: a one-cycle build of the same export, which places every event at the sample the written loop plays it, cut at the loop's end so the file is one loop long (a hit or gate that would ring into the next repeat stops at the end, and the next loop's first pluck, which slot rounding can put a sample before the end, is left out). The binding is `formula::midi_binding`: the default MPE profile (phrase lane on channels 2 to 4, hits on 5 to 16, bend range ±48, CC74 brightness) with GM drum keys kick 36, snare 38, hat 42 and percussion 56 as the fallback (the lens's role is `hat`, which `RoleMap::gm_default` lacks), 960 PPQ refined by `exportable_for`, at the loop's tempo. The file holds the hits and plucks the WAV plays, each within half a tick, and reads back to the track `quantise` makes.

### `takedown-midi` resolves what the spec left open (2026-12-12)
- `quantise` is the free function `takedown_midi::quantise`; `ControlTrack::quantise` stays unimplemented in frozen core.
- The track's length and tick origin ride in one sequencer-specific meta event on the conductor track (0x7D, "TKDN", version 1, two big-endian u64). A file without it (a foreign file) ends where its last event ends and starts at tick 0.
- `decode` parses, builds a raw track (expression looked up by tick; among writes at one tick the largest wins; notes paired first in, first out per channel and key) and quantises it under the file's binding, so an import is canonical by construction.
- The quantised track's roles are the roles its hits use, sorted: a file cannot say a role exists without a hit, so a voice finds its roles by name (`Built::with_track`).
- Polyphony choke: when a hit starts with every hit channel busy (a note's end tick counts as busy), the busy hit that ends soonest is cut to a tick before the new one, or dropped if that leaves under a tick; the new hit always plays. A hit that cannot fit before the track's end is dropped. Both count in `choked_hits`.
- A boundary that would land after the track's end moves to the last tick inside it. The pitch lattice's key is the lower-median key of the original pitch over the snapped span's frames, and the snap keeps the rounded semitone, so `quantise` is idempotent. Before the first span (and with no spans) frames hold the rest values; a span under 5 ms takes no part in the fill.
- Hits are ordered for channel assignment by what the file carries (time, key, velocity, brightness, breath, mouth, length), never by anchor, so a re-export assigns the same channels.
- On import the bend range is the file's first RPN 0 on a member channel, else on the manager channel, else ±48 with an MCM and ±2 without; a hint supplies lanes, CCs and the role map, not the time map. `quantise` and `encode` refuse a binding that is not already exportable at the track's rate (a tick over 5 ms or not over a sample) and rates under 1.2 kHz; `decode` refuses a length over an hour (a day of curves, from a hundred-byte file, would hold close to a gigabyte).

## Persistence

### All JSON goes through `core::project::json` (2026-10-21)
An exhaustive check of all 2^32 `f32` bit patterns found two (about +/-7.038531e-26) whose shortest decimal lies exactly between two floats when read as `f64`. serde reads `f32` through `f64` inside tagged and untagged enums and `serde_json::Value`, so they came back as the neighbouring float and changed an `InterpKey` after reload. `project::json` writes those two with a longer exact decimal and is otherwise byte-identical to serde_json. Every JSON writer (hit cache, teach files, imported tracks) uses it, and decoding is from text, never from a `Value`.

### Versioned files are loaded strictly (2026-10-21)
`migrate::load` requires a version, refuses newer ones (`TooNew`), runs migration steps, then decodes strictly. `core::strict::{map, set}` refuse a repeated key or set element, and `strict::check_unique_keys` scans the original text because a `Value` keeps only the last of equal keys. The hit cache reads `container_version` first: any other version, a missing one or another key's set is a cache miss. `alloc_id` returns `Result` (`IdsExhausted` at `u32::MAX`).

### MIDI bindings are validated (2026-10-21)
`MpeProfile::validate` requires role keys at most 127 and injective with the fallback mapped; both lanes ordered inside member channels 1..=15 and disjoint, the phrase lane at least 3 wide; the four expression CCs distinct and not data entry, increment, decrement, the NRPN/RPN selectors (6, 38, 96 to 101) or channel mode messages (120 to 127); bend range 1..=127.

## Persistence tie-breaks (2026-10-21)
- Evidence onsets are sorted non-decreasing with `at < take_frames`, and Evidence equality is bitwise.
- `Interpretation::validate` cannot see evidence headers or imported tracks, so `check_evidence` and `check_track` do those checks.
- Render keys treat the backend list as a set: order is irrelevant and a duplicate is an error.
- `Project::save` refuses an invalid project and never overwrites an existing `.bak`.
- `TimeMap` breaks ties upward; a tick before the origin maps to sample 0.
- A NaN or infinity fed to `TakeHasher` poisons that hash and is rejected at `finish` (a capture bug).

## Evidence

### Evidence is parameter-free; the lens decides (2026-11-09)
Evidence stores the top three pYIN troughs (frequency, probability) and the total voiced probability per frame; `evidence::decode` is a pure function of `DecodeParams` (range prior, step size, octave-jump penalty, switching cost, voicing threshold), so the lens re-decodes a 10-minute take per slider move without touching audio. Top-3 loses further troughs' mass; on Vocadito that cost nothing measurable.

### Evaluation stays conservative; eagerness is a lens setting (2026-11-09)
The founder wants pitch detection eager for sound (guessing even where a pitch is implausible) and the analyser's discretion visible for evaluation. So `takedown analyze`, the scoreboards and `research/eval/listen.py` keep conservative defaults. Eagerness (a lower voicing threshold, holding pitch through unvoiced frames) and how many onset candidates become hits are lens controls that never change evaluation numbers. A click stem and a pitch sine played against the take count as evaluation, especially for unannotated takes.

### Pitch and voicing are decoded separately (2026-10-21)
pYIN's joint model scores unvoiced states at `(1 - p) / n_bins`, so any frame with a candidate far above `1 / n_bins` decodes voiced: 27.6% voicing false alarms on Vocadito. Scoring unvoiced states at `1 - p` fixed that but let the unvoiced layer's pitch memory drift (RPA 98.7 fell to 87.7). The decoder runs a pitch-only Viterbi (unvoiced mass spread over all bins as a floor, so the path holds through gaps) and a separate two-state voicing Viterbi (threshold 0.5, switch probability 0.01). Current Vocadito numbers are in `docs/STATUS.md`.

### Octave jumps are penalised by transition, not prohibited (2026-10-21)
Transitions are a triangular kernel of +/-2.155 semitones per 5 ms frame (pYIN's 35.92 octaves/s) plus near-octave links at 1e-3 of a local move's weight. A one-frame octave blip cannot win; a sustained octave disagreement can be corrected. One normaliser serves every row: per-row normalisation made the range edges attractors, so held pitch fell by octaves through long gaps; now 220 Hz holds through 400-frame gaps. The default range prior, 55 to 1100 Hz, is a lens setting. With no in-range candidate f0 is 0 throughout.

### Analyser constants (2026-12-12)
- Candidate range 40 to 2000 Hz; YIN window 25 ms centred on the frame; loudness window 23.2 ms (A-weighted mean square, dBFS, floor -120).
- Spectral window 46.4 ms; tilt is a third-octave band regression, 100 Hz to 8 kHz, including the nominal 8 kHz band (centre 8063 Hz); CPP uses quefrency 60 to 880 Hz, smoothed over 1 ms (CPPS-style).
- Centroid stops at 16 kHz so it does not scale with capture rate (765 Hz at 44.1 kHz against 901 Hz at 192 kHz for one tone). In harmonic units it divides by the most probable candidate, which is parameter-free; dividing by the decoded f0 is lens work.
- Silence below -90 dBFS and harmonic units with no candidate are NaN. Non-finite input samples read as 0 (one NaN otherwise erased onsets for 150 ms). A WAV with sample rate 0 is an error.
- `ANALYZER_VERSION` is 2.

### Onsets: keep every candidate, backtrack to 30% of the rise (2026-10-21)
Evidence keeps every SuperFlux local maximum (24 bands per octave, 30 Hz to 17 kHz, lag 2 frames, max over 10 ms before and 20 ms after, strength above a 150 ms trailing mean), refined by backtracking to where the 2 ms energy envelope crossed 30% of the rise from its 60 ms floor to the peak, plus that rise in dB. SuperFlux's 50 ms post-max and a 15%-of-peak backtrack both put onsets 20 to 40 ms late on two-part beatbox sounds (a soft "p" before a loud "kh"). The default pick in `onset::pick` (threshold 1.1, 60 ms refractory, and within 100 ms of a kept onset only candidates rising 25 dB) is for `analyze` and evaluation; the lens owns the real decision. These values were chosen while looking at AVP, so AVP numbers are optimistic and the golden set is the honest test. Audio before the take is silence, so a take that starts mid-sound has a candidate at frame 0, and instant attacks read up to 1 ms early (shifting by half a box made AVP timing worse).

### Onsets are found relative to the take's own floor (2026-12-12)
SuperFlux compressed each band as `log10(1 + m)`; the `1` was tuned on 16-bit integers, and on floats in [-1, 1] the knee sat near -29 dBFS for white noise, inside normal recording levels. Detection shrank with gain while the pick threshold stayed: AVP recall at +/-25 ms was 93.5, 80.6, 42.7 and 7.3% at 0, -10, -20 and -30 dB. Each band is now compressed relative to its own 10th-percentile floor, `log10(1 + max(m, floor) / (floor * K))`, with K putting the knee 45 dB above it, so gain and FFT length cancel and capture rate no longer matters. A margin sweep at 20, 30, 40, 45 and 50 dB gave F 81.5, 86.8, 91.0, 92.4 and 92.4; 45 keeps recall (96.0) where 50 trades it for precision. A hit must peak about 25 dB over its bands' floor to pass the default pick (23 dB was missed in a synthetic test, 26 found); the founder's hits sit 30 to 46 dB up. The floor is offline (the detector holds every frame's band magnitudes until the take ends); a live monitor needs a running floor by minimum statistics, which the per-band design takes without other changes. `score.py avp --gain-db G` keeps gain dependence measurable.

### The noise floor is a primitive computed from stored evidence (2026-12-12)
`floor::noise_floor_db` is the 10th percentile of `LoudnessDbA`, ignoring digital silence. It is a pure function of the stored column, so core's frozen columns and file format do not change; `takedown analyze` writes `above_floor_db` per frame. No threshold on it is in the default pick: on the founder's take the fix alone moves picks under 20 dB above the floor only from 14 to 12. Dropping those is a lens decision (the research lens drops hits under 18 dB).

### `takedown analyze` CSV contract (2026-10-21)
One row per 200 Hz frame (stdout unless `--frames`). With `--onsets`, every candidate with strength, rise and a `picked` flag, so threshold sweeps need no re-analysis. Undefined values are empty fields. `f0_hz` is defined on every frame and `voiced` says whether to use it; `score.py` follows the MIREX convention (negative frequency when unvoiced), so RPA and RCA measure pitch independently of voicing. The CSV is an evaluation format, not a store. Argument parsing is hand-rolled; three flags did not justify a parser dependency.

## Sound and lens

### Claude designs the sounds; the founder judges by ear (2026-11-10)
Assembling patches in Reaper tests the founder's taste in other people's synths, and Claude could not evaluate the result. Palettes are authored by Claude and judged by the founder; he does not hand-tune patches. Claude cannot hear, so it verifies by measurement (levels, attack timing, spectrograms, the page driven in a browser) and says "measured, not heard". The MIDI-out commands in `research/sketches/precheck.py` are optional; its `analyze` helper is shared by the other sketches.

### Hit selection in the research lens (2026-11-10)
An onset is a phrase accent when a pitched stretch of 300 ms or more starts within 60 ms of it or it falls inside one. It is dropped when its peak is under 18 dB above the take's floor, or when strength is under 1.5 and rise under 22 dB. On AVP's improvisations 97% of annotated hits stay hits (the rest are mostly pitched "bmm" kicks, which become bass notes) and the rule removes 30 unannotated onsets for 2 real ones. A phrase is eager, as the founder asked: a frame is tonal if the decoder called it voiced or gave voiced probability of 0.25 or more, provided it is 15 dB above the floor (which silences the fan tone at about 59 Hz); gaps under 60 ms are bridged and runs under 80 ms dropped.

### Hit roles (2026-11-10)
Kick is found by low-band punch: the upper of two clusters of how far the hit lifts 60 to 200 Hz above that band's floor, if the clusters sit 6 dB apart. Snare against hat is two clusters of log centroid. Against AVP's labels this scores 61% overall with 92% kick recall; three-way clustering on brightness, tilt and decay got 60% but found the founder's breathy kicks only when low-band punch was used, and splitting kick from snare by brightness inside the punchy group was worse (55%). Role from teach takes (about ten of each sound): majority role of the three nearest taught hits on z-scored log brightness, tilt and log decay gave 74.4% on AVP's 28 improvisations taught from each performer's isolated hits, about 73% from 10 per role. Without teach takes, three brightness clusters give 53.8% and always guessing the commonest role 40.8%. Snare against hat is the main confusion; if the lens's roles fall short of the 85% target, a per-user head (nearest neighbours on MFCCs) has to earn it. A hat ringing past 180 ms is open (AVP closed hats: 75th percentile 165 ms; open: 25th percentile 185 ms).

### The snare is the sound on beats 2 and 4 (2026-11-10)
The founder's backbeat sound is loud between 1 and 8 kHz with little above (high-band ratio about -10 dB); his off-beat hats sizzle above 8 kHz (about -2 dB). A brightness split had called the backbeat a hat and left the loop with no backbeat. In the lens, non-kick hits split at the midpoint between the median high-band ratio of the pattern's backbeat hits and that of its off-beat 8ths, and the backbeat side is the snare. This uses metre, so it applies only where a bar exists: as a general classifier it is no better than centroid (60.8% against 61.0% on AVP).

### A loop takes the performance as material, not a score (2026-11-10)
The founder's brief: "generating a loop or palette based on the input but not strictly attempting to match it", accepting a looser link between performance and sound. The loop lens finds tempo by beat tracking (velocity-weighted pulse train, autocorrelation with a broad prior near 100 BPM, Ellis's dynamic-programming tracker); the best two bars on the 16th grid become the pattern and another two the fill; hits keep the performed swing (next entries) and half their remaining timing deviation; the most melodic 10 s of humming becomes a bassline in its Krumhansl-fitted key that plucks on the kicks. On the founder's take, through analyser v1: 109 BPM, swing 0.21 sixteenths, A minor, 8 bars of 17.6 s. Tails past the loop's end fold back onto its start (`loop.wrap`) so the repeat does not click.

### Swing is read over the whole beat region (2026-12-12)
The loop's swing is the median deviation of every hit on an odd 16th of the beat region the loop comes from, minus that of every hit on an even 16th, on the region's own grid, counting hits between its first and last 16th and within 0.45 of a 16th, clipped to -0.1 to 0.4; 0 when no hit sits on an odd 16th (`lens::pattern::region_swing`). The sketches took the same medians over the 2-bar pattern alone, five odd-16th hits on the founder's first take, so the swing moved with which quiet onsets the detector picked: 0.21 through analyser v1 and 0.05 through v2 on the same window, and the founder heard the 0.21 loop. Over the region the first take has 10 odd-16th hits and reads 0.067 (leaving out any one gives 0.045 to 0.089); the second take reads -0.007 over its steady stretch (next entry), so it plays straight; the synthetic take, played at 0.2, reads 0.211. Velocity-weighted medians, a 25% trimmed mean and a kernel fit of swing and grid offset were measured too (first take about 0.09, 0.08 and 0.04; all within 0.016 of 0.2 on the synthetic take); none was clearly steadier, and the median is the sketch's own estimator.

### A beat region ends where its hits stop fitting its beat (2026-12-12)
A beatboxed region can hold more than one beat: the founder's second take plays a steady 86 BPM from 12.5 s, then from 23 s a roll with hits about 115 ms apart (two thirds of a 16th), which no single 16th grid fits. Read as one region, its grid ran through the roll and the pattern's last two beats came from it (a kick and a snare snapped to one 16th, a hat dropped). `lens::tempo::steady_parts` (and `loop.steady_parts`, the same steps) tracks each region, takes each hit's distance from its nearest 16th in time order, and finds the point where the mean distance before and after differs most, with at least 8 hits a side (fewer loose hits are a stumble). It cuts there when one side is steady (mean under 0.1 of a 16th), the other loose (over 0.15) and the steady side lasts 4 s; the loose side stays a region if it lasts 4 s, and each part is read again. Steady beatboxing on both takes and the synthetic take sits 0.05 to 0.07 off its grid and hits at random would sit 0.25 off; the thresholds sit between, and were set with the second take in view at the founder's request, so a third take is their real test. On the first take nothing is cut and every render is unchanged. On the second, three regions are cut (at 23.0, 100.7 and 112.2 s) and the loop now comes from 12.5 to 23.0 s at 85.79 BPM. That stretch holds one 2-bar window but not a second at least 8 beats away, so the loop repeats its pattern with no fill; the roll is not used.

### Hum, key and bass follow the sketch, edge cases included (2026-12-12)
`lens::hum` and `lens::bass` port `loop.py`'s `hum_notes`, `best_key`, `snap` and the bassline of `extract`, and match them on the same evidence: on the synthetic take and both founder takes every note boundary, key and pluck is equal. The degenerate cases are the sketch's too: no notes or an exactly constant pitch-class histogram keeps C major (numpy's `corrcoef` gives NaN, which never beats the best so far; a histogram flat only to rounding picks whichever key the noise favours, and the lens's correlation can differ from numpy's in the last bits, which only a near-tie between keys would notice); one pitch class gives its major key; a note with no finite harmonic centroid gets brightness 0.5; the octave shift of a median exactly between octaves rounds half to even; `medfilt` pads with zeros, so the first and last 5 frames of the take read a lower median. The bass's note boundaries sum the hum notes' lengths in numpy's pairwise order so a boundary on a half 16th rounds the same way. With fewer than 2 hum notes there is no key and no bass. The parity tests compare hum pitch within 1e-4 semitones and brightness within 1e-5, since the lens reads the analyser's f32 where the sketch reads its CSV text, and frame counts exactly.

### Choosing a pattern (2026-12-12)
Scoring windows by on-grid hits alone picks the densest one: on the founder's 44 to 77 s section that was 27 hits, 20 of them snares, the "scattered" feel he named. `form.groove` re-scores each candidate: -0.6 per hit past 18 in two bars, +1.5 per downbeat kick (up to 2), +1.0 per backbeat snare (up to 4), -3 when fewer than 2 kicks. The fill is the best window at least 8 beats away. The weights were set by reading the patterns they pick, not tuned against a verdict; that section's pattern now has 16 hits.

### The lens is its own crate (2026-12-12)
`crates/lens` (`takedown-lens`) holds what every voice reads from a take: onset events and hit selection (`events`), roles (`roles`), tempo, beats and the 16th grid (`tempo`), the pattern, fill, swing and the loop's hits (`pattern`); hum notes and the key (`hum`) and the bassline (`bass`). It is a crate, not a module of `drums`, because the plan puts roles and the loop lens-side, every voice and the app will read them, and `drums` should hold voices. It depends on `evidence` (the `Analysis`, the default decode and the default onset pick, as `takedown analyze` writes them for the sketches) and `realfft`, not on `core` or `render`: its output is its own types (`TakeHits`, `Loop`), and turning a `Loop` into a voice's `ControlTrack` stays with the voice (`docs/design/core-types.md`: a voice's lens lives with the voice), which is Formula's part of the one-command milestone. `LensSettings` from `core` has no consumer yet; the only setting is the loop's bar count. The crate's `loop` example prints and exports what the lens found; it is a measuring tool, not the CLI.

### The Rust lens is checked against the sketches on the same evidence (2026-12-12)
The port follows the sketches' behaviour, edge cases included (numpy's half-to-even rounding, `convolve` alignment, first-maximum ties, the later window winning a tied fill as Python's tuple `max` does). It is checked two ways: `crates/lens/tests/parity.rs` against `research/sketches/lens_fixture.py`'s run of the sketches on a synthetic take, which the test rebuilds from a counter hash so no audio is committed; and `research/sketches/lens_compare.py` on the founder's takes (numbers in `docs/STATUS.md`). The synthetic take has a steady 100 Hz tone under it, as a fan puts in a room: without low-band room tone any hit after a long kick read as punchy (44 of 59 hits became kicks), and the tone raises the loudness floor but not the high bands' floors, so a quiet click is picked and then dropped for peaking under 18 dB above the floor. Its kick is short (35 ms decay) for the same reason.
- Deliberate differences: the floor is the evidence primitive (nearest rank, ignoring digital silence) where the sketch takes a linear percentile over every frame; the tempo search's autocorrelation stops at lag 400, past the longest lag it reads; brightness ranks use a stable sort; swing is read over the whole beat region (entry above), so the parity test checks it against the synthetic take's own 0.2 and lets the loop's odd-16th hits move by half the difference.
- Kept as the sketch has them, for the second take to judge: brightness ranks are not recomputed after the backbeat split; `two_means` returns its centres reversed when more than three quarters of its values tie, and then finds no kick; the window score counts a hit on the next window's first 16th (slot 32) as a downbeat while the pattern wraps it to slot 0.
- The analyser's f32 spectra differ slightly between platforms (Windows read one onset's brightness 1.0e-6 relative off macOS), so continuous values are compared within tolerances that allow it, and `crates/lens/tests/margins.rs` nudges every evidence value by up to 1e-4 relative and every sample by 1e-5 and requires every discrete decision (event kinds, tonal mask, roles, split, windows, pattern, loop slots, tempo) to come out the same. On the synthetic take they held at 1e-3 and first moved at 1e-2 when the test was written.

### The take as a piece, in the order performed (2026-12-12)
`research/sketches/form.py` renders the whole take: each beat section with its own pattern, each hum, whistle or noise passage as an abstract section the palette renders in its own world (`render_section`, synthesised; `Section.fit` is used only as an exciter or control). It is not an arranger, a looper or a piano roll. Thresholds were read off one take and are open to change: pitched for 40% of the surrounding second means hum (whistle above 500 Hz); 7 hits per second over 4 s means noise (his densest beatboxing peaks at 6.5, the noise passage averages 7.3; pulse-regularity autocorrelation did not separate them, 0.02 to 0.06 for both); 1.5 per second over 2 s means beat.
- Beat sections count at half weight per second and get at least 4 bars, even (a pattern that changes every 2 bars is restless). Abstract material plays at no less than 0.75 of the take's speed, cropped to its most pitched or densest window instead of rushed; at 0.45 a hummed melody ran at twice its speed. The founder's take gives 41 bars, 90 s, about two thirds abstract.
- One tempo and swing for the piece, from the beat section whose 2-bar window scores best.
- Each section's level is pulled to within 6 dB of the median as a static gain, for listening only; the product will not do it. Listening files are normalised to -16 LUFS (BS.1770, gated) and soft-clipped above 0.7 for equal loudness.
- Single-palette pieces lead with the variants the founder liked: formula double-time, pulsar double-time, prepared half-time, breath as played (the pad). The mixed piece takes each kind of section from the palette whose verdict suits it: beats from formula and pulsar in turn, hums from the breath pad, the whistle from prepared, the noise from chaos.

### A reroll must change the arrangement (2026-12-12)
A reroll that sounds the same is a dead die. Each palette's `params(rng)` picks one of two or three designed variants (half-time, double-time, three against four, a five-beat chirp train) and jitters within it. Variants measured 0.12 to 0.26 apart (`diversity.py`, median pair = 1.0) were near copies; they now sit 0.42 to 1.34 apart. The same holds for the product's dice.

### Palette rules from review (2026-12-12)
- No limiting on a summed mix: a reviewer removed a soft knee from chaos's sum.
- Chirp (palette removed; applies if it is ever ported) keeps one static gain per bar for the second half of a loop, fitted once from its own render and applied to events, not the sum. A Rust port must author it, since the lens cannot see audio.
- Formula keeps a 12 Hz DC blocker: its voices are unsigned 8-bit and sit off zero without one.
- Prepared's modes are capped at 9.5 kHz and lose gain and ring time above 5 kHz, with three low-passes after the drive, because its hats and snares rang sparse inharmonic lines out to 22 kHz, the likeliest source of the "low bitrate" note. Energy above 8 kHz fell from 10.1% to 0.1% and the centroid from 2,680 to 571 Hz, darker than intended; the founder then called the darker prepared drums "awesome", so the cut did not cost what he liked.
- Most palettes put 20 to 40% of their power below 100 Hz against 13% in the founder's own sounds; that is a taste call left to the ear.

## Listening and evaluation

### A listening test asks a question whose answer changes what gets built (2026-12-12)
Correctness checks (a port, a parity) are measured and reported, not listened to. Every listening test states its question and what each possible answer would change, and contains something new worth hearing. The Formula port check broke this rule. It played the Rust Formula voice against the Python sketch and a shuffled-hits control, and the founder wrote: "I'm not sure what this latest listening test was supposed to demonstrate. There's 6 takes, and each half of those seem pretty self-similar. I wouldn't say any of the 6 are standouts at all, and previous rounds have produced takes that I find to be more interesting and more usable." Reading: he could not tell Rust from Python (expected, they are bit-exact), and the control (his hits shuffled in role, velocity, brightness and length, times kept) was not audibly worse. In Formula, what the hits are and how hard they are barely show; the 16th grid, the swing and the hummed bass carry the sound. Under the old gate rule (continue if Rust and Python are indistinguishable and the control is audibly worse) the first half passed and the second failed. Consequence: Formula stays the pipeline's first voice because it exists and is exact; "the performance is audible" is asked of the next voice, Prepared (strings struck by the mouth hits), where a shuffled-hit control is a real question.

### A listening page is blind, short and checked (2026-12-12)
`docs/LISTENING.md` has the protocol the founder endorsed ("a good way to consolidate feedback rounds"). Rules that cost time to learn:
- About six renders per test, one per idea, chosen with `diversity.py --pick`; a second variant goes in only when the reroll is what is tested. Nine similar renders tired him; in a set of thirteen he was tired of the beat by the eighth. A page that compares sound worlds (`worlds.html`, filled by `worlds_page.py`) has one section per stretch of the take, the take first and about five worlds after it, so each world is heard on different material and a switch within a section keeps the moment.
- All page writers go through `render.write_page`, which runs `node --check` on the filled-in script when node is installed and stops on failure. A `//` comment once commented out a loop's closing brace and the page never parsed, in any browser; the in-browser check had run before that edit.
- Pages open from `file://` and preload their audio. If one must be served, the server must answer range requests; `python -m http.server` answers a `Range` request with 200 and the whole file, which breaks seeking.
- Letter-to-render mappings that were reconstructed, not recorded, are logged as inferred.

### A knob must earn its place; no new knobs (2026-12-19)
No new knobs while the workbench is the product: the worlds' spaces are already too wide to search. A knob is re-tapered, given a smaller Nearby step where his keeper's good band is narrow, or removed when it is flat at his keeper and at every starting point of its world.
The slider page put swing, decay, grit and crush on the Formula loop, re-rendered live. The founder found the sliders did less than they suggested and sounded like basic effects: sliders over a voice that shows little of the take only show how little there is. Knobs came back with the workbench, on worlds he chose, and each is measured before it ships: its two ends must differ by at least about 1.5 dB in long-term spectrum or in loudness envelope on the hum or the beatbox stretch, or it is re-ranged or dropped (a knob that answers the voice may rest on a beatbox). The page (`listen.py`, `sliders.html`) and the drums crate's `arrange` example that fed it are removed; git has them, including the way it rendered on request in about 40 ms and swapped renders in place at equal loudness.

### Sketches are verified to a budget (2026-12-19)
A sketch is checked for two things: it is not broken (it makes sound, does not clip hard, has no DC, is not the take with an effect on it) and it is audibly different where it claims to be (a knob's ends, a new world against the old). Byte parity, adversarial review, mutation and soak testing are spent on sound the founder has kept and on code that ships. The workbench's world CLIs were re-rendered byte for byte (117 files) while he had kept one sound; that effort now goes to search.

### Search never models taste (2026-12-19)
Nothing learns or ranks by what he keeps. His keeps (kept renders and saved presets) are anchors, not scores: Nearby steps around a keep rather than wandering from the last render, a render that measures as a near-duplicate of one he has heard is skipped, and a third of each sheet is drawn far from every keep, so the search keeps finding what he has not heard. "Taste compass" in the plan's Not doing list is the same rule.
- Nearby's sizes are distances, not slider steps: 0.1, 0.2 and 0.4 on the fixed scale (1.0 a typical pair of his first renders; his own single-knob moves have a median of 0.16). The step that lands near each size is learned per world as it goes (each step scaled by the ratio of asked to measured distance to the power 0.7), because a world's sensitivity varies by a factor of ten across its knobs and places.
- The distance is measured against the keep's settings rendered on the take and reading on screen, so a change of take or reading is not counted as a knob move. That reference render is made once, cached, and neither shown nor logged.
- A near-duplicate is a render under 0.06 from one heard (in the history or kept). Even a 0.0001 knob move in the feedback web measures 0.04 (its timbre the same, its rhythm a little different), so near-duplicates there are real repeats, not chance.
- An overnight batch with `--near-keeps` draws two thirds of its renders near keeps, and its sheet is two thirds near (spread, none a near-duplicate of its keep) and a third far (at least 1.0 from every keep). The first blind sheet stays spread against random: it asks whether picking for spread helps, and keeps do not exist yet.

### Renders are compared by a sameness measure, not a quality measure (2026-12-12)
`diversity.py` scores timbre as a single Gaussian over MFCCs with symmetrised KL divergence (Mandel and Ellis 2005) and motion as fluctuation patterns (Pampalk 2006), each scaled so the median pair of the pool is 1.0. It picks the subset most unlike each other and checks new work against what came before. It recognises each palette's two variants as nearest neighbours, so it sees palette identity. It says nothing about whether anything is good.

### `measure.py` is a proxy for listening (2026-11-10)
It reports punch (hit peak over what was already sounding), drone (how often 30 to 150 Hz stays near its loudest), on-grid share of transients, and whether rendered level and brightness follow the performed ones. Palettes that read as tight and responsive (punch 11.5 to 20.3 dB against 6.2 for the first crushed palette; on-grid share 50 to 62% against 26%; brightness following 0.41 to 0.69 against 0.12) still need the ear for character. A high score is not a verdict.

### Taste, as the founder's verdicts have set it (2026-12-12)
Detail and verbatim notes are in `docs/LISTENING.md`. The standing rules: reinterpret the groove rather than vary the timbre; pads and hums should read as musical; keep density moderate; no codec sheen; widen the tonal palette; he wants trap and more tuning and polish. These steer what Claude designs next; they are not acceptance tests.

## Research environment

### Research runs on Python 3.13 through uv (2026-10-20)
`research/` is a non-package uv project: `.python-version` 3.13 (not 3.14, for wheel availability across the scientific stack), `uv.lock` committed, mir_eval pinned to 0.8.2 exactly. Python is an evaluation and sketching tool; nothing in the shipped binary depends on it. numba is a research-only dependency for per-sample feedback loops.

### Evaluation output goes to `research/out/`, not to CI (2026-10-21)
Scoreboards, CSVs, renders and pages go to the gitignored `research/out/`. The Python harness is not in CI: the datasets are 280 MB and no scoreboard baseline is committed. The founder's takes live in the gitignored `research/data/golden/` (next entry).

### The founder's takes (2026-12-12)
`research/data/golden/takedown0.wav` (179 s, 24-bit, 48 kHz) is the first take, sample for sample the file the sketches read (`01-261109_1228.wav` in his Reaper project). `research/out/sketches/01-261109_1228/original.wav` is the listening copy `render.py` writes (normalised to -16 LUFS, soft-clipped above 0.7), not an input. `takedown1.wav` (232 s, 24-bit, 48 kHz, added 2026-12-12, uncorrelated with the first) is taken to be the second take of `docs/RECORDING-PROTOCOL.md`; the beat-region cut was tuned with it in view. Both exist only on his machine until he copies them off it. No threshold (onsets, roles, sections, tempo) is tuned again until five short takes on a second mic exist (`docs/RECORDING-PROTOCOL.md`).

### Role classification and MIDI-out checks (2026-11-09)
The hand-written SMF type 1 from `precheck.py` is at 120 BPM and 960 PPQ (Reaper's default), so no MIDI dependency is needed. Checked with mido: note times within 0.2 ms of the hits, and pitch rebuilt from the MPE bends within 1 cent of the decoded f0. This is a throwaway check, not a contract for the midi crate. The role numbers it produced are under "Hit roles".

## Tooling and process

### Notes are kept by meaning (2026-12-12)
Decisions in force are grouped by topic and edited in place. `docs/STATUS.md` holds the current state only. `docs/LISTENING.md` holds taste by theme. No sequence names (week, round, session) and no commit SHAs in notes. Superseded notes are deleted, because git keeps them. This is the founder's direction: notes that record sequence instead of meaning belie lazy note-taking.

### `docs/research/` is removed (2026-12-12)
Its live content went into `docs/PLAN.md` (positioning, engine options, risks, lessons, later and not-doing lists), `docs/STATUS.md` (confirmed defects), `LICENSES.md` (datasets) and the evidence crate's docs (DSP methods). Research docs rot; the maintained rules are `CLAUDE.md`, `docs/PLAN.md`, `LICENSES.md` and this file.

### `research/week0/` becomes `research/sketches/` (2026-12-12)
The palettes no verdict kept are removed: the six eight-bar-loop palettes and chirp. Kept palettes are those used by a render marked "would use" or by the mixed piece (formula, prepared, pulsar, breath, chaos). The mixed piece re-renders bit-identical after the move.

### The app stub crate is removed (2026-12-12)
It only printed its version. It returns as a crate when the window app milestone starts.

### Settled calls from the re-evaluation (2026-11-10)
- Sound comes before infrastructure. Core and the render contract are frozen (no new tests or reviews) until a real voice, lens or app needs a change.
- Offline first: the live path comes after an offline render is good.
- Evidence is observation and the lens decides; anything a slider changes is lens work.
- The anchor stays separate from firing time.
- Loading is strict (versions checked, repeated keys refused, typed decode from text).
- Migrations, the edit language and the exact-float writer are kept. The founder chose them, and deleting built machinery buys nothing.
- The golden set is reordered, not abandoned.
- Every stretch of work should end in something the founder can listen to.

### Toolchain and lints (2026-12-12)
Edition 2024, MSRV 1.90. `rust-toolchain.toml` pins the latest stable (1.100.1); local and CI lint identically, and a new stable cannot turn CI red overnight. Bump the pin soon after each release and fix new clippy lints in the same commit; the founder prefers staying current. Dependencies follow the same preference: the weekly canary runs `cargo update`, and bumps that pass land. Workspace dependencies nothing uses are dropped (cargo warns about them) and come back with the first code that uses them. Clippy `all` and `pedantic` are at warn in `[workspace.lints]` with the numeric-cast and doc lints that fight DSP code allowed; CI uses `-D warnings`. `unsafe_code` is warn, not forbid, so a justified block with a comment stays possible. The `cargo test` profile uses opt-level 2 so DSP and property tests run at useful speed.

### CI is one workflow with the canary folded in (2026-10-21)
One job per OS (macos-latest, windows-latest): fmt check, clippy with `-D warnings`, build of all targets, then tests, with `RUSTFLAGS=-D warnings` and Swatinem/rust-cache. The dependency canary is the same job on a Monday schedule with `cargo update` first, not a second workflow.
