# Listening rounds

How a listening round runs, and what every round so far played, heard and changed. Claude cannot hear, so each round ends in a page the founder listens to; the founder's verdicts decide what the next round is. After round 3 the founder said the blind listening test is a good way to consolidate feedback rounds (`docs/STATUS.md`), so the steps below are fixed until a verdict says otherwise.

`research/README.md` has the commands, `docs/STATUS.md` the numbers, `docs/DECISIONS.md` the calls. This file holds the protocol and the verdicts.

## Part 1: Protocol

### Making a round

1. **Brief from the last verdict.** Claude turns the previous round's verdicts and notes into a brief per idea: what it is, what it does with the take, what to avoid. An idea is a sound world plus a way of using the performance, not a timbre alone (round 2's six palettes differed in timbre and shared one pattern, so they sounded alike).
2. **Design.** One Sonnet designer agent writes each idea as a module in `research/sketches/palettes/`. A second Sonnet reviewer agent checks determinism, the project's rules (no bus effects, no sample library) and bugs, and fixes what it finds. Round 3 added a second pass: Claude read each render's spectrogram and the measure first, and the reviewers fixed what that showed.
3. **Check by measurement.** Claude cannot hear, so every round is measured before anyone listens, and the write-up says "measured, not heard".
   - `research/sketches/measure.py`: punch, drone, on-grid share, whether level and brightness follow the performance. It catches broken, smeared or performance-deaf renders; it says nothing about whether a render is good.
   - `research/sketches/diversity.py`: timbre and motion distance between renders, scaled so the median pair of the pool is 1.0. `--pick K` chooses the K renders most unlike each other (greedy farthest-point); `--pair A B` compares two.
   - Spectrograms, read by Claude. For a whole-take piece, `research/sketches/sections.py` measures it section by section.
4. **Send fewer, more diverse renders.** Nine similar samples tired the founder ("a bit thin, a bit trite"), and fewer, more diverse ones represent the program better. The target is about six, one per idea, picked with `diversity.py --pick`. A second roll of an idea goes in only when the roll is the question (round 3 sent both rolls to test what a reroll should do).
5. **Write the page.** `render.write_page` fills `research/sketches/page.html` with the round's data, writes `index.html` next to the audio and runs `node --check` on the page's script if node is installed. It stops the run if the script does not parse (round 2's page shipped broken, with no rows and no audio).

### The page

Open `index.html` from disk. Everything below is in `research/sketches/page.html`.

- **One transport, every render.** Click a row or press its key (0 to 9, then q to p: keys for 20 rows) to switch; playback keeps its place. Space plays and pauses, the arrows skip 5 s. Audio is normalised to -16 LUFS so renders compare at equal loudness. Renders under 60 s loop.
- **Reference row.** The first row (the founder's own sounds re-sequenced in the loop rounds, the take's own audio in the piece) has no verdict and is never shuffled or hidden.
- **Blind mode.** The "Blind" box hides names and blurbs and shuffles the other rows into "Render A", "Render B" and so on. The shuffle is saved in the browser (since `269d6ad`), so letters in notes can be decoded after a reload. Before that commit the shuffle was lost on reload, which is why round 3's letters had to be inferred. Turn blind on once, before marking anything, and do not turn it off and on again: each toggle reshuffles.
- **Verdict scale.** Per render: *no*, *close*, *would use*. Plus a tick, "couldn't make this another way", for a sound the founder could not have got from their own tools. The tick is separate from the verdict: a render can be close and still unique.
- **Notes.** One free-text box. Marks and notes are kept in the browser's local storage under `takedown-listen:<take>`.
- **Copy out.** "Copy verdict" puts text on the clipboard to paste into chat:

  ```
  Listening verdict, <take>
  Render X = Label: verdict (couldn't make this another way)
  ...

  Notes:
  <free text>
  ```

  Without blind mode the lines are `Label: verdict`. Unmarked renders read "not marked". Paste it back the same day, so the log can pair letters with names.

### After the listening

- **Log it here** the same day: what was played, each verdict as given, the notes verbatim, what Claude inferred (marked as inferred), and what changed because of it.
- **Verdicts steer the next brief.** "Would use" ideas lead the next round and, later, seed the Rust voices. "Close" ideas stay only if the notes say what is worth chasing. "No" ideas are dropped unless the notes say why. The "couldn't make this another way" tick marks what is worth building a voice for.
- **Taste is judged on musicality and rhythm, not fidelity.** Eager in the sound path, conservative in evaluation. Surprise is wanted: take it into left field.
- **STATUS and DECISIONS** get the summary and the calls; this file keeps the verdicts.

### Where things live

- The page and audio are in `research/out/sketches/<name>/` (`research/out/` is gitignored, so nothing here is in git; the paths below are on the founder's machine). Each `index.html` loads its `.wav` files by relative path, so the folder must stay together.
- Palettes: `research/sketches/palettes/` (round 1's three are in `research/sketches/sketch.py`). Page template: `research/sketches/page.html`. Page writer: `render.write_page` in `research/sketches/render.py`.

## Part 2: Verdict log

### Round 1: three palettes on the whole take (2026-11-10)

- **Played.** The founder's first take (179 s) through three palettes in `sketch.py`, rubber, crushed and struck, three dice rolls each (nine renders), plus a control: the same hit times with every hit's loudness, brightness, length and role swapped for another hit's. Page: `research/out/sketches/<take>/index.html`.
- **Verdict**, verbatim: "none of the three samples hit the mark. the crushed sounds the best tonally, but i think all three lack musicality and are not sufficiently rhythmic", with small usable sections in each. No per-render marks are recorded in the docs.
- **Changed.** The founder suggested more unconventional synthesis (aggressive filtering, wavetable, FM, west coast) and "generating a loop or palette based on the input but not strictly attempting to match it". Round 2 renders an 8-bar loop from the take instead of replaying it (`loop.py`), and the performance became material and feel rather than a score. Recorded in `DECISIONS.md`, "Round 2 of the listening test renders loops, not the whole take".

### Round 2: loops, six new palettes (2026-11-10)

- **Played.** An 8-bar loop at the performed tempo and swing (109 BPM, swing 0.21 sixteenths, A minor) with a bassline from the hum. Rendered through six palettes: westcoast, fmmetal, filterscream, voicecross, plugins, glitch, two rolls each, next to the founder's own sounds re-sequenced and round-1 crushed. Designed by Sonnet designer agents and checked by Sonnet reviewer agents. The founder heard nine samples. Page: `research/out/sketches/01-261109_1228-loop/index.html`.
- **Page problem.** The page's script did not parse (a stray `//` comment), so it showed nothing in any browser; fixed in `ff0d3f4`.
- **Verdict** (given 2026-12-12, summarised in `docs/STATUS.md`; the founder's exact words are not recorded). Per-render marks are not recorded either. About half usable and half "a bit thin, a bit trite"; too similar to each other; liked the direction; wanted fewer, more diverse samples, and left field.
- **Changed.**
  - `diversity.py` measured the sameness: timbres spread widely, motion did not, because all six shared one pattern, groove and bass.
  - Round 3 gave every idea its own sound world and its own relationship to the performance, and made roll 2 a sibling with a different arrangement.
  - Fewer samples per send; loops now wrap their tails; page writers syntax-check their script.

### Round 3: six ideas (2026-12-12)

- **Played.** 13 renders, lettered A to M in blind mode: both rolls of prepared, chirp, formula, chaos, breath and pulsar, plus round-1 crushed as the tonal reference. Measured: mean pairwise distance 2.57 against round 2's 0.86. Page: `research/out/sketches/01-261109_1228-r3/index.html`.

  | idea | roll 1 | roll 2 |
  |---|---|---|
  | prepared | as played | half-time |
  | chirp | as played, chirp ratchets | five-beat chirp train |
  | formula | as played, masks plus polymetric ghosts | double-time, coarser bits |
  | chaos | half-time | as played |
  | breath | as played | double-time |
  | pulsar | as played, rolls into notes | double-time |

- **Verdicts** (scale: no / close / would use; "(unique)" is "couldn't make this another way"):
  - Would use: Prepared 2, Formula 1, Formula 2 (unique), Breath 1, Pulsar 2 (unique).
  - Close: Crushed 1, Prepared 1, Chirp 1, Chirp 2 (unique), Chaos 2 (unique), Breath 2 (unique), Pulsar 1.
  - No: Chaos 1.
- **Notes**, verbatim, by blind letter: "C has some cool moments in its latter half. D sounds weirdly AI-generated (low bitrate-style?) but I like it's chimey/hand-percussive sound. The background pad in E is great. By H I'm starting to feel the similarities again... I'm getting tired of this beat and wish there were some more abstract sections. J is cool. K reminds me of D, and has a latter half that reminds me of the musicality of E. L is more of what I'm talking about! M is cool but a little to scattered rhythm-wise for my taste."
- **Letters, inferred.** The shuffle was not saved, so these are Claude's reading, not the founder's. Certain: I is Chaos 1 (the only "no"). Very likely: E is Breath 1 (the pad). Likely: D is Prepared 2 (chimey, hand-percussive), K is Prepared 1 (reminds him of D) and A is Formula 1. B and L are Formula 2 and Pulsar 2 in an unknown order. M is probably Chirp 2 (scattered rhythm). C, F, G, H and J are unmapped. Ask the founder if a decision hangs on one.
- **Readings.**
  - Four ideas have a "would use" roll (prepared, formula, breath, pulsar; chirp and chaos have none), and every "couldn't make this another way" tick is on a roll 2.
  - Of the five "would use" rolls, three are reinterpreted grooves (Prepared 2 half-time, Formula 2 and Pulsar 2 double-time); the other two are Formula 1 and Breath 1. This is five renders, so it is a hint and not a rule.
  - Chaos 1, the half-time roll, was the only "no"; Chaos 2 was close and unique.
  - The founder tired of one repeated beat by H, which is the sameness diversity.py could not see: motion moved least in round 3 (median 0.96 against 0.89) because every idea kept the founder's groove underneath.
  - "Codec sheen": D, probably Prepared 2, sounded "weirdly AI-generated (low bitrate-style?)". Cause not investigated. First step: look at its spectrogram for a hard lowpass, spectral holes or smeared transients, and add the finding to `measure.py` if it shows.
- **Changed (round 4).** `research/sketches/form.py` renders the whole take as a piece of about 41 bars (90 s, about two thirds abstract): each beat section with its own pattern, each hum, whistle and noise passage as an abstract section in the palette's own world. Single-palette pieces lead with the rolls the founder liked: formula, pulsar and prepared with roll 2, breath with roll 1 (its pad). One mixed piece takes beats from formula and pulsar in turn, hums from the breath pad, the whistle from prepared and the noise from chaos. Chirp and crushed (close only) are not in the round-4 command. See `DECISIONS.md`, "Round 4 renders the whole take as a piece".

### Round 4: the take as a piece (2026-12-12)

- **Played.** The founder's take as one 41-bar piece (90 s at 109 BPM, A minor): three beat sections and five abstract ones (three hums, the whistle, the noise passage), in the order he performed them. Six renders plus the reference: one piece each from breath (roll 1), formula, pulsar, prepared and chaos (roll 2), and a mix that takes each kind of section from the idea whose round 3 verdict suited it (beats from formula and pulsar in turn, hums from the breath pad, the whistle from prepared, the noise from chaos). The reference row is his own material in the same form. Page: `research/out/sketches/01-261109_1228-r4/index.html`; 256 kbps m4a copies in `samples/`.
- **What was new.** Each palette got a `render_section` for abstract sections (designed by Sonnet agents, then reviewed); beat patterns chosen for groove, not density; prepared's top end cut after the "low bitrate" note on D: on round 3's 8-bar prepared 2 loop, energy above 8 kHz falls from 10.1% to 0.1% and the centroid from 2,680 Hz to 571 Hz. That is much darker, and D's chimes were what he liked, so one blind A/B pair of that loop goes with the round: `samples/D-x.m4a` is round 3 as heard, `samples/D-y.m4a` is the same loop with the fix (key recorded here, not shown to him). Measured, not heard: every hum and whistle section follows the sung notes (melody 0.24 to 0.62, against the founder's own 0.34 to 0.43) with at most 0.2% of its energy above 8 kHz.
- **Verdicts** (marked with blind mode off, so the copy-out carries names): would use Formula, **Prepared**\*, **Mix**\*; close Breath, **Pulsar**\*; no Chaos. \* "couldn't make this another way". No verdict on the D-x/D-y pair; the prepared drums he called "awesome" in this round already carry the top-end cut, so the cut did not cost the chimes.
- **Notes**, verbatim: "Breath is solid. That melody thing happening in Formula is super cool. I wonder how "unique" such a thing is across runs though? It does some cool things in abstract sections. Pulsar's abstract is cool but its drums are meh (too thin and kitschy). Prepared's "drums" are awesome. Its abstract is serviceable. Chaos is meh, the drone is a good idea though. Mix is great. In our reference recording, the beginning is normal beatbox, then a normal-ish humming section, then an abstract beatbox, followed by an abstract humming, ending with a dense abstract mix of both." And on the whole: "Generally speaking, I think you need to widen your tonal palette. We get kitschy experimental, okay IDM, and even some indie sounds, but I would love more trap, among other things. More tuning and polish is clearly needed. I wonder at this point if we need to graduate from week 0."
- **Measured after the verdict.**
  - *Formula's melody is his own hum.* The lead plays the hummed notes, snapped to the key, through formula's bit operations. Each render is identical run to run, so a different hum gives a different melody. A reroll barely changes the abstract sections: rolls 2 and 3 are identical, and roll 1 differs from them by 2.8 dB on average, against 10 to 12 dB between palettes. It is the same dead die round 3 found in the loops.
  - *His five parts are in the evidence, and form.py merges two of them.* The normal beatbox (0.6 to 13 s) sits on the 16th grid (0.62 of hits within 25 ms) and has a clear backbeat. The abstract beatbox (44 to 111 s) does not: 0.42 to 0.46 on the grid, and its backbeat and off-beats are too alike to split. form.py calls both "beat" and imposes a groove on the abstract one.
  - *The dense ending has no pitch.* It is 165 to 177 s, which he describes as a mix of beatbox and hum, and the pitch tracker finds no voiced frame in it (median voicing probability 0.01). The hum is lost under the percussion, so the ending was rendered as noise.
- **Changed.** Pending the founder's call on the next step (see STATUS, Next).


### Session 3 gate: Formula in Rust (ready 2026-12-12)

- **Played.** Round 3's 8-bar loop (17.6 s, 109 BPM) through formula at roll 1 (as performed) and roll 2 (double-time), three ways each: the Rust voice, the Python sketch, and a control. The control is the Rust voice playing the founder's hits shuffled in role, velocity, brightness and length, times kept. Six renders, levels matched as in every round. The reference row is his own sounds re-sequenced (round 3's `mouth-kit.wav`). Page: `research/out/sketches/rust-formula/gate/index.html`.
- **Measured, not heard.** Rust and Python are the same bytes; their 16-bit files agree within 1 LSB after the first 0.2 s. The difference is at each loop restart: Python's file opens with a 13 ms DC step that Rust's has not. The controls lie 6.2 dB (roll 1) and 5.2 dB (roll 2) from the real renders by mean band difference, where rolls 1 and 2 lie 8.5 dB apart.
- **What the gate asks** (MASTER-PLAN, "The gate, re-baselined"): continue if he cannot tell Rust from Python or prefers Rust, and the control is audibly worse, with a reason per verdict. The first half is settled by construction, so the control is the question.
- **Verdicts.** Pending.

## Log entry template

```
### Round N: <short name> (YYYY-MM-DD)
- Played: what, how many, page path.
- Verdicts: no / close / would use, with ticks, as given.
- Notes: verbatim; letters inferred, marked as such.
- Changed: what the next round does differently because of it.
```
