"""FastAPI dependencies: the service bundle, the owner, the Idempotency-Key."""

from typing import Annotated

from fastapi import Depends, Header, Request

from screener.services.bundle import ApiServices
from screener.services.models import IdempotencyKey

# Until Access JWTs are verified (#75) every request has this owner. Tests and
# #75 replace ``current_owner`` through ``app.dependency_overrides``.
LOCAL_OWNER = "local"
IDEMPOTENCY_HEADER = "Idempotency-Key"
MAX_KEY_LENGTH = 255


def get_services(request: Request) -> ApiServices:
    return request.app.state.services


def current_owner() -> str:
    return LOCAL_OWNER


def idempotency_key(
    owner: Annotated[str, Depends(current_owner)],
    key: Annotated[
        str | None,
        Header(
            alias=IDEMPOTENCY_HEADER,
            min_length=1,
            max_length=MAX_KEY_LENGTH,
            pattern=r"^[\x20-\x7e]+$",
            description="1-255 printable ASCII characters. Same key and payload replay "
            "the original response while the record lives (24 hours by default); a different "
            "payload is 409.",
        ),
    ] = None,
) -> IdempotencyKey | None:
    return None if key is None else IdempotencyKey(owner, key)


Services = Annotated[ApiServices, Depends(get_services)]
Idempotency = Annotated[IdempotencyKey | None, Depends(idempotency_key)]
