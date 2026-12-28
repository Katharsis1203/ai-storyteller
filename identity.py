"""Project private NPC identities into player-facing text and structured data."""
import re


def acquainted(npc, state):
    record = state.get("npc_state", {}).get(npc["id"], {})
    return record.get("acquainted", npc.get("acquainted", False))


class IdentityView:
    """Keep canonical identifiers in storage. Mask both names and name-bearing IDs."""
    def __init__(self, world, state):
        self.labels = {}
        self.ids = {}
        for index, npc in enumerate(world.get("npcs", []), 1):
            if acquainted(npc, state):
                continue
            label = npc.get("unknown_name", "the stranger")
            key = npc["id"]
            alias = "person_" + str(index)
            self.ids[key.casefold()] = alias
            self.labels[npc["name"].casefold()] = label
            self.labels[key.casefold()] = label
        words = sorted(self.labels, key=len, reverse=True)
        self.pattern = re.compile(r"(?<![^\W_])(?:" + "|".join(map(re.escape, words)) +
                                  r")(?![^\W_])", re.I) if words else None

    def text(self, value):
        if not self.pattern:
            return value

        def substitute(match):
            name = match[0].casefold()
            if name in self.ids and (match[0] == name or
                    value[match.end():match.end()+1] == "_" or
                    (match.start() and value[match.start()-1] == "_")):
                return self.ids[name]
            label = self.labels[name]
            return label[0].upper() + label[1:] if match.start() == 0 else label
        return self.pattern.sub(substitute, value)

    def project(self, value):
        if not self.pattern:
            return value
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, dict):
            return {self.text(k):self.project(v) for k,v in value.items()}
        if isinstance(value, (tuple,list)):
            return [self.project(v) for v in value]
        return value
