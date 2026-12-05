# Humanise rules (CVs, cover letters, LinkedIn messages)

Base style guide (still applies): ai-job-search/.claude/skills/job-application-assistant/03-writing-style.md
These rules target the patterns that make text read as machine-written. Goal: it should read like the candidate
wrote it himself on a good day: specific, a little plain, uneven in rhythm, not polished to a shine.

## Hard bans (lint fails)
- Em/en dashes used as punctuation (`—`, `–`, ` - ` between clauses, `&mdash;`, `&ndash;`). Hyphens inside words/ranges are fine.
- Words/phrases: delve, leverage(d), utilise/utilize (use "use"), spearhead(ed), seamless(ly), robust, synergy,
  cutting-edge, game-changer, holistic, tapestry, landscape (figurative), realm, embark, foster, pivotal,
  meticulous(ly), testament to, navigate (figurative), elevate, empower, unlock, harness, streamline(d) (max 1),
  "proven track record", "passionate about", "I am excited to", "I am writing to apply", "I am writing to express",
  "align(s) perfectly", "a perfect fit", "hit the ground running", "fast-paced environment", "in today's",
  "dynamic", "thrilled", "eager to", "I believe I would", "which is exactly", "the exact work",
  "not only ... but also", "bridging the gap".
- Rule-of-three adjective/noun lists more than once per document ("clear, scalable and reliable").
- Exclamation marks in CVs/cover letters.

## Soft checks (lint warns, writer must fix or justify)
- Sentence > 35 words.
- Paragraph that contains more than 3 numbers/metrics. Spread metrics; one or two per paragraph lands harder.
- Low burstiness: in a cover letter, sentence lengths should vary (some < 10 words). Warn if stdev of sentence
  length < 5 words or no sentence under 10 words.
- Same sentence opening used 3+ times (e.g. "I ...", "At ...").
- Cover letter paragraph starting with "In my role as" / "With my" / "As a".
- Bullets that all follow the identical "Bold Label: verb ... metric" shape. Vary at least a third of them.
- Adverb stacks: 2+ "-ly" adverbs in one sentence.

## How to write it instead
- Open with the actual reason/hook (a concrete detail about the role or team), not "I am writing to apply".
- Plain verbs: built, ran, fixed, wrote, cut, moved, found, set up, owned.
- One idea per sentence. Mix a short sentence in after a long one.
- Contractions are fine in cover letters and messages (I've, I'm, it's). Not in CVs.
- Say what *he* did and what happened, with the one number that matters. Drop the second and third number.
- British spelling (organise, prioritise, programme for non-software).
- LinkedIn messages: sound like a person texting a professional contact. Short, no bullet lists, no metrics dump.

## Process (every document)
1. agy drafts using these rules.
2. `python humanise_lint.py <file>` must pass (no hard-ban hits; soft warnings fixed or justified).
3. Claude reads it aloud-style as the final edit: anything that sounds like a brochure gets rewritten.
Note: AI detectors are unreliable in both directions, so the target is genuinely natural writing, not gaming
a specific detector. Never upload the user's documents to third-party detectors without asking.
