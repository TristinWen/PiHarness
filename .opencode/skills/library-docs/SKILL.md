---
name: library-docs
description: Retrieve current primary documentation for third-party libraries and APIs with bounded web search and fetch before implementing version-sensitive code.
compatibility: opencode
---

# Current library documentation

Use this when implementation depends on a third-party API, option, version, or behavior that may have changed.

1. Inspect the repository's lockfile, manifest, imports, and installed version first.
2. Search for the exact library, version, symbol, and question. Prefer the official documentation, upstream repository, release notes, or primary specification.
3. Fetch only the most relevant one to three pages. Search snippets are discovery evidence, not complete documentation.
4. Extract only the signature, constraints, and example needed for the current change. Do not paste entire pages into the conversation.
5. Reconcile documentation with the installed version and existing repository conventions.
6. Implement the smallest compatible change and validate it locally.

If official documentation is unavailable, clearly identify the fallback source and lower confidence.
