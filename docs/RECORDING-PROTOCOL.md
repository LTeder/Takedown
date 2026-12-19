# Recording protocol

How to record takes that test Takedown. 48 kHz, 24-bit, mono. Store raw files under `research/data/golden/` (gitignored).

## Five short takes on a second mic (next)

No threshold (onsets, roles, sections, tempo) is tuned again until these exist: everything so far was read off the laptop mic in one room.

- Five takes of 30 to 60 s each, on a mic other than the laptop's (a USB or interface mic), in the usual room. Start each with two seconds of room tone.
- One each: a steady beatbox groove; hummed phrases; beatbox and hum mixed; abstract mouth sounds (clicks, pops, throat); breath and noise.
- Save them as `research/data/golden/second-mic-1.wav` to `second-mic-5.wav` (48 kHz, 24-bit, mono), or record them with the workbench's Record button, which saves to `research/data/takes/`; the workbench lists both folders.

## The second take (recorded)

Every threshold in the sketches and the Rust lens was read off one 179 s take. A second take tests them before anything else is tuned.

- About 5 minutes on the same laptop mic, in an ordinary room. Start with two seconds of room tone.
- Mix the mouth sounds on purpose, in your own order: normal beatbox, hums, a whistle, abstract beatbox, abstract hums, a dense mix of beatbox and hum, a passage of noise and breath.
- Include one throat-bass passage, and record a short groove three times at different input levels (normal, about 10 dB quieter, about 20 dB quieter).

Nothing needs annotating unless a decision hangs on it.

## The golden set (when convenient)

For CC0 reference recordings scored against the analyser. Record every item twice: on the laptop mic and on a USB or interface mic; in a quiet room and with a fan or HVAC running. Keep a metronome click on a separate track for the timed items. About 20 minutes of audio.

1. **Range calibration.** Slide from your lowest comfortable note to your highest and back, on "ah" and closed-mouth.
2. **Sustained tones.** Five seconds each on /a e i o u/ and closed-mouth hum, at low, middle and high pitch; one with deliberate vibrato and one straight.
3. **Phrases.** Four short phrases, each hummed, sung on "ah" and scatted ("da", "doo", "ba"), with same-pitch re-articulation ("da-da-da" on one note) and at least one scoop into a note.
4. **Beatbox hits, isolated.** Twenty each of kick, snare, closed hat and open hat, plus ten each of any other sound you use (rim, clap, "pf", "ts" variants). Half a second between hits.
5. **Beatbox grooves.** Four bars each at 90 and 120 BPM against the click: straight, swung, with fills, and "embarrassing" (as loose as you actually perform).
6. **Noise and breath.** A breathy phrase, a whispered phrase, three whooshes or risers of different lengths, some hiss and fricative textures.

Annotate only what a decision needs: onsets of items 4 and 5 against the click (Reaper or Sonic Visualiser), f0 of items 2 and 3 (Tony or Sonic Visualiser), hit labels for item 4 from the file names. Publish later as a Zenodo release with a CC0 statement.

## Levels

Set the gain so nothing clips; you do not need to tune it for the analyser. Onsets are found relative to the take's own noise floor, so gain does not change which are picked, and a room-tone lead-in is fine. A hit must peak about 25 dB above the room floor to be picked by default; the founder's hits sit 30 to 46 dB above it, and a louder fan makes softer hits more likely to be missed.
