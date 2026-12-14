# Third-party software, models and data

Familiar is MIT licensed (see `LICENSE`). It stands on the work below, and we are grateful to everyone who made it.

Only Familiar's own code and the built panel are in `familiar.zip`. Everything else on this page is downloaded by first-run setup on the player's Deck, from its original source, at a pinned version checked by SHA-256. It keeps its own license.

## Voice: Piper and the Lessac voice

| Part | License | Source |
|---|---|---|
| [Piper](https://github.com/rhasspy/piper) 1.2.0, the text to speech engine | MIT | GitHub release `2023.11.14-2` |
| [eSpeak NG](https://github.com/espeak-ng/espeak-ng), bundled in the Piper release, turns text into phonemes | GPL-3.0 | inside the Piper release |
| [ONNX Runtime](https://onnxruntime.ai) 1.14.1, bundled in the Piper release | MIT | inside the Piper release |
| The `en_US-lessac-medium` voice from [piper-voices](https://huggingface.co/rhasspy/piper-voices) | Trained on the Lessac data below | Hugging Face, commit `8906ee3` |

**Familiar's voice** is the Lessac voice, a Piper model trained on audiobook recordings by **Catherine Byers** (also known as Bobbie Byers), released by **Lessac Technologies, Inc.** through the [Centre for Speech Technology Research at the University of Edinburgh](https://www.cstr.ed.ac.uk/projects/blizzard/2013/lessac_blizzard2013/) for the Blizzard Challenge 2013. (That Blizzard is a speech synthesis challenge, not the game company.) Thank you to her, to Lessac Technologies and to CSTR.

The recordings are licensed **for non-commercial use only**. Familiar is free, makes no money and is not sold, and we use the voice on that basis. If you build on Familiar for anything commercial, swap in a voice with commercial terms, such as `en_US-ljspeech-medium` or `en_US-kristin-medium` (both trained on public domain recordings): change the voice URLs and checksums in `decky-plugin/setup_env.py`.

## Hold to talk: Whisper

| Part | License |
|---|---|
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper) 1.2.1 | MIT |
| The [Whisper](https://github.com/openai/whisper) `base.en` model by OpenAI, converted by [Systran](https://huggingface.co/Systran/faster-whisper-base.en) (commit `3d3d5de`) | MIT |
| [CTranslate2](https://opennmt.net/CTranslate2) 4.9.3 | MIT |
| [PyAV](https://github.com/PyAV-Org/PyAV) 19.1.0, which bundles [FFmpeg](https://ffmpeg.org) libraries | BSD-3-Clause; FFmpeg under LGPL-2.1 or later |
| [ONNX Runtime](https://onnxruntime.ai) 1.32.0 | MIT |
| [Hugging Face Hub](https://github.com/huggingface/huggingface_hub) 2.7.0, [tokenizers](https://github.com/huggingface/tokenizers) 0.23.3, [hf-xet](https://github.com/huggingface/xet-core) 1.8.2 | Apache-2.0 |
| [FlatBuffers](https://github.com/google/flatbuffers) 26.12.11 | Apache-2.0 |
| [protobuf](https://github.com/protocolbuffers/protobuf) 7.37.0 | BSD-3-Clause |
| [click](https://github.com/pallets/click) 8.5.1, [fsspec](https://github.com/fsspec/filesystem_spec) 2026.9.0 | BSD-3-Clause |
| [filelock](https://github.com/tox-dev/filelock) 4.5.3, [PyYAML](https://pyyaml.org) 6.0.4 | MIT |
| [packaging](https://github.com/pypa/packaging) 26.4 | Apache-2.0 or BSD-2-Clause |
| [tqdm](https://github.com/tqdm/tqdm) 4.70.1 | MPL-2.0 and MIT |

## The watcher's Python libraries

| Part | License |
|---|---|
| [Anthropic Python SDK](https://github.com/anthropics/anthropic-sdk-python) 2.20.0 | Apache-2.0 |
| [NumPy](https://numpy.org) 2.5.5 | BSD-3-Clause (with bundled parts under 0BSD, MIT, Zlib and CC0-1.0) |
| [Pillow](https://python-pillow.org) 13.0.0 | MIT-CMU |
| [Pydantic](https://github.com/pydantic/pydantic) 2.14.4 and pydantic-core 2.50.5, [jiter](https://github.com/pydantic/jiter) 0.19.0, [typing-inspection](https://github.com/pydantic/typing-inspection) 0.4.5, [annotated-types](https://github.com/annotated-types/annotated-types) 0.8.0 | MIT |
| [httpx2](https://github.com/pydantic/httpx2) and httpcore2 2.18.1, [idna](https://github.com/kjd/idna) 3.22 | BSD-3-Clause |
| [anyio](https://github.com/agronholm/anyio) 4.16.0, [h11](https://github.com/python-hyper/h11) 0.16.0, [truststore](https://github.com/sethmlarson/truststore) 0.10.5, [docstring-parser](https://github.com/rr-/docstring_parser) 0.18.0 | MIT |
| [sniffio](https://github.com/python-trio/sniffio) 1.3.1 | Apache-2.0 or MIT |
| [OpenTelemetry API](https://github.com/open-telemetry/opentelemetry-python) 1.46.1 | Apache-2.0 |
| [typing_extensions](https://github.com/python/typing_extensions) 4.16.0 | PSF-2.0 |

## The panel

| Part | License |
|---|---|
| [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader), which runs the plugin | GPL-2.0 (not shipped with Familiar) |
| [@decky/api](https://github.com/SteamDeckHomebrew/decky-frontend-lib) 1.2.0 and [@decky/ui](https://github.com/SteamDeckHomebrew/decky-frontend-lib) 4.16.5 | LGPL-2.1 |
| [qrcode-generator](https://github.com/kazuhikoarase/qrcode-generator) 2.0.4, for the phone pages | MIT |

## Fonts and names

- The brand fonts [IM Fell English](https://fonts.google.com/specimen/IM+Fell+English) and [Inter](https://rsms.me/inter/) are under the SIL Open Font License; neither is shipped in the plugin.
- Diablo is a trademark of Blizzard Entertainment. Steam and Steam Deck are trademarks of Valve Corporation. Claude is a trademark of Anthropic. Familiar is not affiliated with or endorsed by any of them.
