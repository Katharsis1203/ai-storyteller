# Seven Locks

[Handbook](README.md) · [Room definitions](../world.json) · [Encounters](../zone.py) · [Tests](../test_zone.py)

Start empty-handed in the dark. Your goal is to reach Salt Quay. Open **Known surroundings** for observations. Enter your own actions in the composer.

## Devoted test start

Choose **Devoted test** for a separate save with a talking rat in the cell and devotion to Vesper. Try asking the rat what it likes to eat. Its fondness for cheese is part of its personality. It uses the same introductions and personal memories as the other NPCs. **Pray and leave** submits the prayer and movement in one atomic turn with local narration, even in Groq mode. **Return to previous save** restores the original browser selection. To test the steps separately, type **Pray to Vesper** then **Leave the cell**. The normal start has no patron and receives no intervention.

The player has a `devoted` relationship to Vesper in the per-game registry. The room mechanism checks that relationship before withdrawing the bolt. The unlocked door and a pried door are independent ways through the barrier. Neither the bar nor the pin moves during the prayer.

## Walkthrough with spoilers

The following phrases work in scripted demo mode. Use one per turn.

1. **Feel along the door** and **Examine the lower hinge**.
2. **Pull the hinge pin**. It can stay on the floor.
3. **I brace my foot against the door and pull the rusted bar.** Then **Pick up the rusted bar**.
4. **Pry the door open** and **Go to the corridor**. The bolt stays locked. You have made space on the hinge side.
5. **Talk to the prisoner**. Try **Ask the prisoner her name**. Listen for a clue about the flood order.
6. **Go to the watchroom** and **Talk to the guard**. Try **Ask the guard his name**. To test hostility, **Threaten the guard**. In the demo Renn refuses cooperation and blocks access to the ledger and key. There is no automatic strike. Retreating preserves his hostility. **Back down** to talk again.
7. **Read the ledger**, **Show the guard the flood order**, then **Take the brass key**.
8. **Go to the corridor**, **Free Mara**, **Ask Mara for help**, then **Go to the river gate**. Mara is now at the rope.
9. **Turn the wheel** and **Go to the quay**. The gate stays open for the return trip.

For a solo escape, take the bar straight from the corridor to the river gate. Try throwing it onto the floor before turning the wheel. You can recover it where it landed.

## The chain room

At the river gate, follow the chain through the side arch with **Go to the chain room**. Try **Talk to the millwright**, **Ask the millwright his name** or **Press the plunger**. Iven has his own reasons for worrying about the other prisoners. His presence is optional for operating the mechanism.

To test the third escape route, collect the loose hinge pin in the cell. Reach the chain room without the rusted bar or Mara. Press the plunger, then **Go back**, **Turn the wheel** and **Go to the quay**. The pin stays in your inventory. The secondary catch prevents the chain running backwards. The wheel still needs turning.

## How it works

Each room has an ID and adjacent exits in the shared cell registry. A validated `move` must end a batch. The narrator receives the destination scene before commit. Failure rolls back the entire turn. The `interact` request selects a local encounter with backend prerequisites. Both requests use the existing ledger and prompt guide.

In live play the interpreter proposes [NPC responses](encounters.md) based on the current situation. Permission and cooperation are discretionary. Reading the ledger only establishes knowledge. Releasing Mara only changes her confinement. The offline walkthrough illustrates one possible sequence. These encounters do not simulate patrols, hearing, full combat or autonomous learning. Freeform interpretation depends on the live model. The demo uses the exact phrases above.

A mechanism can supply a `support` condition and description. This lets a change in one room satisfy a capability check in another. An explicitly selected tool must still be suitable.

Run `python -m unittest -v test_zone` for all three routes, hostility, location isolation and save rollback.
