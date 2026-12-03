"""Domain/application errors. The API layer maps them to HTTP responses."""

from __future__ import annotations


class DomainError(Exception):
    code = "domain_error"


class NotFoundError(DomainError):
    """Also used for resources the caller may not see, so existence is not leaked."""

    code = "not_found"


class PermissionDeniedError(DomainError):
    code = "permission_denied"


class ValidationFailedError(DomainError):
    code = "validation_failed"


class UnsupportedFileTypeError(ValidationFailedError):
    code = "unsupported_file_type"


class FileTooLargeError(ValidationFailedError):
    code = "file_too_large"


class DuplicateDocumentError(DomainError):
    code = "duplicate_document"

    def __init__(self, message: str, existing_id: str) -> None:
        super().__init__(message)
        self.existing_id = existing_id


class InvalidStateTransitionError(DomainError):
    code = "invalid_state"


class ExtractionError(DomainError):
    """The file is well-formed for its type but no usable text could be extracted."""

    code = "extraction_failed"


class ProviderError(DomainError):
    """An upstream AI provider failed after retries. Ingestion treats it as transient."""

    code = "provider_error"


class RateLimitExceededError(DomainError):
    code = "rate_limited"

    def __init__(self, retry_after_seconds: int, message: str = "rate limit exceeded") -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds
