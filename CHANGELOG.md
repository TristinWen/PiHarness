# Changelog

## Unreleased

- Shared Pi session storage across Pi Web, local CLI and OpenAI CLI in `.local/sessions/`. Desktop history stays workspace-scoped. Existing installations may need to copy older sessions manually; see the README.

- Reduced warm launch and chat preparation overhead, adapted prompt batches to VRAM pressure and tracked minimum free VRAM.

- Added English controls, localized guides, per-model settings, hardware charts and session management.
- Added named libraries, incremental indexing, Word and Excel text extraction, optional OCR, vector expansion, streamed answers and source previews.
- Added measured memory headroom, repeated benchmarks, verified restarts, configuration migration and portable desktop preferences.
- Added Windows tests, reproducible launcher builds and tag-based releases.

## v0.1.0

First Windows launcher release with the Chinese control center, local model selection, knowledge search and benchmarks.
