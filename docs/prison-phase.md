# Prison development phase

[Handbook](README.md) · [Design philosophy](design-philosophy.md) · [Playable route](seven-locks.md)

Reaching Salt Quay is a gameplay milestone. Development continues inside the prison until the common systems can support another setting with little new engine code.

## Maturity tracker

| Area | Current implementation | Next proof |
|---|---|---|
| State and retrieval | Shared definitions, indexed relationships, save overlays, local context, temporary observations | Retrieve related facts and mechanics under an operation-specific budget |
| Interpretation | Typed proposals, grounded intent, bounded modifiers, compact location guide | Measure paraphrase accuracy and missed creative solutions |
| Travel and access | Adjacent exits, barriers, guarded portable items, capability checks | Reuse the same obstacle in several settings |
| NPCs | Local social judgement, private memories, opinions, grants, agreed assistance and equipped strikes | Separate personal observations, beliefs and learned expectations |
| Physics | Material resistance, force chains, injury benchmarks, promoted props | Derive capabilities from shape, material and impairment |
| Events and perception | Selected contact sounds and player discovery filters | Register a scream independently of a mechanical command |
| Performance | Reported model usage and call timing, bounded history, [local benchmark](overhaul.md) | Track live request latency and diagnostic growth on long saves |

## Roadmap

1. **Generalise the engine.** Keep migrating location-specific logic into reusable requirements and authored data. The [ferry tests](../test_encounters.py) are a small portability check.
2. **Build a living environment.** Add [active events](events.md), time, [senses](senses.md), propagation and masking. Compare a scream during an impact with a scream before it.
3. **Develop intelligent inhabitants.** Give each actor private observations. Repeated false alarms might reduce a guard's willingness to investigate. A different guard should have independent expectations. Contradictory evidence should matter.
4. **Connect physical capabilities.** Start with basic anatomy, impairment, combat and recovery. Test whether a hand injury influences multiple tasks before adding finer anatomy.
5. **Stress-test emergence.** Combine stealth, negotiation, evidence, tools and cooperation. Introduce needs, trade, crafting and hazards when they create useful tests.

## Exit criteria

Demonstrate an unforeseen escape strategy, two actors with conflicting beliefs, a distraction that changes detection and an injury that changes available solutions. Then author an unrelated playable scenario and record which engine changes it requires. A fixture test is a first check, not a completed second world.

Initial performance targets are two model calls on ordinary freeform turns, under 250 ms of ordinary backend work, a typical response under five seconds and a 95th percentile under eight seconds. These are targets. Track real end-to-end results, provider limits and failure rates separately.
