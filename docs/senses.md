# Senses, masking and responses

**Design proposal** · [Handbook](README.md) · [Active events](events.md) · [Current discovery system](perception.md)

## One event, different recipients

The player, guards, animals and suitable objects can consult the same pool. Each recipient has its own capabilities. Keep three results distinct.

1. **Exposure** measures the stimulus that physically reaches the recipient.
2. **Perception** determines whether the recipient detects it and what they can distinguish.
3. **Response** covers involuntary effects, physical harm and decisions made with the information available.

Start with sound and hearing. Later mappings might include light and vision, odour and smell, contact and touch, vibration, or magical activity and a ward. An entity can respond physically without conscious awareness.

## Recipient profiles

Store authored defaults and save-specific changes through the [entity registry](registry.md). A dedicated `entity_senses` table is an option if querying by capability becomes important. Keep temporary status modifiers such as sleep or distraction separate from baseline ability.

| Property | Use |
|---|---|
| Sensitivity | Ability to detect a weak stimulus. Zero disables that sense. |
| Detection threshold | Minimum score for noticing something |
| Attention | Situational focus on a location, voice or kind of event |
| Startle threshold | Trigger for an involuntary response or composure check |
| Overload threshold | Trigger for disorientation or temporary sensory impairment |
| Injury threshold and resistance | Inputs to a separate, stimulus-specific physical rule |

All numbers below are illustrative game values. Calibration remains open.

## Worked hearing check

Use comparative sound benchmarks for unfamiliar actions. Reserve more extreme exposures for explicitly authored hazards.

| Intensity | Example |
|---|---|
| 0 | Silence |
| 1 | Whisper or clothing rustle |
| 2 | Conversation or footsteps |
| 3 | Shout or heavy impact |
| 4 | Scream or violent metallic collision |
| 5 | Explosion or structural collapse |

For each recipient, trace a path through connected locations. Apply decay, distance and boundary losses specific to the stimulus. A shut door can block sight while transmitting some sound. Start with same-room checks before modelling multiple rooms.

```text
received intensity = max(0, source intensity − decay − distance loss − boundary loss)
distinguishable intensity = max(0, received intensity − masking)
detection score = distinguishable intensity + sensitivity + attention adjustment
```

Require an enabled sense and positive distinguishable intensity. Compare the resulting score with the recipient's detection threshold. A scream of 4 crossing a door with loss 2 reaches the guard at 2. With sensitivity 3, neutral attention and threshold 5, the guard just notices it. A sleeping guard with effective sensitivity 1 misses it.

Limit the observation to what the recipient could distinguish. A marginal success might reveal a muffled sound from the cells. Clear speech could reveal words. Recognising the speaker requires additional evidence. Never hand a listener the event's private source ID as automatic knowledge.

## Masking

Compare competing events after propagation to each recipient. Only overlapping stimuli in a relevant channel compete. Relative intensity, similarity, direction, duration and focused attention can influence the penalty. Compute from the same set of received intensities so iteration order cannot change the result.

For example, a listener receives a scream at 4 and a brick impact at 2. A masking penalty of 2 hides the impact completely. A penalty of 1 leaves a faint impact that a more sensitive listener might distinguish. The pool still contains both events. The physical impact and exposure remain unchanged.

## Thresholds and reactions

A sudden scream might startle a guard. Personality, training, recent experience and a future composure check could determine whether the guard investigates, freezes or flees. Hearing a threat does not automatically establish fear or belief.

Evaluate physical effects against received exposure, duration and resistance independently of masking. High sensitivity alone cannot turn an ordinary scream into lethal damage. Extreme hazards need a defined injury mechanism and a validated [damage request](injury.md). Apply impairment or death only through the relevant backend rules. A deaf actor can still be exposed to a blast. A window might break under vibration without possessing hearing.

A guard who investigates could generate footsteps that the player hears. Give follow-on events a causal link, deduplicate repeated reactions and enforce a depth or event limit. The player may hear approaching footsteps without learning who heard the original scream.

## Acceptance cases for future implementation

- Two listeners in different rooms receive different observations of one event.
- A loud simultaneous sound can hide a quieter one. A later sound cannot mask an earlier one retroactively.
- A disabled sense yields no observation. Physical exposure remains independently testable.
- A startled guard may recover without becoming hostile. A guard's memory can survive event expiry.
- Repeated polling cannot apply a one-time injury twice or start an endless reaction chain.
