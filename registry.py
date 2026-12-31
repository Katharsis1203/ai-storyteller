"""Indexed world definitions and per-game projections. Callers own transactions."""
import json
import re
import zone
import experience
from actors import condition
from dataclasses import dataclass, field


def install(db):
    experience.install(db)
    for layer, scope, reference in (
        ("world", "world_id", ""),
        ("game", "game_id", "REFERENCES games(id) ON DELETE CASCADE"),
    ):
        for table, columns, key in (
            ("entities", "entity TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL", "entity"),
            ("properties", "entity TEXT NOT NULL, property TEXT NOT NULL, value TEXT NOT NULL", "entity,property"),
            ("relationships", "entity TEXT NOT NULL, relation TEXT NOT NULL, target TEXT NOT NULL", "entity,relation,target"),
        ):
            db.execute(f"""CREATE TABLE IF NOT EXISTS {layer}_{table} (
                {scope} TEXT NOT NULL {reference}, {columns},
                PRIMARY KEY ({scope},{key})) WITHOUT ROWID""")
        db.execute(f"""CREATE INDEX IF NOT EXISTS {layer}_incoming
                       ON {layer}_relationships({scope},target,relation,entity)""")


@dataclass
class Rows:
    entities: dict = field(default_factory=dict)
    properties: dict = field(default_factory=dict)
    relationships: set = field(default_factory=set)

    def add(self, key, kind, name, where=None):
        if key in self.entities:
            raise ValueError(f"Duplicate entity ID {key}")
        self.entities[key] = (kind, name)
        if where:
            self.relationships.add((key, "located_in", where))

    def props(self, key, values):
        for prop, value in values.items():
            self.properties[key, prop] = json.dumps(value, sort_keys=True)

    def write(self, db, layer, scope, previous=None):
        # Only change rows that differ, including removals after a transfer.
        old = previous or Rows()
        for table, current, prior, keys in (
            ("entities", {(k,):v for k,v in self.entities.items()},
             {(k,):v for k,v in old.entities.items()}, "entity=?"),
            ("properties", {k:(v,) for k,v in self.properties.items()},
             {k:(v,) for k,v in old.properties.items()}, "entity=? AND property=?"),
            ("relationships", dict.fromkeys(self.relationships, ()),
             dict.fromkeys(old.relationships, ()), "entity=? AND relation=? AND target=?"),
        ):
            db.executemany(f"DELETE FROM {layer}_{table} WHERE {layer}_id=? AND {keys}",
                           [(scope,*k) for k in prior.keys()-current.keys()])
            db.executemany(f"INSERT OR REPLACE INTO {layer}_{table} VALUES (?,?,?,?)",
                           [(scope,*k,*v) for k,v in current.items() if prior.get(k)!=v])


def import_world(db, world_id, world):
    rows = Rows()
    items = world.get("items", {})
    features = world.get("features", {})
    for key, room in world["locations"].items():
        rows.add(key, "location", room["name"])
        rows.props(key, {k:v for k,v in room.items() if k not in ("name","hard_surfaces")})
        for destination in room.get("exits",[]):
            rows.relationships.add((key,"exit_to",destination))
        for surface, material in room.get("hard_surfaces", {}).items():
            # Keep the original room's surface IDs for existing authored links.
            # Other rooms expose the same local names without sharing material or location.
            surface_id = surface if key == world_id else f"{key}:{surface}"
            rows.add(surface_id, "surface", surface, key)
            rows.props(surface_id, {"material":material})
    for key, patron in world.get("_patrons", {}).items():
        rows.add(key, "patron", patron["name"])
        rows.props(key, {"discretionary":patron.get("discretionary", [])})
    for npc in world.get("npcs", []):
        rows.add(npc["id"], "npc", npc["name"], npc["location"])
        rows.props(npc["id"], {"acquainted":npc.get("acquainted", False)})
        for item, props in npc.get("agency",{}).get("equipment",{}).items():
            rows.add(item,"equipment",props["name"])
            rows.props(item,props)
            rows.relationships.add((item,"owned_by",npc["id"]))
            rows.relationships.add((npc["id"],"equipped",item))
        rows.props(npc["id"], {k:v for k,v in npc.items() if k not in ("id","name","location")})
    for key, feature in features.items():
        attachment = feature.get("attachment", {})
        where = attachment.get("location", feature.get("location", world_id))
        rows.add(key, "feature", items.get(key,key.replace("_"," ")), where)
        rows.props(key, {k:attachment[k] for k in ("material","condition") if k in attachment})
        if "integrity" in feature and (type(feature["integrity"]) is not int or not 0 <= feature["integrity"] <= 100):
            raise ValueError(f"Invalid integrity for {key}")
        notes = feature.get("discretionary", [])
        if not isinstance(notes, list) or not all(isinstance(note, str) for note in notes):
            raise ValueError(f"Invalid discretionary notes for {key}")
        rows.props(key, {k:feature[k] for k in ("integrity", "discretionary") if k in feature})
        if "surface" in feature:
            rows.props(key, {"material":feature["surface"], "condition":"sound"})
        if "discovery" in feature:
            rows.props(key, {"hidden":True})
        if "attached_to" in feature:
            rows.relationships.add((key,"attached_to",feature["attached_to"]))
    for key, name in items.items():
        if key not in features:
            rows.add(key,"item",name,world_id)
    for key, values in world.get("entity_facts", {}).items():
        if key not in rows.entities:
            raise ValueError(f"Unknown entity {key}")
        rows.props(key, values)
    if "player" in rows.entities:
        raise ValueError("The player ID is reserved for each save.")
    for _, _, target in rows.relationships:
        if target not in rows.entities:
            raise ValueError(f"Unknown relationship target {target}")
    # Earlier reloads could index each room as its own world. These are derived
    # definitions only. Rebuild this world's location namespaces together.
    for table in ("relationships","properties","entities"):
        db.executemany(f"DELETE FROM world_{table} WHERE world_id=?",
                       [(key,) for key in set(world["locations"]) | {world_id}])
    rows.write(db,"world",world_id)


def projection(state, changes=None):
    """Use the validated turn delta to skip unrelated object and actor records."""
    def entries(field):
        values = state.get(field, {})
        if changes is None:
            return values.items()
        keys = changes.get(field, {}).keys()
        if field in ("objects", "floor_locations"):
            # Both fields can supply the same located_in edge. Compare them together.
            keys = changes.get("objects", {}).keys() | changes.get("floor_locations", {}).keys()
        return ((key, values[key]) for key in keys if key in values)

    rows = Rows()
    here = state["location"]
    rows.add("player","player","Player",here)
    rows.props("player",{k:state[k] for k in ("health","max_health","silver")})
    for target, relation in entries("relationships"):
        rows.relationships.add(("player", relation, target))
    for actor, details in entries("npc_state"):
        rows.props(actor, details)
    for actor, hp in entries("actor_health"):
        rows.props(actor, {"health":hp, "condition":condition(hp)})
    for actor, destination in entries("actor_locations"):
        rows.relationships.add((actor,"located_in",destination))
    for key, location in entries("floor_locations"):
        rows.relationships.add((key,"located_in",location))
    for key, obj in entries("objects"):
        rows.add(key,"object",obj["name"],obj["location"])
        rows.props(key, {k:obj[k] for k in ("integrity","discretionary") if k in obj})
        rows.props(key,{**obj.get("properties",{}),"material":obj["material"],
                        "condition":obj["condition"],"source":obj["source"]})
    for flag, value in entries("flags"):
        if flag.startswith("unlocked:"):
            rows.props(flag.split(":",1)[1], {"locked":not value})
        rows.props("player",{"flag."+flag:value})
    for key, owner in entries("item_owners"):
        rows.props(key,{"owner":owner})
        if owner not in {"broken","unknown","floor","consumed"}:
            rows.relationships.add((key,"owned_by",owner))
    return rows


class Registry:
    def __init__(self, db, world_id, game_id):
        self.db, self.world_id, self.game_id = db, world_id, game_id

    def sync(self, state, previous=None, *, changes=None):
        if previous is not None and changes == {}:
            return
        prior = projection(previous, changes) if previous is not None else None
        projection(state, changes).write(self.db, "game", self.game_id, prior)

    def incoming(self, target, relation):
        # Check location overrides only for authored entities at this destination.
        rows = self.db.execute("""
            SELECT w.entity FROM world_relationships w
            WHERE w.world_id=? AND w.target=? AND w.relation=?
              AND (w.relation!='located_in' OR NOT EXISTS (
                   SELECT 1 FROM game_relationships g WHERE g.game_id=?
                   AND g.entity=w.entity AND g.relation='located_in'))
            UNION ALL
            SELECT entity FROM game_relationships WHERE game_id=? AND target=? AND relation=?
        """, (self.world_id, target, relation, self.game_id, self.game_id, target, relation))
        sources = {row[0] for row in rows}
        if relation == "attached_to":
            return {key for key, row in self.records(sources).items()
                    if (relation,target) in row["relationships"]}
        return sources

    def get_location_contents(self, location):
        return self.incoming(location, "located_in")

    def records(self, ids):
        result = {}
        if not ids:
            return result
        selected = json.dumps(sorted(ids))
        for layer, scope in (("world",self.world_id),("game",self.game_id)):
            for table in ("entities","properties","relationships"):
                for key, a, b in self.db.execute(
                        f"SELECT entity,{column_pair(table)} FROM {layer}_{table} "
                        f"WHERE {layer}_id=? AND entity IN (SELECT value FROM json_each(?))",
                        (scope, selected)):
                    record = result.setdefault(key,dict(id=key,properties={},relationships=[]))
                    if table == "entities":
                        record.update(kind=a,name=b)
                    elif table == "properties":
                        record["properties"][a] = json.loads(b)
                    else:
                        if layer=="game" and a=="located_in":
                            record["relationships"] = [edge for edge in record["relationships"] if edge[0]!=a]
                        record["relationships"].append((a,b))
        for record in result.values():
            if record["properties"].get("owner") in ("floor", "player", "broken") or any(
                    edge[0] == "owned_by" for edge in record["relationships"]):
                record["relationships"] = [edge for edge in record["relationships"] if edge[0]!="attached_to"]
        return result

    def rebuild(self, state):
        for table in ("relationships","properties","entities"):
            self.db.execute(f"DELETE FROM game_{table} WHERE game_id=?", (self.game_id,))
        self.sync(state)

    def get_relevant_context(self, world, state, action):
        """Local rules view. Perception still gates access to undiscovered features."""
        here = state["location"]
        held = set(state["inventory"])
        ids = self.get_location_contents(here) | {here} | held
        for actor, place in state.get("actor_locations",{}).items():
            if place==here:
                ids.add(actor)
            else:
                ids.discard(actor)
        for item, location in state.get("floor_locations",{}).items():
            home = world.get("features",{}).get(item,{}).get("attachment",{}).get("location")
            if here in (home,location):
                ids.add(item)
        # Player flags, relationships and dynamic props come from the current snapshot.
        # Reading them again would load distant state and stale pre-resolution records.
        records = self.records({k for k in ids if k != "player" and k not in state.get("objects", {})})
        room = dict(world["locations"][here])
        room.update({k:v for k,v in records[here]["properties"].items() if k in room})
        room["hard_surfaces"] = {r["name"]:r["properties"]["material"] for r in records.values()
                                 if r.get("kind") == "surface"}
        features = {}
        facts = {}
        npcs = []
        for key, record in records.items():
            props = record["properties"]
            kind = record.get("kind")
            if kind == "feature":
                feature = world["features"][key]
                origin = feature.get("attachment",{}).get("location",feature.get("location",self.world_id))
                if origin==here and state.get("floor_locations",{}).get(key,here)!=here:
                    if feature.get("after_pickup"):
                        features[key] = {"touch":feature["after_pickup"],"condition":feature["after_pickup"]}
                    continue
                if origin != here or feature.get("portable") and key in state["item_owners"]:
                    if key in held or state.get("floor_locations",{}).get(key)==here:
                        features[key] = {**{k:props[k] for k in ("integrity","discretionary","material") if k in props},
                                         "pickup_names":feature.get("pickup_names",[]),
                                         "condition":"Carried." if key in held else "On the floor."}
                    continue
                feature = {**feature, **{k:props[k] for k in ("integrity","discretionary") if k in props}}
                if "surface" in feature:
                    feature = dict(feature, surface=props["material"])
                if "attachment" in feature:
                    attachment = dict(feature["attachment"])
                    attachment.update({k:props[k] for k in ("material","condition") if k in props})
                    feature = dict(feature, attachment=attachment)
                features[key] = feature
            if kind == "npc":
                npc = dict(id=key, name=record["name"], location=here)
                npc.update({k:props[k] for k in ("unknown_name","acquainted") if k in props and props[k]})
                if "agency" in props:
                    npc.update({k:props[k] for k in ("agency","goal","personality") if k in props})
                names = (key.replace("_"," "),record["name"])
                if any(re.search(r"\b"+re.escape(n)+r"\b",action,re.I) for n in names):
                    npc.update({k:props[k] for k in ("personality","goal","knows") if k in props})
                npcs.append(npc)
            # Explicit public properties only. State-dependent fields are refreshed
            # from the provisional snapshot by Memory after resolution.
            if key in world.get("entity_facts",{}):
                facts[key] = {k:props[k] for k in world["entity_facts"][key]
                              if k in props and k != "author_only_secret"}
        if "_zone" in world:
            room["description"]=zone.description(state,{**world,"npcs":npcs,"features":features})
        if "_zone" in world and here == self.world_id and npcs:
            world = {**world, "opening":room["description"]}
        if "_zone" in world and here!=self.world_id:
            world = {**world, "layout":room["name"], "opening":room["description"],
                     "rules":["Stay in the resolved room. Only resolved moves change location. Respect guard disposition, inventory and the current room description."]}
        ids = {k for k in ids if state.get("floor_locations",{}).get(k,here)==here}
        return {**world, "locations":{here:room}, "features":features, "npcs":npcs,
                "items":{k:world["items"][k] for k in ids if k in world["items"]},
                "item_uses":{k:world["item_uses"][k] for k in ids if k in world.get("item_uses",{})},
                "entity_facts":facts}

    def get_entity(self, key):
        return self.records({key}).get(key)

    def get_property(self, key, prop, default=None):
        return (self.get_entity(key) or {}).get("properties",{}).get(prop,default)

    def get_relationships(self, key):
        return (self.get_entity(key) or {}).get("relationships",[])


def column_pair(table):
    return {"entities":"kind,name","properties":"property,value","relationships":"relation,target"}[table]
