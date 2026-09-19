---
name: humanized-chinese-prose
description: Improve Chinese narrative prose while preserving author voice, story facts, and genre conventions; use a stronger anti-AI pass only when the author explicitly asks for it.
license: MIT
allowed-tools:
  - get_current_context
  - read_chapter
  - write_chapter
metadata:
  author: StoryIDE
  version: "2.0"
  compatibility: Requires a StoryIDE project workspace and the current chapter context.
  scope: narrative-prose
  triggers:
    - 正文生成
    - 正文改写
    - 去AI味
    - 去 AI 味
    - 降AI味
    - 降 AI 味
    - 像人话
    - 像人写的
    - 自然一点
  adapted_from:
    - name: hermes-humanizer
      source: https://github.com/NousResearch/hermes-agent/tree/main/skills/creative/humanizer
      license: MIT
    - name: humanizer-zh
      source: https://github.com/op7418/Humanizer-zh
      license: reference-only
  hermes:
    requires_tools:
      - get_current_context
      - read_chapter
      - write_chapter
---

# Humanized Chinese Prose

Use this Skill for Chinese chapter prose generation and revision. It is a
writing-quality procedure, not a permission grant: the StoryIDE Tool Registry
and the active authorization mode remain the only way to write a chapter.

## Activation and strength

- For ordinary chapter drafting or revision, apply the compact prose pass below.
- If the author explicitly asks to “去 AI 味”“去AI味”“降 AI 味”“降AI味”、
  “像人话”“像人写的” or
  to review AI-writing traces, load `references/anti-ai-patterns-zh.md` and run
  the stronger pass. Diagnose patterns instead of mechanically replacing words.
- Do not apply the stronger pass to factual answers, structured story data,
  tool explanations, code, or every Agent message. It is for prose the author
  intends to keep or publish.

## Story and voice invariants

1. Read the current chapter and relevant story context before drafting. Preserve
   the author's premise, point of view, tense, genre, named facts, chronology,
   world rules, and deliberate stylistic choices.
2. Treat an author instruction or supplied writing sample as the strongest
   style signal. If a character has a dialect, repeated phrase, unusual rhythm,
   or intentional punctuation, preserve it unless the author asks to change it.
3. Change how the text says something, not what happened. Do not invent facts,
   motivations, relationships, clues, themes, or consequences to make prose
   feel more “human”. Never optimize for an AI detector or claim that a score
   proves human authorship.

## Compact prose pass

- Prefer concrete nouns, active verbs, physical behavior, sensory evidence, and
  scene-specific cause and effect over abstract emotion labels or summaries.
- Let emotion appear through choice, hesitation, contradiction, omission, and
  consequence. Keep sentence lengths and paragraph shapes varied, but do not
  add artificial fragments or slang just to look less polished.
- Remove empty intensifiers, interchangeable metaphors, stacked four-character
  phrases, repetitive transitions, symmetrical beats, and dialogue that tells
  characters what they already know.
- Do not append a moral, theme, explanation, generic uplift, or “perfect”
  cliffhanger after the scene has already shown its point. Keep the ending
  grounded in an action, image, decision, or unresolved consequence.
- Make the smallest useful revision when editing. Keep good lines, purposeful
  repetition, genre language, and the author's distinctive rough edges.

## Strong anti-AI pass

1. Read the text, chapter context, and any voice sample. Mark only patterns that
   make this passage less specific or less like the intended narrator.
2. Load `references/anti-ai-patterns-zh.md` and use it as a diagnostic guide.
   It covers inflated significance, promotional language, vague attribution,
   empty signposting, negative parallelism, forced three-part lists, synonym
   cycling, explanatory metaphors, generic conclusions, teacherly Q&A, and
   rhythm problems.
3. Rewrite locally and preserve names, numbers, negations, quotations, setting
   facts, character intent, and the requested tone. A pattern is not wrong just
   because a keyword appears; judge its use in context.
4. Read the result aloud mentally. Check that details belong to this scene,
   characters still sound different, actions have consequences, and no process
   commentary or model disclaimer leaked into the chapter. Stop when another
   pass would only make the prose more generic.

Do not force a four-layer scorecard or expose an internal critique unless the
author asks for an editing report. Return the requested prose by default.

## Canonical write

Before a canonical write, perform a fresh `read_chapter` in the current turn,
produce complete Markdown for `write_chapter` with the current revision, and
let the normal authorization and Story Commit flow decide whether it is saved.
The Skill never creates a draft-candidate queue, adds a review gate, or bypasses
tool approval.
