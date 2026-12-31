# Hard and soft memory

[Handbook](README.md) · [Discovery](perception.md) · [Promotion](promotion.md)

## The wall analogy

Imagine a wall of a hundred bricks. Ten are permanent and ninety come from recent narration. From the player's side it looks like one wall. Every visible brick can matter. Where two bricks would occupy the same space, the permanent one takes precedence.

Apply this at the level of an individual property. A sword can have a permanently recorded steel blade, a recorded owner and a temporarily wet grip. The wet grip can inform the current action. A passing description of a wooden blade cannot replace the steel.

## Terms

| Term | Meaning |
|---|---|
| Hard memory | A fact registered with its relevant backend record. It remains available independently of the conversation window. An authorised change can supersede it. |
| Soft memory | Temporary context, principally recent narration. It can influence play while available and can fade without a mechanical event. |
| Context | The relevant, visible selection of facts and recent messages used in one operation. |
| Promotion | A backend decision to preserve a particular fact or entity because a lasting consequence now depends on it. |
| Archive | The retained transcript, diagnostics and history. Keeping a log does not give every old sentence permanent authority. |

## Design contract

The proposed [active event pool](events.md) adds temporary simulation state with explicit expiry. A sound can end while an actor's memory of hearing it persists.

1. Select visible, relevant facts before merging. Permanent facts can still be secret.
2. Match facts by subject and property. Keep complementary details together. A hard value wins a direct conflict, including a negative value.
3. Use the same current facts for interpretation, resolution and narration. Refresh them after resolving a turn.
4. A player claim is evidence of what the player said. It cannot establish ownership, a power or a successful outcome.
5. Register only the properties needed for persistence. A lasting effect can outlive a temporary cause.
6. Preserve provenance for diagnostics. A save failure must not leave a new fact behind.

## First implementation

[Memory](../memory.py) reads the last 12 committed messages, usually six turns. It stops at the most recent successful move and skips blocked turns when assembling local evidence. Entering a room uses its description and current situation. A rejected move does not erase the room. It filters undiscovered features and reads observations from storyteller messages. The transcript remains in the archive. A rolling summary cannot create structured properties. The narrator's summary input drops sentences with recognised stale or conflicting values. Other prose may still survive there.

The initial vocabulary covers colour, moisture, temperature, texture, material and sharpness. Simple English phrases such as “the longsword is wet” and “the longsword's grip is slippery” work. The latest recognised observation wins until a backend value overrides it. The parser can miss paraphrases, misread complex sentences and cannot resolve pronouns. Only use public information in authored `entity_facts`. Keys match visible entity IDs. The inn longsword is the first example.

[Scene context](../scene_context.py) builds the view before interpretation and records the source of each property in `memory_sources`. The interpreter receives merged values alongside recent dialogue. Physics keeps its own material evidence checks. A description alone grants no ownership, stat change or force bonus. [Narration](../engine.py) rebuilds the view with resolved ownership and discoveries. Neither step requires an additional model call.

When pickup or breakage first registers an ordinary prop, [promotion](../objects.py) can preserve its colour alongside the validated material. For example, a red wet stool stays red after the conversation moves on. Wetness can fade. The optional properties field lives on the object in the existing save transaction. Existing records without properties remain valid.

Model-facing state includes local relationships, relationships required by current mechanisms and targets explicitly named by ID in the action. A new save field stays private until selected. The prototype uses the current scene and its discovery rules. Cross-location retrieval and arbitrary relationships remain future work. See [memory tests](../test_memory.py) and the sword transfer and stool pickup cases in [turn tests](../test_app.py).
