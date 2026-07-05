"""Input-error envelope (HTTP 4xx) — contract §3.4.

Reserved for malformed or self-contradictory input; never used for regulatory
non-compliance (that is a 200 with ``status: non_compliant``, Decision #1).
"""

from __future__ import annotations

from typing import Optional

from pydantic import Field

from .base import CamelModel


class InputError(CamelModel):
    code: str
    field_path: Optional[str] = None
    message: str
    expected: Optional[str] = None
    received: Optional[str] = None
    # For AMBIGUOUS_HMT_ENTRY / EDITION_NOT_AVAILABLE, callers get actionable
    # context (candidate entries / served editions).
    candidates: Optional[list[str]] = None
    served_editions: Optional[list[str]] = None


class InputErrorResponse(CamelModel):
    status: str = "input_error"
    errors: list[InputError] = Field(default_factory=list)
    # Canonical field is hmrEdition (schema §11.2 rename, DECISIONS D-0004);
    # hmtEdition accepted as a read alias on input.
    hmr_edition: Optional[str] = Field(default=None, alias="hmrEdition")

    def model_post_init(self, __context) -> None:
        # `to_wire()` serializes with exclude_unset; the contract §3.4 envelope
        # always carries "status", so mark it set on every construction.
        self.__pydantic_fields_set__.add("status")
