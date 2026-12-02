"""Synthetic payloads exercise validation boundaries across dependency upgrades."""

import pytest
from pydantic import ValidationError

from seo_optimus_backend.schemas import StrictModel


class SyntheticRequest(StrictModel):
    count: int


def test_typed_json_input_is_accepted() -> None:
    payload = SyntheticRequest.model_validate_json('{"count": 1}')
    assert payload.count == 1


@pytest.mark.parametrize("invalid_count", ["1", True, 1.5, None])
def test_implicit_coercion_is_rejected(invalid_count: object) -> None:
    with pytest.raises(ValidationError):
        SyntheticRequest.model_validate({"count": invalid_count})


def test_unknown_json_field_is_rejected() -> None:
    with pytest.raises(ValidationError) as error:
        SyntheticRequest.model_validate_json('{"count": 1, "unexpected": "synthetic"}')
    assert error.value.errors()[0]["type"] == "extra_forbidden"


def test_required_field_cannot_be_omitted() -> None:
    with pytest.raises(ValidationError):
        SyntheticRequest.model_validate_json("{}")
