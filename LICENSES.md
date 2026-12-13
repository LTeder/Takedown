# Licence register

Takedown is GPL-3.0-or-later. Every third-party component, model weight set and dataset that touches the shipped binary or trained models gets a row here before it is used. Training data: prefer models trained on clean, redistributable data and record their provenance here; pretrained checkpoints are allowed when the founder judges them fine.

| Component | Licence | How used | Provenance / notes |
|---|---|---|---|
| Takedown source | GPL-3.0-or-later | Everything in this repo | |
| Surge XT (surge-synthesizer/surge) | GPL-3.0-only | **Reference and research oracle only.** No code copied, nothing linked | Copying would pin the project to GPL-3.0-only |
| Mutable Instruments eurorack DSP (pichenettes/eurorack, STM32 projects) | MIT | Planned: algorithms ported to Rust for bodies and resonators | Do not use the "Mutable Instruments" name on derivatives |
| mi-plaits-dsp (sourcebox/mi-plaits-dsp-rs) | MIT | Planned: git-pinned dependency for Plaits engines | Not on crates.io; pin to a commit |
| serde, serde_json (serde-rs) | MIT OR Apache-2.0 | `core` persistence; serde_json with `float_roundtrip` | crates.io |
| blake3 (BLAKE3 team) | CC0-1.0 OR Apache-2.0 (OR Apache-2.0 WITH LLVM-exception) | Take ids, keys, content hashes, seed derivation | crates.io |
| proptest | MIT OR Apache-2.0 | Tests only (dev-dependency; `render` testkit feature) | Not in shipped binaries |
| realfft, rustfft (HEnquist, ejmahler) | MIT; MIT OR Apache-2.0 | `evidence` FFTs (YIN, spectra, cepstrum); `lens` FFTs (low-band level, high-band ratio) | crates.io |
| Standard MIDI File reader and writer (`crates/midi`) | GPL-3.0-or-later (ours) | MPE `.mid` export and import | Hand-written from the public SMF and MPE specifications; no MIDI crate |
| hound (ruuda) | Apache-2.0 | `cli` WAV reading; the `lens` crate's `loop` example (dev-dependency) | crates.io |
| Transitive crates.io dependencies (rustfft, num-complex, num-traits, primal-check, strength_reduce, transpose, rand, getrandom and others) | MIT, Apache-2.0 or both; CC0-1.0 or MIT-0 (constant_time_eq); Unlicense OR MIT (memchr); (MIT OR Apache-2.0) AND Unicode-3.0 (unicode-ident); r-efi lists LGPL-2.1-or-later as a third option | Pulled in by the rows above | Checked with `cargo metadata --offline` on 2026-12-12: every crate offers a permissive option. Some are Windows-only or build-only (proc-macro crates). Recheck when adding a dependency |
| numpy, scipy (NumPy and SciPy developers) | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 (numpy, from its metadata); BSD 3-clause (scipy) | `research/` only: array maths, filters and resampling in sketches and evaluation | Python, never linked into Takedown. Versions pinned in `research/uv.lock` |
| matplotlib | Matplotlib licence (PSF-based) | `research/` only: plots and spectrograms for reading renders | Python, never linked into Takedown |
| mir_eval | MIT | `research/eval`: onset and pitch scoring (pinned 0.8.2) | Python, never linked into Takedown |
| Python transitive dependencies in `research/uv.lock` (contourpy, cycler, decorator, fonttools, kiwisolver, packaging, pillow, pyparsing, python-dateutil, tzdata) | BSD-3-Clause, BSD-2-Clause, MIT, MIT-CMU, Apache-2.0 (packaging is Apache-2.0 OR BSD-2-Clause) | Pulled in by matplotlib, numba, mir_eval and scipy | Read from the installed `.dist-info` metadata on 2026-12-12 |
| pedalboard (spotify/pedalboard) | GPL-3.0 | `research/sketches` only: time-stretches the take's audio to fit a piece's abstract sections (`form.py`) | Python, never linked into Takedown |
| numba, llvmlite (numba/numba) | BSD-2-Clause; Apache-2.0 WITH LLVM-exception | `research/sketches` only: compiles per-sample feedback loops in sketches | Python, never linked into Takedown |
| Pretrained model checkpoints (SwiftF0, PESTO, CREPE, ...) | Varies (code MIT/LGPL; weights trained on mixed-licence data) | Evaluation and comparison in `research/`; shipping decided per model with provenance recorded here | None in use as of 2026-12-12: no `models/` directory, and nothing under `research/` imports a model runtime. Policy: prefer clean sets, retrain where cheap |

## Datasets

| Dataset | Licence | Use |
|---|---|---|
| Founder golden set | CC0 (founder's own recordings) | Eval and training |
| VocalSet | CC BY 4.0 | Eval and training |
| Vocadito | CC BY 4.0 (Zenodo; mirdata lists BY-NC-SA, Zenodo is authoritative) | Eval and training |
| AVP (amateur vocal percussion) | CC BY 4.0 | Eval and training |
| NSynth | CC BY 4.0 | Training |
| PTDB-TUG | ODbL / DbCL | Training, with attribution |
| MIR-1K, MedleyDB-Pitch, MDB-stem-synth | None / NC | Local evaluation only |