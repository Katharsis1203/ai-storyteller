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


def place_on_floor(state, key):
    state["item_owners"][key] = "floor"
    state.setdefault("floor_locations", {})[key] = state["location"]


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


def transitions(before, after, world):
    keys = set(before["item_owners"]) | set(after["item_owners"])
    return [{"object": key, "from": old, "to": new} for key in sorted(keys)
            if (old := placement(before, world, key)) != (new := placement(after, world, key))]
