import asyncio
import os
import random
import signal
import sys
import time

from fastapi import FastAPI, Query, Response
from fastapi.responses import StreamingResponse

app = FastAPI()


async def not_stable_stream(delay: float):
    yield b"1" * 1_000
    yield b"2" * 1_000
    await asyncio.sleep(delay)
    raise ConnectionResetError
    yield b"3" * 1_000
    yield b"4" * 1_000


@app.get("/")
async def unstable_endpoint(
    status_code: int = Query(default=200),
    delay: float | None = Query(default=None),
    bet_on_fail: float | None = Query(default=None),
    broken_content: bool = Query(default=False),
    broken_stream: bool = Query(default=False),
    shutdown: bool = Query(default=False),
):
    if delay:
        time.sleep(delay)
    if bet_on_fail:
        if random.random() < bet_on_fail:
            sys.exit()
    if broken_content:
        return Response(status_code=status_code, headers={"Content-Length": "1"})
    if broken_stream:
        return StreamingResponse(not_stable_stream(delay or 0.05))
    if shutdown:
        await asyncio.sleep(delay or 0.05)
        os.kill(os.getpid(), signal.SIGTERM)
    return Response(status_code=status_code)
