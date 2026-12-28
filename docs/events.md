# Universal consequences and active events

**Design proposal** · [Handbook](README.md) · [Current consequences](consequences.md) · [Recipient senses](senses.md)

## Why this came up

Picking up the loose brick registered a scrape. Both “scream” and “shout for anyone” were classified as flavour. The narrator described echoes, but the backend had no sound for another actor to hear. A player should be able to attract attention without a dedicated command for every way of making noise.

## Assess every attempt

During interpretation, consider the effects of each attempted action, including [narrative fallback](fallback.md). Emit only relevant proposals. Use the existing interpreter call for this first pass. After resolution, the backend checks what actually occurred and adds effects implied by the rules.

| Initial category | Question | Example |
|---|---|---|
| Sound | What could be heard? | A shout, a scrape or a ringing impact |
| Physical | What moved, broke or made contact? | A brick hit an iron bar and landed intact |
| Bodily | What happened to an actor? | A shoulder took the impact of a charge |

Later categories could include visible changes, odour, heat, social effects and information disclosure. A change of ownership belongs in saved state. A clatter belongs in the event pool. A guard learning something depends on what reached that guard.

Use the resolved action and its subrequests as evidence. A resisted strike can still ring. A planned strike makes no contact. A missing chair cannot scrape, though a fall might make a thud. Combine a model proposal and an authored rule for the same impact once. Preserve separate sounds from the bar and the brick landing.

## Pool and lifecycle

Players, NPCs and environmental sources can emit events without naming recipients. Recipients query the pool independently. A sound can exist even when nobody hears it.

An illustrative record for one scream follows. The description is internal to the simulation.

```json
{
  "event_id": "sound_17",
  "game_id": "example_save",
  "origin_request": "turn_8_action_1",
  "type": "sound",
  "source_id": "player",
  "location_id": "cell",
  "intensity": 4,
  "starts_at": 8,
  "expires_at": 9,
  "properties": {
    "description": "A human scream",
    "decay": "none",
    "discretionary": "Prolonged and distressed"
  }
}
```

Use simulation time. In this example the sound is active during step 8 and expires before step 9. All eligible recipients can check it before expiry. Reading it never consumes it. Failed turns, retries and out-of-character inspections must neither duplicate events nor advance time.

| Lifecycle | Example | End condition |
|---|---|---|
| Brief | Brick impact | End of the current simulation step |
| Temporary | Lingering smoke | Expiry or decay to zero |
| Sustained | A burning torch emitting light | Its source stops emitting |

Track the event's location independently of its creator. A guard arriving after the player leaves can still smell smoke. Avoid repeating a one-time startle on every poll of the same event. Ongoing exposure may accumulate when a rule explicitly allows it.

### Timing within a turn

[Request chains](chains.md) specify execution order. Overlap needs its own timing information. “I scream **while** throwing” allows masking if the scream lasts through impact. “I scream **then** throw” normally separates the sounds. “I scream **until** the guard arrives” needs a stop condition. A shared turn number alone cannot establish simultaneity.

## Storage and retrieval

Consider an `active_events` table indexed by game, location, type and expiry. Keep it separate from the append-only `state_events` audit history. Stage new events alongside provisional state and commit them in the [same transaction](persistence.md). Scope event identity to the originating action and effect so a retry cannot emit it twice.

Retrieve nearby active events through the [registry](registry.md), then calculate [exposure and perception](senses.md) before building prompts. Keep unseen sources, private reactions and the full pool out of player narration. Expiry removes an event from active queries. It need not erase an observation already committed to an actor's memory.

## Suggested rollout and acceptance cases

1. Standardise consequence assessment. A scream emits sound, “I remember screaming” emits none, and picking up the brick still produces one scrape.
2. Add the pool and expiry. Two listeners can independently read the same sound. A failed save leaves no sound behind.
3. Add hearing and propagation. An intervening door can change what a guard detects.
4. Add timing, decay and masking. Compare simultaneous and sequential throws.
5. Add status, attention, physical exposure and reactions. Bound reaction chains to prevent loops.
