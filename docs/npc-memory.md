# NPC memories and opinions

[Handbook](README.md) | [Implementation](../experience.py)

## Why it developed

A prisoner's dance challenge could change a warden's hostility, but later encounters lost the reason once the conversation left recent history. The game now keeps personal evidence and a separate opinion for each observer and subject. The same gesture might amuse one guard and irritate another.

## Storage and timing

SQLite creates two tables at startup. Both belong to a save. Existing saves start collecting experiences on the next qualifying turn. Earlier narration is never replayed into the tables.

- `npc_memories` stores a resolved exchange or impact, a short excerpt of the player's attempt, significance (1 to 5), first and last turn and number of turns observed. Matching text and result consolidate across turns after case, whitespace and trailing punctuation normalization. Different wording can create distinct memories.
- `npc_views` stores trust and respect (-10 to 10), fear and familiarity (0 to 10), an impression and a discretionary note. The direction matters. A guard's opinion of a prisoner says nothing about the prisoner's opinion of the guard.

An able local NPC can learn from a social exchange, a direct transfer with the player or a resolved physical impact. A mechanism can identify a local NPC with a beneficiary field. The first successful change to its completion flag counts as help. For example, freeing the prisoner in cell VII can affect their opinion. Repeating the interaction with an already open door gives no further credit. Other witnesses and rumours need their own perception sources.

## Relationship reference guide

A playtest recorded ten encounters without a single opinion change. The model omitted the optional assessment, and the interpreter discarded assessments for gifts. The interpreter now receives a shared guide when local actors are relevant. The guide lives in experience.py under RELATIONSHIP_GUIDE.

| Magnitude | Example |
|---|---|
| 0 | Routine contact or a repeated gesture with no new impact |
| 1 | A good first impression |
| 2 | A meaningful favour or impressive skill |
| 3 | Important quest help or keeping a costly promise |
| 4 | A major personal sacrifice |
| 5 | A life-changing rescue |

The model judges the stakes for the individual. Trust measures reliability, respect measures esteem and fear measures perceived danger. An impressive performance might increase respect alone. A betrayal could reduce trust while increasing fear. Significance ranges from 1 through 5 and caps each signed change. Each trait can also stay unchanged. Familiarity increases automatically up to 10.

A valid interpreter reflection takes priority. For missing assessments the existing narration call receives only eligible action numbers and their observers alongside the guide. Replies are checked against those numbers. The backend binds the NPC to the resolved action. Neither model can set absolute scores. If both omit an assessment, the encounter still contributes familiarity and a memory. Forced story directions do not award opinion changes.

The narrator receives an input map called `review_actions` and returns a top-level `reflections` object. If it echoes the input field name, the provider response parser accepts that field as a fallback. Explicit `reflections` always wins. Malformed assessments and unrequested action numbers are ignored. Other unexpected top-level fields, including state edits, still fail validation.

Only the most significant encounter changes an NPC's opinion of the player each turn. Ties use the first encounter. Others still contribute memories. Repetition across turns is judged by the model. Scores inform future decisions without granting access or forcing behaviour.

The transaction writes experiences alongside the accepted game revision. Previews, rejected batches, failed narration and stale submissions cannot add experiences.

### Visible reactions

The existing assessment can include an optional `shown` value for one openly expressed change in trust, respect or fear. The Journal compares the saved score before and after applying the limits, so a capped score produces no notification. A missing or invalid hint keeps the opinion private. A `memory` hint requires a newly recorded event of significance 3 or higher. Only the winning encounter can produce a cue. The player sees a brief description using the name or role known at the time, with private notes and numbers omitted. This adds no model call.

## Recall and inspection

Local actor profiles in the interpreter receive their own view of the player, the two most recent memories and one most significant memory, deduplicated. The narrator receives the public reaction and can supply a missing assessment without seeing the interpreter's private notes. Developer debug exports can contain private context and proposed reflections. Treat them as sensitive.

To test, address the warden twice with the same challenge, leave and return, then speak to the warden again. Inspect the interpretation request under `catalog.social` for `view_of_player`. The count should rise when the resolved response and evidence match. A different reaction remains possible.
