import time
from enum import Enum
from typing import Optional


class CircuitBreakerState(str, Enum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


class ResilientHttpError(Exception):
    """Базовая ошибка отказоустойчивого HTTP-клиента"""

    def __init__(
        self,
        message: str,
        *,
        status_code: Optional[int] = None,
        cause: Optional[BaseException] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.cause = cause


class CircuitBreakerOpenError(ResilientHttpError):
    """Ошибка быстрого отказа при разомкнутом Circuit Breaker"""


class CircuitBreaker:
    """Автомат состояний Circuit Breaker для защиты от каскадных сбоев"""

    def __init__(
        self,
        *,
        failure_threshold: int = 5,
        recovery_timeout: float = 30.0,
        half_open_max_calls: int = 1,
    ) -> None:
        self._failure_threshold = max(1, failure_threshold)
        self._recovery_timeout = max(0.0, recovery_timeout)
        self._half_open_max_calls = max(1, half_open_max_calls)

        self._state = CircuitBreakerState.CLOSED
        self._failure_count = 0
        self._opened_at = 0.0
        self._half_open_calls = 0

    @property
    def state(self) -> CircuitBreakerState:
        if (
            self._state == CircuitBreakerState.OPEN
            and (time.monotonic() - self._opened_at) >= self._recovery_timeout
        ):
            self._state = CircuitBreakerState.HALF_OPEN
            self._half_open_calls = 0
        return self._state

    def allow_request(self) -> bool:
        """Проверяет допустимость выполнения запроса в текущем состоянии"""
        current = self.state
        if current == CircuitBreakerState.CLOSED:
            return True
        if current == CircuitBreakerState.OPEN:
            return False
        if self._half_open_calls < self._half_open_max_calls:
            self._half_open_calls += 1
            return True
        return False

    def record_success(self) -> None:
        """Фиксирует успешный ответ и переводит автомат в CLOSED"""
        self._state = CircuitBreakerState.CLOSED
        self._failure_count = 0
        self._half_open_calls = 0

    def record_failure(self) -> None:
        """Фиксирует сбой и при превышении порога размыкает цепь"""
        current = self.state
        if current == CircuitBreakerState.HALF_OPEN:
            self._trip()
            return

        self._failure_count += 1
        if self._failure_count >= self._failure_threshold:
            self._trip()

    def _trip(self) -> None:
        self._state = CircuitBreakerState.OPEN
        self._opened_at = time.monotonic()
        self._half_open_calls = 0
