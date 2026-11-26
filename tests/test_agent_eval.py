"""The agent eval loop and scoring, with a scripted fake model (no API calls)."""

import asyncio
from types import SimpleNamespace

from erp_copilot.agent_eval import run_case, score


def text(t):
    return SimpleNamespace(type="text", text=t)


def tool_use(id_, name, input_):
    return SimpleNamespace(type="tool_use", id=id_, name=name, input=input_)


class FakeMessages:
    def __init__(self, script):
        self.script, self.calls = list(script), []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(content=self.script.pop(0))


class FakeServer:
    def __init__(self):
        self.calls = []

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        return SimpleNamespace(
            structured_content={
                "results": [{"citation": "[Returns & RMA Policy, p. 2]", "text": "A 15% restocking fee applies."}]
            },
            content=[],
            is_error=False,
        )


def test_run_case_executes_tool_calls_and_scores_answer():
    client = SimpleNamespace(
        messages=FakeMessages(
            [
                [text("Let me check the policy."), tool_use("t1", "search_documents", {"query": "restocking fee"})],
                [text("Yes: a 15% restocking fee applies to unused returns [Returns & RMA Policy, p. 2].")],
            ]
        )
    )
    server = FakeServer()
    case = {
        "id": "A03",
        "question": "Is there a restocking fee?",
        "expected_tools": ["search_documents"],
        "must_mention_any": ["15%"],
        "must_cite": {"title_contains": "Returns", "page": 2},
    }
    result = asyncio.run(run_case(client, server, "fake-model", [], case))
    assert server.calls == [("search_documents", {"query": "restocking fee"})]
    assert result["tools_used"] == ["search_documents"]
    assert result["passed"], result["checks"]
    conversation = client.messages.calls[1]["messages"]  # user, assistant(tool_use), user(tool_result), ...
    assert conversation[1]["content"][1] == {
        "type": "tool_use",
        "id": "t1",
        "name": "search_documents",
        "input": {"query": "restocking fee"},
    }
    assert conversation[2]["content"][0]["type"] == "tool_result"
    assert conversation[2]["content"][0]["tool_use_id"] == "t1"


def test_score_flags_missing_tool_and_citation():
    case = {
        "expected_tools": ["search_documents"],
        "must_mention_any": ["Finance Manager"],
        "must_cite": {"title_contains": "Credit", "page": 3},
    }
    result = score(case, used=[], answer="The Finance Manager approves it.")
    assert result["checks"] == {"tools": False, "mentions": True, "citation": False}
    assert not result["passed"]
