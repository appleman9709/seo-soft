"""Synthetic flow admission, quick caps and unknown-cost contracts."""

import pytest
from pydantic import ValidationError

from seo_optimus_backend.audit.flow import quote
from seo_optimus_backend.audit.flow_schemas import FlowInput
from seo_optimus_backend.enrichment.schemas import Limits


def test_quick_quote_is_explicitly_unbilled_with_effective_caps() -> None:
    data = FlowInput(
        mode="quick", enrichment_limits=Limits(max_js_pages=100, max_psi_samples=20)
    )
    estimate = quote(data)
    assert (
        estimate.max_html_urls,
        estimate.max_js_pages,
        estimate.max_psi_samples,
    ) == (500, 20, 5)
    assert estimate.estimated_cost is None and not estimate.paid_provider_enabled
    assert estimate.synthetic and estimate.deadline_at is None


def test_flow_rejects_extra_fields_non_fixture_and_naive_deadline() -> None:
    for value in (
        {"synthetic": False},
        {"url": "https://example.org"},
        {"deadline_at": "2026-01-01T00:00:00"},
    ):
        with pytest.raises(ValidationError):
            FlowInput.model_validate(value)
