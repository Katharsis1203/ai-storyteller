"""Build local context before interpretation and refresh it after provisional changes."""
from dataclasses import dataclass

import experience
import situation
import zone
from identity import IdentityView
from memory import Memory, local_history, scene_history
from objects import item_key, player_claims, reserved
from perception import known_features
from registry import Registry
from settings import WORLDS
from storage import require_revision, transaction


def _room(db, game_id, state, action):
    world = WORLDS[state["location"]]
    registry = Registry(db, world["initial_state"]["location"], game_id)
    return registry.get_relevant_context(world, state, action)


@dataclass
class Scene:
    world: dict
    known: set
    memory: Memory

    @classmethod
    def load(cls, attempt):
        game, request = attempt.game, attempt.request
        game_id, state = game["id"], game["state"]
        known = known_features(game)
        live = attempt.data["mode"] == "groq"
        recent = [record["outcomes"] for record in game["recent"]]
        with transaction() as db:
            require_revision(db, game_id, request.revision)
            world = _room(db, game_id, state, request.action)
            if request.action.lower().startswith("/reaction "):
                game["reactions"] = zone.reaction_options(game["recent"][:3], world, state)
            scope = situation.scope(world, state, known)
            entries = situation.recall(db, game_id, scope, action="" if request.queue else request.action)
            if live and not attempt.confirmed:
                world["_views"] = {
                    npc["id"]: view for npc in zone.actors(world, state)
                    if (view := experience.recall(db, game_id, npc["id"]))
                }
        if live and world.get("npcs"):
            world["_scene_history"] = scene_history(game["messages"], recent)
        scene = cls.from_history(world, state, known, game["messages"], recent, entries)
        attempt.trace["memory_sources"] = scene.memory.sources
        return scene

    @classmethod
    def from_history(cls, world, state, known, messages, recent, entries):
        """Give the reader and rule checks the same local, grounded props."""
        memory = Memory(world, state, known, local_history(messages, recent))
        world = dict(world)
        entries = [s for s in entries if memory.consistent_with_backend(s["detail"])]
        world.update(
            _situation=entries,
            _props={item_key(s["prop"]["name"]): s["prop"] for s in entries if "prop" in s},
            _reserved_items=reserved(WORLDS[state["location"]]),
            _player_claims=player_claims(memory.history),
            _local_prose=memory.narration,
            _recent_narration=memory.narration,
            _player_introduced=memory.introduced,
            _facts=memory.facts,
        )
        return cls(world, known, memory)

    def after(self, attempt, resolution):
        game, request = attempt.game, attempt.request
        state = resolution.state
        destination = state["location"]
        moved = destination != game["state"]["location"]
        world = self.world
        visible = self.known | {k for o in resolution.outcomes for k in o.get("discoveries", [])}
        view = IdentityView(WORLDS[destination], state)
        aliases = {}
        live = attempt.data["mode"] == "groq" and not any(o["status"] == "blocked" for o in resolution.outcomes)
        refresh = moved or ("_zone" in world and state != game["state"])
        if refresh or live:
            with transaction() as db:
                require_revision(db, game["id"], request.revision)
                if refresh:
                    world = _room(db, game["id"], state, request.action)
                if live:
                    entities = situation.scope(world, state, visible)
                    aliases = {view.text(k): k for k in sorted(entities)}
                    entries = world.get("_situation", [])
                    if refresh or visible != self.known or state != game["state"]:
                        entries = situation.recall(db, game["id"], entities, action=request.action)
                    world = {
                        **world, "_situation_entities": sorted(entities),
                        "_situation": [s for s in entries if "prop" not in s or
                                       item_key(s["prop"]["name"]) not in state["objects"]],
                    }
        if moved:
            last = resolution.outcomes[-1]
            last["message"] += " " + world["locations"][destination]["description"]
            last["discretionary"] = last["message"]
        return ResolvedScene(world, visible, view, aliases)


@dataclass
class ResolvedScene:
    world: dict
    visible: set
    view: IdentityView
    aliases: dict
