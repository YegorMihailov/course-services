from typing import Any
from uuid import UUID

from src.core.external import call_external_verification_service


class ExternalVerificationAdapter:
    """Адаптер (Adapter) внешнего сервиса проверки (code-coordinator)."""

    async def verify_submission(
        self, submission_id: UUID, repository_url: str
    ) -> dict[str, Any]:
        return await call_external_verification_service(
            {
                "id": str(submission_id),
                "repository_url": repository_url,
            }
        )
