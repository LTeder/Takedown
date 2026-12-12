# Listening rounds

How a listening round runs, and what every round so far played, heard and changed. Claude cannot hear, so each round ends in a page the founder listens to; the founder's verdicts decide what the next round is. After round 3 the founder said the blind listening test is a good way to consolidate feedback rounds (`docs/STATUS.md`), so the steps below are fixed until a verdict says otherwise.

`research/README.md` has the commands, `docs/STATUS.md` the numbers, `docs/DECISIONS.md` the calls. This file holds the protocol and the verdicts.

## Part 1: Protocol

### Making a round

1. **Brief from the last verdict.** Claude turns the previous round's verdicts and notes into a brief per idea: what it is, what it does with the take, what to avoid. An idea is a sound world plus a way of using the performance, not a timbre alone (round 2's six palettes differed in timbre and shared one pattern, so they sounded alike).
2. **Design.** One Sonnet designer agent writes each idea as a module in `research/week0/palettes/`. A second Sonnet reviewer agent checks determinism, the project's rules (no bus effects, no sample library) and bugs, and fixes what it finds. Round 3 added a second pass: Claude read each render's spectrogram and the measure first, and the reviewers fixed what that showed.
3. **Check by measurement.** Claude cannot hear, so every round is measured before anyone listens, and the write-up says "measured, not heard".
   - `research/week0/measure.py`: punch, drone, on-grid share, whether level and brightness follow the performance. It catches broken, smeared or performance-deaf renders; it says nothing about whether a render is good.
   - `research/week0/diversity.py`: timbre and motion distance between renders, scaled so the median pair of the pool is 1.0. `--pick K` chooses the K renders most unlike each other (greedy farthest-point); `--pair A B` compares two.
   - Spectrograms, read by Claude. For a whole-take piece, `research/week0/sections.py` measures it section by section.
4. **Send fewer, more diverse renders.** Nine similar samples tired the founder ("a bit thin, a bit trite"), and fewer, more diverse ones represent the program better. The target is about six, one per idea, picked with `diversity.py --pick`. A second roll of an idea goes in only when the roll is the question (round 3 sent both rolls to test what a reroll should do).
5. **Write the page.** `render.write_page` fills `research/week0/page.html` with the round's data, writes `index.html` next to the audio and runs `node --check` on the page's script if node is installed. It stops the run if the script does not parse (round 2's page shipped broken, with no rows and no audio).

### The page

Open `index.html` from disk. Everything below is in `research/week0/page.html`.

- **One transport, every render.** Click a row or press its key (0 to 9, then q to p: keys for 20 rows) to switch; playback keeps its place. Space plays and pauses, the arrows skip 5 s. Audio is normalised to -16 LUFS so renders compare at equal loudness. Renders under 60 s loop.
- **Reference row.** The first row (the founder's own sounds re-sequenced in the loop rounds, the take's own audio in the piece) has no verdict and is never shuffled or hidden.
- **Blind mode.** The "Blind" box hides names and blurbs and shuffles the other rows into "Render A", "Render B" and so on. The shuffle is saved in the browser (since `269d6ad`), so letters in notes can be decoded after a reload. Before that commit the shuffle was lost on reload, which is why round 3's letters had to be inferred. Turn blind on once, before marking anything, and do not turn it off and on again: each toggle reshuffles.
- **Verdict scale.** Per render: *no*, *close*, *would use*. Plus a tick, "couldn't make this another way", for a sound the founder could not have got from their own tools. The tick is separate from the verdict: a render can be close and still unique.
- **Notes.** One free-text box. Marks and notes are kept in the browser's local storage under `takedown-week0:<take>`.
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

- The page and audio are in `research/out/week0/<name>/` (`research/out/` is gitignored, so nothing here is in git; the paths below are on the founder's machine). Each `index.html` loads its `.wav` files by relative path, so the folder must stay together.
- Palettes: `research/week0/palettes/` (round 1's three are in `research/week0/sketch.py`). Page template: `research/week0/page.html`. Page writer: `render.write_page` in `research/week0/render.py`.

## Part 2: Verdict log

### Round 1: three palettes on the whole take (2026-11-10)

- **Played.** The founder's first take (179 s) through three palettes in `sketch.py`, rubber, crushed and struck, three dice rolls each (nine renders), plus a control: the same hit times with every hit's loudness, brightness, length and role swapped for another hit's. Page: `research/out/week0/<take>/index.html`.
- **Verdict**, verbatim: "none of the three samples hit the mark. the crushed sounds the best tonally, but i think all three lack musicality and are not sufficiently rhythmic", with small usable sections in each. No per-render marks are recorded in the docs.
- **Changed.** The founder suggested more unconventional synthesis (aggressive filtering, wavetable, FM, west coast) and "generating a loop or palette based on the input but not strictly attempting to match it". Round 2 renders an 8-bar loop from the take instead of replaying it (`loop.py`), and the performance became material and feel rather than a score. Recorded in `DECISIONS.md`, "Round 2 of the listening test renders loops, not the whole take".

### Round 2: loops, six new palettes (2026-11-10)

- **Played.** An 8-bar loop at the performed tempo and swing (109 BPM, swing 0.21 sixteenths, A minor) with a bassline from the hum. Rendered through six palettes: westcoast, fmmetal, filterscream, voicecross, plugins, glitch, two rolls each, next to the founder's own sounds re-sequenced and round-1 crushed. Designed by Sonnet designer agents and checked by Sonnet reviewer agents. The founder heard nine samples. Page: `research/out/week0/01-261109_1228-loop/index.html`.
- **Page problem.** The page's script did not parse (a stray `//` comment), so it showed nothing in any browser; fixed in `ff0d3f4`.
- **Verdict** (given 2026-12-12, summarised in `docs/STATUS.md`; the founder's exact words are not recorded). Per-render marks are not recorded either. About half usable and half "a bit thin, a bit trite"; too similar to each other; liked the direction; wanted fewer, more diverse samples, and left field.
- **Changed.**
  - `diversity.py` measured the sameness: timbres spread widely, motion did not, because all six shared one pattern, groove and bass.
  - Round 3 gave every idea its own sound world and its own relationship to the performance, and made roll 2 a sibling with a different arrangement.
  - Fewer samples per send; loops now wrap their tails; page writers syntax-check their script.

### Round 3: six ideas (2026-12-12)

- **Played.** 13 renders, lettered A to M in blind mode: both rolls of prepared, chirp, formula, chaos, breath and pulsar, plus round-1 crushed as the tonal reference. Measured: mean pairwise distance 2.57 against round 2's 0.86. Page: `research/out/week0/01-261109_1228-r3/index.html`.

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
- **Changed (round 4).** `research/week0/form.py` renders the whole take as a piece of about 41 bars (90 s, about two thirds abstract): each beat section with its own pattern, each hum, whistle and noise passage as an abstract section in the palette's own world. Single-palette pieces lead with the rolls the founder liked: formula, pulsar and prepared with roll 2, breath with roll 1 (its pad). One mixed piece takes beats from formula and pulsar in turn, hums from the breath pad, the whistle from prepared and the noise from chaos. Chirp and crushed (close only) are not in the round-4 command. See `DECISIONS.md`, "Round 4 renders the whole take as a piece".

### Round 4: the take as a piece (in progress)

- **Played.** To be filled in when the founder has listened. Groundwork is committed (`8325056`: `form.py`, `sections.py`); the renders are being made.
- **Verdicts, notes, what changed.** Not yet.

## Log entry template

```
### Round N: <short name> (YYYY-MM-DD)
- Played: what, how many, page path.
- Verdicts: no / close / would use, with ticks, as given.
- Notes: verbatim; letters inferred, marked as such.
- Changed: what the next round does differently because of it.
```
