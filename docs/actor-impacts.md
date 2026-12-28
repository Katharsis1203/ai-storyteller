# Actor identity and physical impacts

[Handbook](README.md) ? [Actor rules](../actors.py) ? [Force](../force.py) ? [Tests](../test_encounters.py)

## Why this exists

The watchroom encounter sent a throw and strike through fixture rules. The batch rolled back while the story claimed a hit and a dropped baton. Follow-up proposals used different names for the same target and repeated one strike twice.

## Resolution

Actors with an agency profile can receive direct strikes, charges and thrown impacts. The interpreter and resolver map the local ID, display name and configured aliases to one identity. Spaces, underscores and hyphens are interchangeable. Ambiguous aliases require clarification. A physical attempt against the same actor with the same method and tool counts once per turn. A separate thrown item and a hand tool can both connect.

Projectile impacts inherit the throw score. Direct attacks use the force review. Ownership, reach, confinement and prior death can block an attempt. Direct strikes without tools lose one point of effective force. Impact resistance defaults to 1. Each point above 1 absorbs a point of force. Effective force below 1 causes no injury, 1 causes a trivial injury and 2 or more causes a minor injury. The shared injury guide supplies damage.

The first balance pass uses 12 HP unless agency.max_health is set. Remaining health of 1 through 3 means unconscious and zero means dead. Actors unable to act cannot respond, guard access or provide assistance. Equipment remains assigned until a transfer resolves. Hostility and withdrawal of permission do not trigger automatic retaliation.

## Persistence and limitations

The actor_health map stores changed HP by ID. The registry projects health and condition into each save. Only present actors enter local context. An atomic rollback discards injuries and item changes together. Blocked turns use the obstacle directly and preserve prior continuity.

This first pass assumes valid attacks connect. It has no dodge rolls, hit locations, passive recovery or automatic disarming. A player's desired outcome does not set the damage.
