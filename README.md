# AI Storyteller 0.8.0

## Start on Windows

After [first installation](#first-installation), double-click **Start.cmd** in this folder or run `.\Start.cmd` in the VS Code terminal. Wait for **Application startup complete** and keep that window open. Press **Ctrl+C** there to stop the server.

- Game — http://127.0.0.1:8000/
- Playtest — http://127.0.0.1:8000/playtest

**Try interactive actions.** Click a dotted underline, highlight a phrase in a recent passage, or choose **Add action**. Select **Examine → door**, then **Queue action → Act**. Click the newly discovered object to plan a follow-up. You can also interact through **Journal → Inventory** or **Nearby**.

Queue up to six attempts. Select a step to edit it, use the arrows to reorder it, or remove it with ×. Additional writing gives your character dialogue and flavour. Leave the queue empty for the usual freeform play. See [interactive actions](docs/interactive-actions.md) for details and examples.

A local text RPG with a Python rules engine, SQLite saves and optional Groq narration. Requires Python 3.11 or newer.

**[Developer handbook](docs/README.md)** covers the development and behaviour of each system, with examples, source links and regression tests. For setup, see [First installation](#first-installation) or [Update an existing installation](#update-an-existing-installation).

Choose **New game** for an empty, pitch-dark cell with 100 HP, zero silver and no possessions. Try looking around, listening or feeling along the wall. Explore **Seven Locks**, a five-room escape with a prisoner and a guard. Open **Journal → Nearby** for observations, or see the [walkthrough with spoilers](docs/seven-locks.md). The prison is defined in `world.json`. Existing Wagonwheel Inn saves use `inn.json`. The tavern walkthrough and mechanics below apply to those saves.

The collapsible **Journal** groups recent **Events**, **Inventory** and **Nearby** observations. Use **Show earlier events** to look further back. See the [Journal guide](docs/interface.md#journal) for how it handles visible reactions and older saves.

Use **Dialogue** to wrap selected words in quotes or insert an empty pair. Choose **Act** or press **Ctrl+Enter** to submit. In the story, quoted speech gets its own line in gold for the player and teal for the storyteller.

Turn on **Testing** in the header to access **Devoted test**, **Playtest**, **Diagnostics** and the stats selector. It starts off and the browser remembers your choice across saves.

## Chained requests

Backend handlers use `chain.publish` to expose computed values and `chain.inherit` to read the nearest ancestor's value. A normal throw supplies force 2. “I throw the brick at the door with all my strength” supplies 3. Impact and projectile damage inherit that value without adding a second tool bonus. Stage 4c identifies the source request. Siblings and subsequent turns cannot read each other's outputs.

Try “I pull out the loose brick and pick it up.” followed by “I throw the loose brick at the cell door.” Open stage 4c in the process backlog to expand the execution tree. A targeted throw releases the item, resolves contact and checks projectile damage. An intact object lands on the floor. A broken object leaves only its recorded debris. An untargeted throw skips contact.

The backend runs children in order on one provisional state, with no additional model calls. Damage modifiers are checked before health changes. A blocked child rolls back the batch. Successful trees are stored inside their root events, so replaying the log does not apply the children twice. Limits are six levels and 48 total requests per turn, including up to six primary actions. The engine rejects recursive cycles and duplicate sibling requests.

## Freeform actions

The interpreter matches the requested effect to a mechanic. Gestures, speech and sensory interactions can continue through the narrative fallback without a command. A clearly described attempt with no supported mechanic can receive an in-world response, but it cannot grant a lasting result. These turns save the story and advance the turn counter without mechanical events. Ordinary exploration can still reveal authored details. Mixed requests with unresolved mechanical effects pause together. Scripted demo mode has limited stock responses.

## Memory

The [entity registry](docs/registry.md) indexes world definitions and per-save changes in SQLite. [Hard and soft memory](docs/memory.md) explains how recent narration and saved properties combine for each turn.

## Physics and object promotion

The interpreter can use pickup and apply_force on objects mentioned in scene prose or the last twelve messages. The backend checks an ordinary material and noun phrase such as "oak stool" against authored text or recent narration. Registered fixtures, known surfaces and saved objects take priority. The checks reject unsupported material claims and common negations. A player-first prop in the recent window cannot be established solely by an echo in narration.

Try "I punch the wall with all my strength" in the cell. Stone resists and the impact costs up to 3 HP. A normal unarmed strike costs up to 1 HP. A held striking tool prevents direct contact damage. These are game balance rules.

A qualifying prop becomes a saved object on pickup or breakage. For example, if an inn narrator establishes an oak stool beside a stone pillar, try picking up the stool, smashing it against the pillar and retrieving the wooden leg. Broken props cannot be picked up again. The cell forbids newly invented loose props. See objects.py for supported prop classes. One ordinary object per noun per save is supported. Material matching uses simple English phrases and does not resolve multiple identical objects. No automatic promotion of valuables, equipment with special powers or exits.

## Testing force and discretionary advantages

Try these exact lines in scripted demo mode, in order. Live interpretation can also handle freeform attempts.

1. I pull the rusted bar.
2. I wrap cloth around my hands and pull the rusted bar.
3. I brace my foot against the door and pull the rusted bar.
4. I feel along the door.
5. I pull out the loose brick.

The first two pulls meet resistance. The player has no cloth. Bracing adds one point, enough to detach the bar. On a fresh save, “I charge the rusted bar.” can also break it loose. Try "I pick up the rusted bar that just fell" or "I pick up the brick". On a fresh save "I charge the rusted bar and pick it up" combines detachment, a 3 HP impact and pickup. Try "I strike the rusted bar." while it is still attached. The bar holds, the iron rings and the impact costs 1 HP. Old saves receive no retroactive damage. Escape uses the room mechanisms. Rolls and cumulative wear remain future work.

For another fixture, give it a globally unique feature ID and define its attachment and detached description as shown in `world.json`. Detachment records a floor owner and location. Legacy detachment flags are migrated at startup. The shared tables in `force.py` compare method effort plus at most one advantage with material resistance reduced by condition. Technique proposals need evidence and a suitable local context. For an owned tool, configure `item_uses` on the world, for example `{"rod":["leverage"],"cloth":["cloth_grip"]}`. The process backlog records accepted and rejected proposals. This is a game balance model with fixed thresholds.

## Reviewing damage modifiers

Stage 4b compares base damage with final damage before writing health. It records each accepted or rejected circumstance. The interpreter proposes modifiers alongside its usual requests, with no additional model call. The backend also checks for wrapping a fist before a punch if the interpreter misses that preparation.

Try “I wrap my clothing around my fist. I punch the wall.” The empty cell starts with no clothing, so the log should report missing clothing and 1 HP of damage. In a world that supplies clothing, give the player the item through inventory and ownership, and add `"clothing": ["decrease_impact_damage"]` under the world's `item_uses`. An accepted proposal reduces the same hit to zero. This draft treats padding as preparation for that action only.

Force and player damage have separate modifier reviews. Tags use direction, cause and outcome, e.g. `decrease_abrasion_damage`. Locations may supply `modifier_cues` mapping a tag to approved phrases for resource-free proposals. Each direction is capped at one point regardless of proposed magnitude. Duplicate proposals cannot stack, and zero base damage cannot create an injury. Only final damage is applied, capped by current HP.

## Secondary consequences

The interpreter can propose consequences per action in the existing interpretation call. Backend rules run even if the model misses an effect. Configure shared defaults in a world's `action_reactions` and overrides in a feature's `reactions`. Keys are command types or force methods such as `apply_force.strike`. See the bar and brick in world.json.

Impact and abrasion use the injury guide. Noise is narrated and logged without simulating listeners. Set `requires_detachment` to true on an effect to require a new detachment. Unmatched suggestions such as falling are logged and excluded. Check stage 4a for provisional results and the committed event for saved effects. Preparation alone produces no effects. If the interpreter proposes a charge from preparation, confirmation authorizes the actual charge.

## Cell injury guide

Live interpretation compares fresh impacts and abrasions against examples in `rules.py` (`INJURY_GUIDE`). The AI proposes a cause, a surface and a severity. The backend checks the surface against `world.json`, limits the cell to one injury per turn and deducts 1 HP for trivial or 3 HP for minor injuries, capped at remaining HP. Examples guide the model's judgement. There is no physics simulation, fracture tracking or dice roll. Missing evidence of impact can trigger confirmation. Check the process backlog for the quoted cause, proposed level and actual damage.

Scripted demo mode supports these exact examples. Live mode also accepts freeform descriptions.

- I fall backwards onto the stone floor.
- I scrape my knee against the wall.
- I bump my elbow against the door.

Edit the guide to rebalance damage or change comparisons. To add a severity, also extend the typed `InjuryCommand` and its tests.

**The model cannot write game state.** An AI interpreter can propose typed requests from freeform input; backend handlers still own health, currency, inventory, ownership and flags. A separate narrator describes the resolved outcomes. Exact supported commands can bypass the interpreter.

## Update an existing installation

Stop the server and back up your save and custom world definitions. Update the Python modules, prompt files, both scene files and the web interface together. Merge local world edits before restarting. Keep your existing `.env` and `storyteller.sqlite3`. Restart the server and refresh the browser.

The upgrade adds recorded item owners, request IDs and the append-only state-event ledger. Explicit old item transfers are inferred from the existing change log where possible. An absent item with no reliable ownership record is marked `unknown`, rather than invented back into someone's possession. Health, money, story progress, memory and transcript are retained. Existing incorrect deductions are not automatically refunded. The new resource rules seed one healing leaf with Elara when ownership is first introduced; it is not replenished on later restarts.

## First installation

Extract the ZIP and open its `ai-storyteller` folder in VS Code. Run commands from that folder.

Windows PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m uvicorn main:app --reload
```

macOS/Linux:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
.venv/bin/python -m uvicorn main:app --reload
```

Open http://127.0.0.1:8000. Ctrl+C stops the server.

## Freeform interpretation and clarification

In live Groq mode, unrecognized freeform input is sent to an interpreter before narration. It identifies present attempted actions, quotes evidence from the current input, classifies each mention, and fills supported request blueprints. Historical, hypothetical, negated and flavor mentions carry no executable command. It receives known item/NPC IDs, current saved state, request schemas and recent reference context. History can resolve references but cannot originate new actions.

Example input:

> I remember paying for the old round. I give my longsword to Senna. I order two fresh beers.

The interpreter should ignore the old payment and propose the gift and new two-beer purchase, in that order. The backend independently validates every argument and precondition, then resolves the batch atomically. The narrator sees those resolved facts and cannot change them.

Clear, complete requests can proceed automatically. Ambiguous intent pauses the entire input with a card showing filled requests and a preview. **Make these attempts** approves the stored requests; they are revalidated against the same save revision and are not interpreted again. **Revise input** restores the text for editing. The existing proposal stays available until the new attempt successfully replaces it or you cancel. **Cancel** applies nothing. Pending proposals survive reloads. They cannot be confirmed after the save changes, and duplicate confirmation cannot apply effects twice.

If the item, recipient, quantity or other essential information is unresolved, the card asks you to revise the original input. This first version uses editing rather than a multi-message clarification conversation. Unresolved conditions and mixed batches with unsupported mechanical changes pause the turn. A standalone unsupported attempt can receive a [narrative response](docs/fallback.md). You cannot confirm away an unsupported condition—rewrite what you want to attempt now.

The backend checks exact evidence against the current input. Obvious historical/negative/quoted/conditional wording around an executable proposal, inferred quantities, and context-resolved item/recipient references can require review even if the model labelled the request explicit. These are conservative guards, not proof of perfect language understanding. No self-reported numerical confidence score authorizes execution.

Recognized commands and exact simple natural forms still use the deterministic parser. In scripted demo mode, complex freeform interpretation is not performed by AI. In an existing inn save, to exercise the confirmation UI without a key, enter **I could do with a beer**. Demo logs clearly identify that as a scripted fixture.

## Readable process backlog

The browser normally shows the latest 12 turns. Use **Load earlier turns** for the rest of the story. **Testing → Diagnostics** shows the latest four process attempts. Choose **Load full story and logs** to see earlier entries. Downloads always include the full archive. The **Process backlog** records the following stages.

1. The exact current input, player identity and save revision.
2. Identified actions, quoted evidence, classification and brief reported explanations.
3. Assigned request blueprints and their actual filled argument values.
4. Backend checks and a clearly labelled preview of possible changes.
5. The execute, confirm or revise decision.
6. The backend's resolved effects, still provisional until saving succeeds.
7. Returned narration and qualitative memory.
8. The final save/result status.

The backlog records observable inputs, structured outputs and backend decisions, not private model reasoning. Confirmation executions link to the original interpretation entry. Earlier version logs show a legacy note rather than fabricating missing stages. Pending and failed entries never claim that previewed effects were saved.

**Download readable log** exports these entries as a `.txt` file you can read or attach in chat. **Export debug report** still provides the full JSON with exact model calls and the event ledger for deeper analysis. API keys are redacted in both; reports contain story text, and the full JSON also contains private world/NPC notes.

## Legacy inn commands

Open **Supported actions** under the input to fill a command, then press **Act**. A few exact natural-language forms such as `buy a meal`, `I buy two beers`, `I hand my sword to Senna`, `take the letter`, and `wait` are also recognized.

| Command | Backend result and preconditions |
| --- | --- |
| `/buy meal` | Spend 2 silver and consume one meal; requires enough money |
| `/buy beer 2` | Spend 2 silver for two beers, consumed immediately |
| `/give longsword senna` | Transfer the player's owned sword to a present Senna |
| `/return longsword senna` | Return the sword only when Senna actually owns it and is present |
| `/take letter` | Transfer the one letter from the messenger, setting the delivery flag |
| `/read letter` | Requires possession; no state change |
| `/accept challenge` | Deliver the letter if needed, then set the acceptance flag once |
| `/injury stub_toe` | Lose 1 HP, capped at remaining health |
| `/injury paper_cut` | Lose 1 HP; requires holding the letter |
| `/injury hot_kettle` | Lose 5 HP |
| `/heal leaf` | Heal up to 2 HP and consume the single tracked leaf; requires injury, an available leaf with the player or present Elara, and positive health |
| `/rest` | Heal up to 5 HP, capped at maximum; cannot revive from zero |
| `/wait` | No state change |

Purchases accept a quantity from 1 to 10. Prices and effect amounts come from `command_handlers.py`. Meals and beers are consumed purchases, not stackable inventory objects. Basic healing does not revive a character at zero health. Travel changes location in Seven Locks.

For multiple actions, use explicit slash commands separated by semicolons:

```text
/take letter; /injury paper_cut; /heal leaf
```

Up to six commands are supported. The entire batch is validated on a copy of state. If any command fails, every earlier effect in that batch is rolled back. Repeated identical commands within one batch are rejected; use a purchase quantity instead.

**Freeform input can now be interpreted into the same bounded backend requests.** It cannot introduce a new mechanical ability or stat patch. Backend receipts distinguish applied, blocked and flavor-only outcomes. The supported action set remains deliberately small; arbitrary prose is not a general-purpose simulation engine.

## How hard changes work

1. Exact commands use the backend parser. Other live input uses the AI interpreter to propose registered commands from current-input evidence.
2. `rules.py` checks costs, ownership, presence, health, available resources and flags.
3. Handlers calculate the complete resulting state and individual before/after events.
4. Once any needed clarification/confirmation is resolved, the narrator receives those final outcomes. Its JSON schema accepts prose and bounded optional proposals. The backend checks any proposed items, memories or disclosures before saving.
5. A single SQLite transaction saves the state, transcript, memory, turn log, command events and committed request status.

A model reply containing a state patch is rejected. Incorrect flavor claims still cannot change saved numbers or item ownership. The HUD and receipts come from saved values, not prose. Freeform narration quality and lore consistency still require playtesting.

Exact recognized actions normally use **one narration API call**. Freeform live turns normally use **two calls: interpretation, then narration**. A pending proposal initially uses only interpretation; confirmation adds narration without another interpretation. The interpreter selects bounded requests, but never costs, effect amounts or state snapshots. A malformed interpretation can trigger one correction. A narrow relevance check can revisit a missed interaction. [Playtest](docs/interface.md) also allows limited retries for short throttles.

## Retries, concurrency and the event ledger

The browser assigns a request ID and reuses it when retrying the same action after a failure. A committed request ID cannot apply twice. A duplicate returns the current save, not an old snapshot. Reusing an ID for a different payload returns HTTP 409. A pending duplicate is blocked. Players can explicitly retry failed, uncommitted requests.

Revision checks reject competing stale turns. The `state_events` ledger records command, turn number, request ID, sequence, rules version, and before/after state for each successful command. SQLite triggers prohibit updating or deleting event records. Events and the final state commit together; a failed batch or failed narration leaves no partial state events. Older clients without request IDs retain revision protection.

## Read-only stats questions and diagnostics

Turn on **Testing** and choose **Ask about stats · no turn** for a local explanation of saved health. It does not call Groq, advance time, or mutate state. Explicit `(to ai)`, `(ooc)`, `OOC:` and `debug:` markers and clear HP/HUD questions also use this read-only route.

Click **Export debug report** in **Diagnostics** and attach the downloaded JSON file when reporting a bug. The report includes the current game, transcript, rules version and fixed rule tables, event ledger, outcomes, exact narration inputs/replies, token usage, before/after state and memory, timings and failed attempts captured since diagnostics were introduced. Earlier raw model replies cannot be reconstructed retrospectively.

Story text and private NPC notes are included. API keys are redacted; authorization headers, environment files and model reasoning are excluded. The app does not send reports to this chat automatically.

## Enable Groq

Create a key at https://console.groq.com/keys. Set your local `.env`:

```dotenv
STORYTELLER_MODE=groq
GROQ_API_KEY=your_key_here
GROQ_MODEL=openai/gpt-oss-120b
```

Restart the server. `STORYTELLER_MODE=demo` runs scripted narration with no API calls, using the exact same backend rules. Keys and save databases are excluded from the ZIP and Git. Groq access, pricing and quotas are controlled by your account.

## Files and APIs

| File | Responsibility |
| --- | --- |
| `rules.py`, `command_handlers.py`, `relationships.py` | Validated batches, costs, effects and physical placement |
| `engine.py`, `narration_prompt.py`, `demo_narration.py` | Narration validation, public context and scripted demo |
| `settings.py`, `provider.py`, `model_input.py` | Configuration, transport and structured replies |
| `interpreter.py`, `interpreter_context.py`, `interpreter_review.py`, `interpreter_demo.py` | Routing, local command guide, intent checks and demo actions |
| `interpreter_prompt.txt` | Interpreter classifications, reference rules and schema instructions |
| `main.py`, `game_views.py` | HTTP endpoints, public save views and exports |
| `turns.py`, `attempts.py`, `storage.py` | Orchestration, requests, confirmation, schema and atomic save |
| `scene_context.py`, `registry.py`, `memory.py`, `situation.py`, `experience.py` | Local scene, hard facts, soft memory and NPC experience |
| `prompt.txt`, `narrator_prompt.txt` | Read-only narration instructions; cannot define new mechanics |
| `diagnostics.py` | Version, UTC timestamps and key redaction |
| `world.json`, `inn.json` | Cell and legacy inn definitions |
| `objects.py`, `perception.py` | Object promotion, evidence and discovery |
| `force.py`, `consequences.py`, `modifiers.py` | Physical interactions, secondary effects and damage review |
| `chains.py` | Execution order, inheritance and tree output |
| `web/index.html`, `web/assets/` | Reading view, dialogue, character details, testing controls and diagnostics |

Follow the [extension guide](docs/overhaul.md) when adding mechanics. Writing a new ability into lore or a prompt does not make it mechanically available.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/world` | Public world labels |
| POST | `/api/games` | New save |
| GET | `/api/games/{id}` | State, transcript, log, outcomes and recent Journal entries |
| GET | `/api/games/{id}/events?before={turn}` | Earlier player-visible events grouped by turn |
| POST | `/api/games/{id}/turn` | `{"action":"/buy beer 2","revision":0,"intent":"story","request_id":"unique-id"}` |
| POST | `/api/games/{id}/pending/{pending_id}` | `{"decision":"confirm"}` or `{"decision":"cancel"}`; client cannot submit replacement commands |
| GET | `/api/games/{id}/backlog.txt` | Download the readable process log |
| GET | `/api/games/{id}/debug-report` | Download raw diagnostics and the event ledger |

The game, turn and pending-decision endpoints accept `?recent=true` for the bounded browser response. They return full history by default.

## Verification and limits

Run `python benchmark.py` for local prompt sizes, batch timings and browser payload sizes. Run `python -m unittest -v` with your virtual environment's Python. The offline suite covers the existing rules, freeform multi-action interpretation, ignored historical/negative/hypothetical mentions, evidence checks, unsupported actions, missing fields, confirmation/cancellation/revision, stale proposals, retry safety, readable logs and key redaction. No real model calls are made by these tests.

New games start in the cell and can reach Salt Quay. Earlier inn saves stay in the tavern. It has no general combat engine, arbitrary movement, autonomous mechanical NPC turns, isolated NPC memories, accounts, payments or production hardening. Keep the default localhost bind. The AI interpreter is a first version with simulated-response regression tests, not a measured guarantee of live interpretation quality. Dice checks, arbitrary quest completion, complex conditional execution and new abilities still require backend handlers. The readable backlog is intended to expose misinterpretations for refinement. Run `node --test web/passages.test.cjs` for the optional dialogue tests. See [interface checks](docs/interface.md) for browser coverage.
