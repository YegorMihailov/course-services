class DomainError(Exception):
    """Базовое исключение доменного слоя"""

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.__class__.__name__


class NotFoundError(DomainError):
    """Запрашиваемая сущность не найдена"""


class BusinessRuleError(DomainError):
    """Нарушение бизнес-правила или инварианта домена"""


class ForbiddenError(DomainError):
    """Недостаточно прав для выполнения операции"""


class ConflictError(DomainError):
    """Конфликт версий или состояния ресурса"""


class UnauthorizedError(DomainError):
    """Ошибка проверки подлинности или подписи"""
