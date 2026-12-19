# Third-party notices

NeuGI MotherShip — *a proof-carrying mothership powered by SubQ Savant + Snap reflex*
## Django (hybrid corpus body, not distributed in this repo)

The hybrid and hybrid-hard proof corpora were built locally from a copy of
the Django web framework at commit
`f608b2407eb85b6874ba1b80c7fd4967bfef8164`
(https://github.com/django/django). The corpus itself is git-ignored and is
not distributed in this repository; `build_hybrid.py` /
`build_hard_hybrid.py` rebuild it from upstream, and
`results/SOURCE-HYBRID.md` records the source, commit and per-file hashes.
Short verbatim excerpts may appear inside recorded model responses and
citation evidence under `results/`.

Django is Copyright (c) Django Software Foundation and individual
contributors, licensed under the BSD 3-Clause License:

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice,
   this list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright
   notice, this list of conditions and the following disclaimer in the
   documentation and/or other materials provided with the distribution.
3. Neither the name of the Django Software Foundation nor the names of its
   contributors may be used to endorse or promote products derived from
   this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE
LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
POSSIBILITY OF SUCH DAMAGE.

## Whisper tiny and whisper.cpp (voice pack, not in this repo)

The optional SWARAI ASR Nano voice pack is NeuGI packaging of
Whisper tiny weights by OpenAI, ggml conversion via
whisper.cpp. NeuGI did not train those ASR weights. The model
is not distributed in this repository and is never downloaded
silently; it is fetched only by the explicit
`download-swarai-asr-nano` command described in the README.
Whisper (OpenAI) and whisper.cpp (Georgi Gerganov) are each
licensed under the MIT License; see their upstream
repositories for the full licence text.

## This project

NeuGI MotherShip itself is MIT licensed; see `LICENSE`.
