"""Synthetic transport, enum and selection contracts."""

import json
from unittest.mock import Mock
from uuid import uuid4

import pytest
from pydantic import SecretStr, ValidationError

from seo_optimus_backend.gsc import inspect_worker
from seo_optimus_backend.gsc.importer import ProviderError
from seo_optimus_backend.gsc.inspection_schemas import InspectInput


def test_same_property_and_critical_first() -> None:
    ids = [uuid4() for _ in range(3)]
    payload = {"integration_id": uuid4(), "page_ids": ids}
    data = InspectInput.model_validate({**payload, "critical": [ids[-1]]})
    assert data.page_ids == [ids[2], ids[0], ids[1]]
    cases: list[dict[str, object]] = [
        {"page_ids": []},
        {"page_ids": [uuid4() for _ in range(101)]},
        {"critical": [uuid4()]},
        {"synthetic": True},
        {"url": "https://example.com/"},
    ]
    for invalid in cases:
        with pytest.raises(ValidationError):
            InspectInput.model_validate({**payload, **invalid})
    assert inspect_worker.eligible("sc-domain:example.com", "https://www.example.com/a")
    for url in [
        "https://otherexample.com/",
        "https://user@example.com/",
        "https://example.com/a/../b",
        "file:///tmp/foo",
    ]:
        assert not inspect_worker.eligible("sc-domain:example.com", url)


def test_bounded_inspection_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    factory = Mock()
    monkeypatch.setattr(inspect_worker, "HTTPSConnection", factory)
    connection = factory.return_value
    response = connection.getresponse.return_value
    access = SecretStr("synthetic-access")
    site = "sc-domain:example.com"
    url = "https://example.com/page"
    for code in [302, 401, 403, 429, 500]:
        response.status = code
        with pytest.raises(ProviderError) as error:
            inspect_worker.google_inspect(access, site, url)
        assert error.value.status == code
    response.read.assert_not_called()
    response.status = 200
    response.headers.get_content_type.return_value = "application/json"
    response.read.return_value = b"x" * 1048577
    with pytest.raises(ProviderError):
        inspect_worker.google_inspect(access, site, url)
    response.read.return_value = (
        b'{"inspectionResult":{"indexStatusResult":{"verdict":"NEUTRAL"}}}'
    )
    result = inspect_worker.google_inspect(access, site, url)
    assert inspect_worker.parse_status(result).verdict == "NEUTRAL"
    factory.assert_called_with("searchconsole.googleapis.com", timeout=10)
    args = connection.request.call_args
    assert args.args == ("POST", "/v1/urlInspection/index:inspect")
    assert json.loads(args.kwargs["body"]) == {"siteUrl": site, "inspectionUrl": url}
    assert args.kwargs["headers"]["Authorization"] == "Bearer synthetic-access"
    assert connection.close.call_count == connection.request.call_count == 7


@pytest.mark.parametrize(
    "invalid",
    [
        {},
        {"inspectionResult": None},
        {"inspectionResult": {"indexStatusResult": {"coverageState": "bad\x00"}}},
    ],
)
def test_malformed_inspection_response(invalid: object) -> None:
    with pytest.raises(ValueError):
        inspect_worker.parse_status(invalid)
