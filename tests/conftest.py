"""Shared helpers for the chain tests: a scripted fake model.

No API key needed: FakeClient plays the LLM. The tools under the loop
are the real ones (CadQuery, Gmsh, ccx, the college).
"""
import json


class FakeClient:
    """Pops one scripted assistant message per call; then stays silent."""

    def __init__(self, script):
        self.script = list(script)
        self.requests = []

    def chat_complete(self, model, messages, tools):
        self.requests.append([dict(m) for m in messages])
        if self.script:
            return self.script.pop(0)
        return {"role": "assistant", "content": "I give up.", "tool_calls": []}


def call(name, arguments=None):
    """One scripted assistant message carrying a single tool call."""
    return {"role": "assistant", "content": "",
            "tool_calls": [{"id": f"call_{name}", "type": "function",
                            "function": {"name": name,
                                         "arguments": json.dumps(arguments or {})}}]}
