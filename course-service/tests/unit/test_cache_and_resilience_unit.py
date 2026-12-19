import hashlib
import hmac
import time
from datetime import date
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from redis.exceptions import RedisError

from src.application.use_cases.cache_helpers import (
    deserialize_assignment,
    deserialize_course,
    deserialize_course_list,
    get_course_list_version,
    invalidate_course_cache,
    serialize_assignment,
    serialize_course,
    serialize_course_list,
)
from src.domain.entities import AssignmentEntity, CourseEntity, CourseStatus
from src.infrastructure.cache import (
    InMemoryCacheAdapter,
    InMemoryRateLimiter,
    NullCacheAdapter,
    RedisCacheAdapter,
    RedisRateLimiter,
)
from src.infrastructure.http import (
    CircuitBreaker,
    CircuitBreakerOpenError,
    CircuitBreakerState,
    HttpClientPolicy,
    ResilientHttpError,
    ResilientHttpxClient,
)
from src.web.dependencies import sign_webhook_payload

pytestmark = pytest.mark.unit


def test_serialize_and_deserialize_course_and_list():
    course = CourseEntity(
        title="Serialization Course Title",
        description="Course description with more than thirty two chars",
        teacher_id=uuid4(),
        status=CourseStatus.ACTIVE,
        version=2,
    )
    restored = deserialize_course(serialize_course(course))
    assert restored == course

    items, total = deserialize_course_list(serialize_course_list([course], 7))
    assert total == 7
    assert items == [course]


def test_serialize_and_deserialize_assignment():
    assignment = AssignmentEntity(
        title="Serialize Assignment",
        description="Assignment details",
        course_id=uuid4(),
        attempts_limit=6,
        date_start=date(2026, 9, 1),
        date_end=date(2026, 9, 30),
        materials_url="https://example.com/materials",
        version=3,
    )
    restored = deserialize_assignment(serialize_assignment(assignment))
    assert restored == assignment


@pytest.mark.asyncio
async def test_cache_helpers_with_none_cache():
    assert await get_course_list_version(None) == 0
    await invalidate_course_cache(None, uuid4())


@pytest.mark.asyncio
async def test_in_memory_cache_adapter_ttl_and_ops(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(
        "src.infrastructure.cache.redis_cache.time.monotonic", lambda: clock[0]
    )
    cache = InMemoryCacheAdapter()
    await cache.set("k1", "v1", ttl_seconds=10)
    assert await cache.get("k1") == "v1"

    clock[0] = 111.0
    assert await cache.get("k1") is None

    assert await cache.incr("counter") == 1
    assert await cache.incr("counter") == 2
    await cache.delete("counter")
    assert await cache.get("counter") is None


@pytest.mark.asyncio
async def test_null_cache_adapter_is_noop():
    cache = NullCacheAdapter()
    await cache.set("k", "v", ttl_seconds=10)
    assert await cache.get("k") is None
    await cache.delete("k")
    assert await cache.incr("k") == 0


@pytest.mark.asyncio
async def test_in_memory_rate_limiter_blocks_and_resets(monkeypatch):
    clock = [50.0]
    monkeypatch.setattr(
        "src.infrastructure.cache.rate_limiter.time.monotonic", lambda: clock[0]
    )
    monkeypatch.setattr(
        "src.infrastructure.cache.rate_limiter.time.time", lambda: clock[0]
    )
    limiter = InMemoryRateLimiter()
    allowed1, retry1 = await limiter.check_rate_limit("u1", limit=2, window_seconds=10)
    allowed2, retry2 = await limiter.check_rate_limit("u1", limit=2, window_seconds=10)
    allowed3, retry3 = await limiter.check_rate_limit("u1", limit=2, window_seconds=10)
    assert (allowed1, retry1) == (True, 0)
    assert (allowed2, retry2) == (True, 0)
    assert allowed3 is False and retry3 >= 1

    clock[0] = 61.0
    allowed4, retry4 = await limiter.check_rate_limit("u1", limit=2, window_seconds=10)
    assert (allowed4, retry4) == (True, 0)


@pytest.mark.asyncio
async def test_redis_cache_adapter_normal_and_fallback_on_error():
    mock_redis = AsyncMock()
    mock_redis.get.return_value = b"cached-value"
    mock_redis.incr.return_value = 3
    adapter = RedisCacheAdapter(mock_redis)

    assert await adapter.get("key") == "cached-value"
    await adapter.set("key", "value", ttl_seconds=30)
    mock_redis.set.assert_awaited_once_with("key", "value", ex=30)
    await adapter.delete()
    mock_redis.delete.assert_not_awaited()
    await adapter.delete("key")
    mock_redis.delete.assert_awaited_once_with("key")
    assert await adapter.incr("ver") == 3

    mock_redis.get.side_effect = RedisError("down")
    mock_redis.set.side_effect = RedisError("down")
    mock_redis.delete.side_effect = RedisError("down")
    mock_redis.incr.side_effect = RedisError("down")

    assert await adapter.get("key") is None
    await adapter.set("key", "value", ttl_seconds=10)
    await adapter.delete("key")
    assert await adapter.incr("ver") == 0


@pytest.mark.asyncio
async def test_redis_rate_limiter_normal_and_fail_open():
    mock_redis = AsyncMock()
    mock_redis.incr.side_effect = [1, 2, 3]
    mock_redis.ttl.return_value = 25
    limiter = RedisRateLimiter(mock_redis)

    assert await limiter.check_rate_limit("c1", limit=2, window_seconds=60) == (True, 0)
    mock_redis.expire.assert_awaited_once()
    assert await limiter.check_rate_limit("c1", limit=2, window_seconds=60) == (True, 0)
    assert await limiter.check_rate_limit("c1", limit=2, window_seconds=60) == (
        False,
        25,
    )

    mock_redis.incr.side_effect = RedisError("down")
    assert await limiter.check_rate_limit("c1", limit=2, window_seconds=60) == (True, 0)


def test_circuit_breaker_full_state_machine(monkeypatch):
    clock = [10.0]
    monkeypatch.setattr(
        "src.infrastructure.http.resilience.time.monotonic", lambda: clock[0]
    )
    cb = CircuitBreaker(
        failure_threshold=2, recovery_timeout=5.0, half_open_max_calls=1
    )
    assert cb.state == CircuitBreakerState.CLOSED
    assert cb.allow_request() is True

    cb.record_failure()
    assert cb.state == CircuitBreakerState.CLOSED
    cb.record_failure()
    assert cb.state == CircuitBreakerState.OPEN
    assert cb.allow_request() is False

    clock[0] = 16.0
    assert cb.state == CircuitBreakerState.HALF_OPEN
    assert cb.allow_request() is True
    assert cb.allow_request() is False

    cb.record_failure()
    assert cb.state == CircuitBreakerState.OPEN

    clock[0] = 22.0
    assert cb.allow_request() is True
    cb.record_success()
    assert cb.state == CircuitBreakerState.CLOSED


@pytest.mark.asyncio
async def test_resilient_httpx_client_retries_503_then_succeeds():
    attempts = 0

    def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        assert request.headers.get("Idempotency-Key") == "idem-1"
        if attempts == 1:
            return httpx.Response(503)
        return httpx.Response(200, json={"ok": True})

    policy = HttpClientPolicy(
        base_url="http://mock.local",
        max_retries=2,
        retry_backoff_base=0.0,
        retry_jitter=0.0,
    )
    async with ResilientHttpxClient(
        policy, transport=httpx.MockTransport(_handler)
    ) as client:
        res = await client.request("GET", "/health", idempotency_key="idem-1")
        assert res.status_code == 200
        assert attempts == 2


@pytest.mark.asyncio
async def test_resilient_httpx_client_404_no_retry_and_open_circuit():
    attempts = 0

    def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(404)

    policy = HttpClientPolicy(
        base_url="http://mock.local",
        max_retries=3,
        retry_backoff_base=0.0,
        retry_jitter=0.0,
        circuit_breaker_threshold=1,
    )
    async with ResilientHttpxClient(
        policy, transport=httpx.MockTransport(_handler)
    ) as client:
        with pytest.raises(ResilientHttpError) as exc:
            await client.request("GET", "/missing")
        assert exc.value.status_code == 404
        assert attempts == 1
        assert client.circuit_breaker.state == CircuitBreakerState.CLOSED

        client.circuit_breaker.record_failure()
        with pytest.raises(CircuitBreakerOpenError):
            await client.request("GET", "/missing")
        assert attempts == 1


def test_sign_webhook_payload_matches_hmac_sha256():
    secret = "test-secret"
    ts = int(time.time())
    body = b'{"event_id":"abc"}'
    expected_digest = hmac.new(
        secret.encode("utf-8"), f"{ts}.".encode("utf-8") + body, hashlib.sha256
    ).hexdigest()
    assert sign_webhook_payload(secret, ts, body) == f"sha256={expected_digest}"
