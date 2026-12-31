"""Physical placement is a single relationship, derived from the existing save indexes."""


def placement(state, world, key):
    owner = state.get("item_owners", {}).get(key)
    feature = world.get("features", {}).get(key, {})
    home = feature.get("attachment", {}).get("location", feature.get("location"))
    if owner == "floor":
        room = state.get("floor_locations", {}).get(key) or state.get("objects", {}).get(key, {}).get("location")
        return {"located_in": room or home or state["location"]}
    if owner in ("broken", "unknown", "in_flight", "consumed"):
        return {}
    if owner:
        return {"held_by": owner}
    if feature.get("attached_to"):
        return {"attached_to": feature["attached_to"]}
    return {"located_in": home} if home else {}


def assign_item(state, key, owner, *, position=None):
    """Apply one ownership decision, keeping all physical indexes in step.

    Callers check permissions and reach. A saved position is valid only until
    the next placement, even if the object later returns to the same room.
    """
    state["item_owners"][key] = owner
    if owner == "player":
        if key not in state["inventory"]:
            state["inventory"].append(key)
    elif key in state["inventory"]:
        state["inventory"].remove(key)

    if owner == "floor":
        state.setdefault("floor_locations", {})[key] = state["location"]
    elif "floor_locations" in state:
        state["floor_locations"].pop(key, None)
        if not state["floor_locations"]:
            state.pop("floor_locations")

    obj = state.get("objects", {}).get(key)
    if obj is not None:
        obj["location"] = state["location"]
        if position and owner == "floor":
            obj.setdefault("properties", {})["position"] = position
        elif "properties" in obj:
            obj["properties"].pop("position", None)
            if not obj["properties"]:
                obj.pop("properties")


def place_on_floor(state, key, *, position=None):
    assign_item(state, key, "floor", position=position)


def follow_owner(state, owner, destination):
    """Keep the room of a promoted object aligned with its moving owner."""
    candidates = state["inventory"] if owner == "player" else state["objects"]
    for key in candidates:
        if key in state["objects"] and state["item_owners"].get(key) == owner:
            state["objects"][key]["location"] = destination


def migrate_attachments(state, world):
    for flag, value in list(state["flags"].items()):
        if not flag.endswith("_detached"):
            continue
        key = flag.removesuffix("_detached")
        fixture = world.get("features", {}).get(key, {}).get("attachment")
        if not fixture:
            continue
        del state["flags"][flag]
        if value and key not in state["item_owners"]:
            state["item_owners"][key] = "floor"
            state.setdefault("floor_locations", {})[key] = fixture["location"]


def transitions(before, after, world, changes=None):
    if changes is None or "location" in changes:
        keys = set(before["item_owners"]) | set(after["item_owners"])
    else:
        # Placement reads these indexes. Unchanged entries need no comparison.
        keys = {k for field in ("item_owners", "floor_locations", "objects")
                for k in changes.get(field, {})}
    return [{"object": key, "from": old, "to": new} for key in sorted(keys)
            if (old := placement(before, world, key)) != (new := placement(after, world, key))]
