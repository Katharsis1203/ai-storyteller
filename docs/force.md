# Applied force and fixture detachment

[Handbook](README.md) · [force.py](../force.py) · [world.json](../world.json) · [interpreter.py](../interpreter.py)

## Why it developed

The player could test a rusty bar but could not affect it. A shared force handler now uses authored attachments, methods and resistance instead of an action dedicated to one bar.

## Current behaviour

Pulling, pushing, bending and striking start at 2. Charging starts at 3. Subtract 2 resistance for a loose attachment or 3 for severe corrosion, with a minimum threshold of 1. Check location, method, tool ownership and valid advantages. Success requires meeting or exceeding resistance.

## Worked example

The iron bar has resistance 6 minus 3 for corrosion. A pull scores 2 and fails. A meaningful technique such as bracing against the door can raise it to 3 after discretionary review. A loose brick has resistance 4 minus 2 and comes free with a pull. Detachment [places the object on the floor](relationships.md) in the current room.

## What to watch when extending it

Define the attached and detached descriptions together. The first draft has no accumulated structural wear or dice checks. See [discretion](discretion.md) and [consequences](consequences.md).

## Ordinary scenery

Room observations and saved objects use the same material thresholds. Glass starts at 1, ceramic at 2 and wood at 3. Large size adds one. Worn condition subtracts one and fragile condition subtracts two, with a minimum of one. Unknown materials have no assumed resistance. Saved fixtures keep their own rules.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_force_on_another_map_with_owned_lever
```
