# Interactive actions

[Handbook](README.md) · [Blueprints and targets](../action_book.py) · [Queue compiler](../queued_turn.py) · [Reader](../web/assets/actions.js)

## Why we added the queue

Freeform play asks the interpreter to infer verbs, targets and preparation. A simple question to a rat once needed a second interpretation, a confirmation and a failed narration. In 0.8.0 players can supply the same mechanical intentions directly. An empty queue preserves the freeform route for players who prefer writing or need an interaction outside the menu.

## Play a turn

Choose **Add action**, select a dotted underline in a recent passage or the Journal, or highlight a phrase and choose **Act on selection**. Pick an action, fill in its fields and choose **Queue action**. Select a queued row to edit it. Use the arrows to reorder steps and × to remove one. **Act** submits up to six steps together. A draft lives in the open page until you play it, reload or change saves. A failed submission keeps the queue at the same revision.

With a queue, the main text box adds speech and narrative colour. Put preparation that might change a physical result in **Describe your approach** on the relevant step. Without a queue, the main text box still accepts freeform actions. For NPC negotiations, requests to introduce themselves, or actions without a menu option, use freeform play. **Speak to** initiates a conversation and allows the usual relationship review. It cannot choose the listener's decision, identity disclosure, attitude or equipment.

## Examples in Seven Locks

- Choose **Examine**, select the door and play the turn. A newly discovered feature can appear as an underlined term or beneath the passage if the narration only refers to it indirectly.
- Examine the wall and focus on the base of the west wall. Next turn, queue **Apply force** with a pull on the loose brick, **Pick up** the same brick, then **Throw** it at the door. Later steps can use an earlier pickup. The rules decide whether it comes free and resolve the landing, noise and impact.
- In the devoted start, select the rat, choose **Speak to** and ask whether it is hungry. Alternatively select Vesper, queue a prayer and put travel to the cell corridor last.

## What is authoritative

1. [Game views](../game_views.py) build the public action book from the same local memory, discoveries and ownership used for validation. The book contains field descriptions, public names, text matches and supported roles. The reader matches the longest whole phrase in each line and leaves the original text intact. It never asks the narrator for markup. Opening a menu has no gameplay effect.
2. A turn sends a revision, optional request ID, optional narrative text and an ordered queue. Every step has a type and a fields object. The request ID covers the entire payload. Replaying a committed request cannot run it twice.
3. The server rebuilds the book and checks each field, role and public target. Selected phrases must be grounded in local narrative memory. A quote cannot assert a material, create a tool or transfer ownership. A temporary prop can become a persistent object through the existing pickup, damage and positioning rules. Old rooms and hidden fixtures are excluded.
4. Live turns with physical approach text use one optional assessment for the batch. Only numbered modifier proposals quoting the matching approach reach the usual checks. The offline demo recognises a braced pull as a test fixture. A queued turn without an approach skips both interpretation and assessment.
5. [Resolution](resolution.md) runs the normal ordered requests and their generated effects on a working copy. A blocked batch rolls back its changes and can still produce an obstacle passage. A successful attempt with no effect can leave the target unchanged. Travel ends the queue. A provider failure leaves the save unchanged.
6. The narrator receives the outcomes and writing. On this path it can suggest temporary scene details and relationship reflections. Direct item grants from narration are disabled. The saved transcript includes the selected actions as readable sentences.

Example body for the existing turn endpoint

```json
{
  "revision": 0,
  "request_id": "example-first-turn",
  "action": "I hold my breath.",
  "queue": [
    {"type": "observe", "fields": {"target": "door"}}
  ]
}
```

## Extending it

Add fields and target roles to `BLUEPRINTS` and the catalog, then map the intent to a validated command in `_command`. Expose only public interactions on authored mechanisms via their `interaction` descriptions. The browser uses those descriptions for forms. Ownership hints predict which items will be available to later steps and must be kept in sync with server validation. Keep new state changes inside the existing resolution and commit paths.

Run `python -m unittest discover -q` and `node --test web/*.test.cjs`. The [queue tests](../test_interactive_actions.py) use temporary databases and recorded-style provider fixtures. Dynamic verb links, conditional branches and saving unfinished queues across refreshes remain outside this first version.
