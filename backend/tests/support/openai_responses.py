"""Responses API replies for the gateway's mock HTTP transport, and what official OpenAI requests carry."""

import json

import httpx

#: The reasoning effort a request to each curated official OpenAI model carries for each `llm.thinking` setting:
#: none for the provider's default, and with thinking off the least the model accepts.
REASONING_EFFORT: dict[str, dict[bool | None, str | None]] = {
    "gpt-6.1-sol": {None: None, True: "medium", False: "low"},
    "gpt-6-astra": {None: None, True: "medium", False: "low"},
    "gpt-6-luna": {None: None, True: "medium", False: "none"},
}
THINKING = (None, True, False)
THINKING_IDS = ("provider-default", "thinking-on", "thinking-off")


def function_call(name: str, arguments: dict) -> dict:
    return {
        "type": "function_call",
        "id": f"fc_{name}",
        "call_id": f"call_{name}",
        "name": name,
        "arguments": json.dumps(arguments),
        "status": "completed",
    }


def responses_reply(body: dict, item: str | dict) -> httpx.Response:
    if isinstance(item, str):
        item = {
            "type": "message",
            "id": "msg_test",
            "role": "assistant",
            "status": "completed",
            "content": [{"type": "output_text", "text": item, "annotations": []}],
        }
    output = [item]
    if item["type"] == "function_call":
        output.insert(
            0,
            {
                "type": "reasoning",
                "id": f"rs_{item['name']}",
                "summary": [],
                "encrypted_content": "opaque-test-signature",
            },
        )
    response = {
        "id": "resp_test",
        "object": "response",
        "created_at": 1700000000,
        "model": body["model"],
        "status": "completed",
        "output": output,
        "usage": {
            "input_tokens": 120,
            "input_tokens_details": {"cached_tokens": 80},
            "output_tokens": 9,
            "output_tokens_details": {"reasoning_tokens": 2},
            "total_tokens": 129,
        },
    }
    if not body.get("stream"):
        return httpx.Response(200, json=response)

    events = [
        {"type": "response.created", "response": {**response, "status": "in_progress", "usage": None, "output": []}}
    ]
    index = len(output) - 1
    position = {"item_id": item["id"], "output_index": index}
    if item["type"] == "function_call":
        events.extend(
            [
                {
                    "type": "response.output_item.added",
                    "output_index": 0,
                    "item": {**output[0], "encrypted_content": None},
                },
                {"type": "response.output_item.done", "output_index": 0, "item": output[0]},
                {
                    "type": "response.output_item.added",
                    "output_index": index,
                    "item": {**item, "status": "in_progress", "arguments": ""},
                },
                {"type": "response.function_call_arguments.delta", **position, "delta": item["arguments"]},
                {
                    "type": "response.function_call_arguments.done",
                    **position,
                    "name": item["name"],
                    "arguments": item["arguments"],
                },
            ]
        )
    else:
        text = item["content"][0]["text"]
        events.extend(
            [
                {
                    "type": "response.output_item.added",
                    "output_index": 0,
                    "item": {**item, "status": "in_progress", "content": []},
                },
                {"type": "response.output_text.delta", **position, "content_index": 0, "delta": text[:3]},
                {"type": "response.output_text.delta", **position, "content_index": 0, "delta": text[3:]},
                {"type": "response.output_text.done", **position, "content_index": 0, "text": text},
            ]
        )
    events.extend(
        [
            {"type": "response.output_item.done", "output_index": index, "item": item},
            {"type": "response.completed", "response": response},
        ]
    )
    data = "".join(
        f"event: {e['type']}\ndata: {json.dumps(dict(e, sequence_number=i))}\n\n" for i, e in enumerate(events)
    )
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=data)
