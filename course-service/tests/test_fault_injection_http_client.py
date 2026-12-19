import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from uuid import uuid4

import httpx
import pytest

from src.infrastructure import (
    CircuitBreakerOpenError,
    CircuitBreakerState,
    ExternalPlagiarismAdapter,
    ExternalVerificationAdapter,
    HttpClientPolicy,
    ResilientHttpError,
    ResilientHttpxClient,
)
from src.web.middleware import request_id_ctx


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@contextmanager
def _run_fault_server():
    port = _find_free_port()
    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        f"{os.getcwd()}{os.pathsep}{existing_pp}" if existing_pp else os.getcwd()
    )
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "tests.fault_server:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "error",
        ],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10.0
    ready = False
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            break
        try:
            with httpx.Client(timeout=0.5) as probe:
                res = probe.get(f"{base_url}/")
                if res.status_code == 200:
                    ready = True
                    break
        except httpx.HTTPError:
            time.sleep(0.1)
    if not ready:
        proc.terminate()
        _, err_bytes = proc.communicate(timeout=5)
        err_text = err_bytes.decode("utf-8", errors="replace")
        raise RuntimeError(f"Fault injection server failed to start: {err_text}")

    try:
        yield base_url, proc
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)
        elif proc.stderr is not None:
            proc.stderr.close()


@pytest.fixture
def fault_server_url():
    with _run_fault_server() as (base_url, _):
        yield base_url


@pytest.mark.integration
@pytest.mark.asyncio
async def test_client_handles_success_and_propagates_request_id(fault_server_url):
    policy = HttpClientPolicy(
        base_url=fault_server_url,
        timeout=2.0,
        max_retries=1,
    )
    rid = str(uuid4())
    token = request_id_ctx.set(rid)
    try:
        async with ResilientHttpxClient(policy) as client:
            res = await client.request("GET", "/", params={"status_code": 200})
            assert res.status_code == 200
            assert res.request.headers.get("X-Request-ID") == rid
    finally:
        request_id_ctx.reset(token)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_client_retries_500_and_does_not_retry_400(fault_server_url):
    policy = HttpClientPolicy(
        base_url=fault_server_url,
        timeout=2.0,
        max_retries=2,
        retry_backoff_base=0.02,
        retry_jitter=0.0,
        circuit_breaker_threshold=5,
    )
    async with ResilientHttpxClient(policy) as client:
        with pytest.raises(ResilientHttpError) as exc_500:
            await client.request("GET", "/", params={"status_code": 500})
        assert exc_500.value.status_code == 500

        with pytest.raises(ResilientHttpError) as exc_400:
            await client.request("GET", "/", params={"status_code": 400})
        assert exc_400.value.status_code == 400
        assert client.circuit_breaker.state == CircuitBreakerState.CLOSED


@pytest.mark.integration
@pytest.mark.asyncio
async def test_client_handles_delay_timeout(fault_server_url):
    policy = HttpClientPolicy(
        base_url=fault_server_url,
        connect_timeout=0.5,
        timeout=0.25,
        max_retries=1,
        retry_backoff_base=0.02,
        retry_jitter=0.0,
    )
    async with ResilientHttpxClient(policy) as client:
        with pytest.raises(ResilientHttpError) as exc:
            await client.request("GET", "/", params={"delay": 1})
        assert isinstance(exc.value.cause, httpx.TimeoutException)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_client_handles_broken_content_and_broken_stream(fault_server_url):
    policy = HttpClientPolicy(
        base_url=fault_server_url,
        timeout=2.0,
        max_retries=1,
        retry_backoff_base=0.02,
        retry_jitter=0.0,
    )
    async with ResilientHttpxClient(policy) as client:
        with pytest.raises(ResilientHttpError) as exc_content:
            await client.request("GET", "/", params={"broken_content": "true"})
        assert isinstance(exc_content.value.cause, httpx.TransportError)

        with pytest.raises(ResilientHttpError) as exc_stream:
            await client.request(
                "GET",
                "/",
                params={"broken_stream": "true", "delay": 0.05},
            )
        assert isinstance(
            exc_stream.value.cause, (httpx.TransportError, httpx.TimeoutException)
        )


@pytest.mark.system
@pytest.mark.asyncio
async def test_client_handles_external_process_crash():
    with _run_fault_server() as (base_url, _):
        policy = HttpClientPolicy(
            base_url=base_url,
            timeout=1.5,
            max_retries=1,
            retry_backoff_base=0.02,
            retry_jitter=0.0,
        )
        async with ResilientHttpxClient(policy) as client:
            with pytest.raises(ResilientHttpError):
                await client.request("GET", "/", params={"bet_on_fail": 1.0})


@pytest.mark.system
@pytest.mark.asyncio
async def test_client_handles_external_graceful_shutdown():
    with _run_fault_server() as (base_url, proc):
        policy = HttpClientPolicy(
            base_url=base_url,
            timeout=1.5,
            max_retries=1,
            retry_backoff_base=0.02,
            retry_jitter=0.0,
        )
        async with ResilientHttpxClient(policy) as client:
            try:
                res = await client.request(
                    "GET", "/", params={"shutdown": "true", "delay": 0.05}
                )
                assert res.status_code == 200
            except ResilientHttpError:
                pass

            proc.wait(timeout=5)
            assert proc.poll() is not None

            with pytest.raises(ResilientHttpError):
                await client.request("GET", "/", params={"status_code": 200})


@pytest.mark.integration
@pytest.mark.asyncio
async def test_circuit_breaker_opens_and_recovers(fault_server_url):
    policy = HttpClientPolicy(
        base_url=fault_server_url,
        timeout=1.0,
        max_retries=0,
        circuit_breaker_threshold=2,
        circuit_breaker_recovery_seconds=0.15,
    )
    async with ResilientHttpxClient(policy) as client:
        for _ in range(2):
            with pytest.raises(ResilientHttpError):
                await client.request("GET", "/", params={"status_code": 500})

        assert client.circuit_breaker.state == CircuitBreakerState.OPEN
        with pytest.raises(CircuitBreakerOpenError):
            await client.request("GET", "/", params={"status_code": 200})

        await asyncio.sleep(0.2)
        assert client.circuit_breaker.state == CircuitBreakerState.HALF_OPEN
        res = await client.request("GET", "/", params={"status_code": 200})
        assert res.status_code == 200
        assert client.circuit_breaker.state == CircuitBreakerState.CLOSED


@pytest.mark.integration
@pytest.mark.asyncio
async def test_bulkhead_limits_concurrent_requests(fault_server_url):
    policy = HttpClientPolicy(
        base_url=fault_server_url,
        timeout=2.0,
        concurrency_limit=2,
        max_retries=0,
    )
    async with ResilientHttpxClient(policy) as client:
        started = time.monotonic()
        tasks = [
            client.request("GET", "/", params={"delay": 0.2}) for _ in range(4)
        ]
        results = await asyncio.gather(*tasks)
        elapsed = time.monotonic() - started

    assert all(r.status_code == 200 for r in results)
    assert elapsed >= 0.35


@pytest.mark.unit
@pytest.mark.asyncio
async def test_acl_adapters_translate_responses_and_failures():
    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/verifications":
            return httpx.Response(
                202,
                content=json.dumps({"job_id": "job-123", "status": "PROCESSING"}),
                headers={"Content-Type": "application/json"},
            )
        return httpx.Response(503)

    transport = httpx.MockTransport(_handler)
    ver_client = ResilientHttpxClient(
        HttpClientPolicy(base_url="http://coordinator.local", max_retries=0),
        transport=transport,
    )
    plag_client = ResilientHttpxClient(
        HttpClientPolicy(base_url="http://plagiarism.local", max_retries=0),
        transport=transport,
    )

    try:
        ver_adapter = ExternalVerificationAdapter(ver_client)
        ver_res = await ver_adapter.verify_submission(
            uuid4(), "https://github.com/student/repo"
        )
        assert ver_res == {
            "status": "PROCESSING",
            "processed": True,
            "external_job_id": "job-123",
        }

        plag_adapter = ExternalPlagiarismAdapter(plag_client)
        plag_res = await plag_adapter.check_submission(
            uuid4(), "https://github.com/student/repo"
        )
        assert plag_res["status"] == "DEGRADED"
        assert plag_res["degraded"] is True
        assert plag_res["similarity"] is None
    finally:
        await ver_client.aclose()
        await plag_client.aclose()
