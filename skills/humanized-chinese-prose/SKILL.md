---
name: humanized-chinese-prose
description: 默认起草或改稿中文正文，或作者指出 AI 味、节奏过均、描写太工整时使用；保留作者声音，不改事实。
license: MIT
allowed-tools:
  - get_current_context
  - read_chapter
  - write_chapter
metadata:
  author: Yanxu Story
  version: "3.1"
  compatibility: Requires a StoryIDE project workspace and the current chapter context.
  scope: narrative-prose
  triggers:
    - 正文生成
    - 正文改写
    - 润色
    - 改稿
    - 去AI味
    - 去 AI 味
    - 降AI味
    - 降 AI 味
    - 像人话
    - 像人写的
    - 自然一点
  adapted_from:
    - name: oh-story-claudecode
      source: https://github.com/zenstory-ai/oh-story-claudecode
      license: MIT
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
---

# 中文正文的自然写法

Use this Skill whenever you write or revise Chinese chapter or short-story prose. It is a
writing-quality procedure, not a permission grant: the StoryIDE Tool Registry
and the active authorization mode remain the only way to write a chapter.

## Activation: default, not a cleanup

- **默认**起草和改稿时，就用下面的日常写作流程，并把
  `references/anti-ai-patterns-zh.md` 带在手边。Read it before drafting;
  its problems are cheaper to avoid than to strip out afterward. Run its
  checks again before delivery. A question that neither writes nor edits prose
  does not need this layer.
- This default is not a cleanup applied only when the author complains.
  When the author explicitly asks for “去 AI 味”“去AI味”“降 AI 味”“降AI味”、
  “像人话”“像人写的”“自然一点”, or an AI-writing review, bring the same
  reference to the front as a focused diagnostic and revise what it finds.
  There is no second set of rules to load later.
- It applies to prose the author intends to keep or publish. Keep it off
  factual answers, structured story data, tool explanations, code, and every
  Agent message; inside dialogue, judge the words by what this character would
  actually say. A project-installed copy of this Skill can override the built-in
  one for that book. There is no separate deslop Skill: when the author points
  to AI-flavored prose, diagnosis is a deeper use of this same reference, not a
  second rulebook. If the author only asks to see where the AI flavor is, point
  out passages and reasons instead of rewriting the passage unasked.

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

## 日常写作 pass

- Write the scene as this narrator would tell it: concrete nouns, active verbs,
  physical behavior, sensory evidence, and scene-specific cause and effect
  instead of abstract emotion labels or summary. Where the viewpoint allows a
  plain observation that leads nowhere, it may stay; not every cup or silence
  must become a clue.
- Let emotion appear through choice, hesitation, contradiction, omission, and
  consequence. Keep sentence lengths and paragraph shapes varied, but do not
  add artificial fragments or slang just to look less polished. Varied does not
  mean every paragraph gets the same short punch line.
- Cut what does no work: empty intensifiers, interchangeable metaphors, stacked
  four-character phrases, repetitive transitions, symmetrical beats. Also check
  the larger shape: scene weight spread evenly across outline beats, every
  detail earning its place immediately, every exchange delivering complete
  information. Not every scene must have equal length or do the same amount of
  plot work.
- Emotionally clean, evenly clever dialogue is a warning sign. People evade the
  question, repeat themselves, answer late, or say the wrong thing for their
  own reasons. Keep characters’ minds off-limits unless the viewpoint and
  situation make them readable. Do not explain a gesture twice or have everyone
  speak the author's summary.
- 口语是盐：dialogue and narration can carry a little ordinary speech when the
  voice already permits it. One “说起来”, or “实际上”, an occasional hedge such
  as “多数情况下” or “或许” can let a thought breathe. Add them for the
  character, not by the paragraph as a quota. A narrator may also ask a question
  now and then, or leave a judgment slightly open, when a real person in that
  position would; do not turn every statement into a rhetorical question.
  Preserve the author's deliberate roughness instead of polishing it away.
- Do not append a moral, theme, explanation, generic uplift, or “perfect”
  cliffhanger after the scene has already shown its point. Keep the ending
  grounded in an action, image, decision, or unresolved consequence. The
  narrator may notice something without being obliged to make it mean more.
- Make the smallest useful revision when editing. Keep good lines, purposeful
  repetition, genre language, and the author's distinctive rough edges. Do not
  let the anti-AI pass flatten everyone into the same wry, terse narrator —
  that would be another template.

## Focused pass when the author asks for 去 AI 味

1. Read the text, chapter context, and any voice sample. Load
   `references/anti-ai-patterns-zh.md`; mark only patterns that make this
   passage less specific or less like the intended narrator. The reference
   covers inflated significance, promotional language, vague attribution,
   empty signposting, negative parallelism, forced three-part lists, synonym
   cycling, explanatory metaphors, generic conclusions, teacherly Q&A, rhythm
   problems, evenly distributed scene information, and too-tidy characters.
2. Rewrite locally and preserve names, numbers, negations, quotations, setting
   facts, character intent, and the requested tone. A pattern is not wrong just
   because a keyword appears; judge its use in context. Don't run a word
   replacement pass and call that humanizing.
3. Read the result aloud mentally. Check that details belong to this scene,
   characters still sound different, actions have consequences, and no process
   commentary or model disclaimer leaked into the chapter. Stop when another
   pass would only make the prose more generic.
4. If the author only asked to *see* where the AI flavor is, point out passages
   and reasons instead of rewriting without being asked. Default to returning
   revised prose, not a banned-word hit count or a four-layer scorecard, unless
   the author wants an editing report.

## Canonical write

Before a canonical write, perform a fresh `read_chapter` in the current turn,
produce complete Markdown for `write_chapter` with the current revision, and
let the normal authorization and Story Commit flow decide whether it is saved.
The Skill never creates a draft-candidate queue, adds a review gate, or bypasses
tool approval.
