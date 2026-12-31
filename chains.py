"""Depth-first execution of backend-generated requests on a provisional turn."""
from copy import deepcopy


class RequestChain:
    def __init__(self, max_depth=6, max_requests=48):
        self.max_depth = max_depth
        self.max_requests = max_requests
        self.roots = []
        self.stack = []
        self.count = 0

    def publish(self, **values):
        """Expose backend-computed values only to descendants of this request."""
        if not self.stack:
            raise ValueError("No active request.")
        outputs = self.stack[-1][1].setdefault("outputs", {})
        if outputs.keys() & values.keys():
            raise ValueError("A published value cannot be replaced.")
        outputs.update(deepcopy(values))

    def inherit(self, name):
        """Read from the nearest publishing ancestor and record provenance."""
        for _, ancestor in reversed(self.stack[:-1]):
            if name in ancestor.get("outputs", {}):
                value = ancestor["outputs"][name]
                node = self.stack[-1][1]
                node.setdefault("inherited", {})[name] = {"source":ancestor["id"], "value":deepcopy(value)}
                return deepcopy(value)
        raise ValueError(f"No ancestor supplied {name}.")

    def run(self, request, handler):
        """Run one request. Its handler may synchronously dispatch child requests."""
        if len(self.stack) >= self.max_depth:
            raise ValueError("Request chain depth exceeded.")
        if self.count >= self.max_requests:
            raise ValueError("Turn request limit exceeded.")
        if any(request == parent_key for parent_key, _ in self.stack):
            raise ValueError("Circular request chain.")
        siblings = self.stack[-1][1]["children"] if self.stack else self.roots
        if any(node["request"] == request for node in siblings):
            raise ValueError("Duplicate generated request." if self.stack else "Duplicate action in one batch.")
        self.count += 1
        node = {"id":self.count, "request":request, "children":[], "status":"pending"}
        siblings.append(node)
        self.stack.append((deepcopy(request),node))
        try:
            result = handler(node)
            node["status"] = "resolved"
            return result
        except ValueError as exc:
            node.update(status="blocked",message=str(exc))
            raise
        finally:
            self.stack.pop()


def tree_lines(nodes, depth=0):
    for node in nodes:
        label=node["request"]["type"].replace("_"," ")
        values = [f"{k} {v}" for k,v in node.get("outputs",{}).items()]
        values += [f"{k} {v['value']} from #{v['source']}" for k,v in node.get("inherited",{}).items()]
        suffix = " · " + ", ".join(values) if values else ""
        yield "  "*depth + f"{node['id']}. {label} — {node.get('message',node['status'])}{suffix}"
        yield from tree_lines(node["children"],depth+1)
