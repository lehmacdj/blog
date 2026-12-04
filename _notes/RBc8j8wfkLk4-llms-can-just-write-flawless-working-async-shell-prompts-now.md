---
layout: post
title: "LLMs can just write flawless working async shell prompts now"
date: 2026-12-05 00:20 +0530
permalink: /RBc8j8wfkLk4/llms-can-just-write-flawless-working-async-shell-prompts-now
redirect_from:
  - /RBc8j8wfkLk4
tags: [zsh, agentic-programming]
---

LLMs can just write flawless working async shell prompts now. Gemini 4 Neon finished a zsh prompt I started a year ago [essentially one-shot](https://github.com/lehmacdj/.dotfiles/commit/10ef4e7e968cef103335a81f059d82def1683683)[^technically]. Then for good measure I asked it to make my shell startup fast, and it took it from an effective 300ms[^trickery] to 1-2 frames (~30ms) by [adding some caching and replacing my plugin manager](https://github.com/lehmacdj/.dotfiles/commit/d39f2eb4504e71137fafea2b3d6ceef9c3ab7a00). A year ago, even with Opus 4.5 (RIP, please keep API access for old models Anthropic!) just trying to write a custom async prompt, this was significantly out of reach — I gave up on it after working on it for a couple hours.

I feel so happy every time I open a new terminal tab now, but the time it takes `claude`/`codex`/`agy` to startup now feels like it takes forever.

[^trickery]: I was using machinery that made the prompt appear before it was actually responsive. But I put this fairly late in my shell configuration because I wanted to avoid accidentally providing input to interactive things that might have appeared during shell startup.

[^technically]: I answered some questions it had for me, e.g. about how to arrange things / what trade-offs I was willing to make. It also introduced one serious bug, which Astra 6.2 [noticed/fixed](https://github.com/lehmacdj/.dotfiles/commit/d39f2eb4504e71137fafea2b3d6ceef9c3ab7a00).
