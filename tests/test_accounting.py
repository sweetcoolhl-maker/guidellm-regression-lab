"""Run inside a GuideLLM development checkout. No network or model required."""

import asyncio
import json
import os
import time

import pytest
from guidellm.backends.openai.request_handlers.completions import (
    TextCompletionsRequestHandler,
)
from guidellm.scheduler.dag import DAGExecutionState
from guidellm.schemas import (
    ConversationGraph,
    ConversationNode,
    GenerationRequest,
    GenerationRequestArguments,
    RequestInfo,
)
from tests.unit.scheduler.test_worker import (
    TestWorkerProcessSessionCap as WorkerFactory,
)


@pytest.mark.parametrize("reason", ["abort", "length", "stop", None])
def test_stream(reason):
    handler = TextCompletionsRequestHandler()
    for frame in [
        {"choices": [{"index": 0, "text": "a b c", "finish_reason": reason}]},
        {
            "choices": [],
            "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15},
        },
    ]:
        handler.add_streaming_line("data: " + json.dumps(frame))
    handler.add_streaming_line("data: [DONE]")
    response = handler.compile_streaming(
        GenerationRequest(), GenerationRequestArguments()
    )
    if reason == "abort" and os.environ.get("EXPECT_ABORT") in {"1", "1726"}:
        with pytest.raises(ValueError, match="finish_reason='abort'") as exc:
            handler.post_validation(response)
        if os.environ.get("EXPECT_ABORT") == "1":
            assert exc.value.response is response
    else:
        handler.post_validation(response)
    assert response.text == "a b c"
    assert response.output_metrics.text_tokens == 3


@pytest.mark.asyncio
async def test_parallel_failure():
    worker = WorkerFactory()._users_worker(session_limit=1)
    ids = ["left", "right"]
    graph = ConversationGraph(
        graph_id="demo",
        nodes={i: ConversationNode(node_id=i, agent_id=i, request=i) for i in ids},
        edges=[],
        request_infos={i: RequestInfo(request_id=i, node_id=i) for i in ids},
    )
    worker.turns_queue.append(DAGExecutionState(graph))
    entered, failed = asyncio.Event(), asyncio.Event()
    terminal = []

    async def resolve(request, info, history):
        if request == "left":
            await entered.wait()
            raise RuntimeError("controlled failure")
        entered.set()
        await failed.wait()
        yield "complete", info

    def record(item, timeout=None):
        response, _, info = item
        if info.status in {"completed", "cancelled", "errored"}:
            terminal.append((info.request_id, info.status, response, info.error))
        if info.status == "errored":
            failed.set()

    worker.backend.resolve = resolve
    worker.messaging.put_sync = record
    await asyncio.wait_for(
        asyncio.gather(*(worker._process_next_graph_node(time.time()) for _ in ids)), 5
    )
    print(terminal)
    expected = [("left", "errored", None, "RuntimeError('controlled failure')")]
    stale = None
    if os.environ.get("EXPECT_SCHEDULER") != "1":
        stale = "Request was cancelled"
        expected.append(("right", "cancelled", None, stale))
    expected.append(("right", "completed", "complete", stale))
    assert terminal == expected
