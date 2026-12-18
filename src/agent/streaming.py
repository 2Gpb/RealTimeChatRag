import asyncio
import json

from fastapi import Response
from fastapi.responses import JSONResponse

from src.agent.schemas import AgentError


async def until_disconnect(receive, operation):
    async def watch():
        while (await receive())["type"] != "http.disconnect":
            pass

    worker = asyncio.create_task(operation)
    watcher = asyncio.create_task(watch())
    try:
        done, _ = await asyncio.wait(
            (worker, watcher), return_when=asyncio.FIRST_COMPLETED
        )
        if worker in done:
            return worker.result()
        raise asyncio.CancelledError
    finally:
        worker.cancel()
        watcher.cancel()
        await asyncio.gather(worker, watcher, return_exceptions=True)


class EventStream(Response):
    media_type = "text/event-stream"

    def __init__(self, process):
        self.process = process
        self.status_code = 200
        self.background = None
        self.init_headers({"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    async def __call__(self, scope, receive, send):
        started = False

        async def send_chunk(message):
            try:
                await send(message)
            except OSError as exc:
                raise asyncio.CancelledError from exc

        async def emit(event, data):
            nonlocal started
            if not started:
                await send_chunk(
                    {
                        "type": "http.response.start",
                        "status": 200,
                        "headers": self.raw_headers,
                    }
                )
                started = True
            body = f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
            await send_chunk(
                {"type": "http.response.body", "body": body.encode(), "more_body": True}
            )

        try:
            answer = await until_disconnect(receive, self.process(emit))
            await emit("completed", answer.model_dump(mode="json", exclude={"text"}))
        except AgentError as error:
            if not started:
                return await JSONResponse(
                    {"detail": error.code}, status_code=error.status
                )(scope, receive, send)
            await emit(
                "error", {"detail": error.code, "request_id": str(error.request_id)}
            )
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise
            return
        await send({"type": "http.response.body", "body": b""})
