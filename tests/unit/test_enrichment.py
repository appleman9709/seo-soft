import asyncio
import json
from uuid import uuid4

import pytest
from pydantic import ValidationError

from seo_optimus_backend.enrichment.psi import EnrichError, SyntheticPSI, number, parse
from seo_optimus_backend.enrichment.renderer import command, fixture_assets
from seo_optimus_backend.enrichment.schemas import EnrichInput, Limits
from seo_optimus_backend.enrichment.selection import difference, render_reason, template


def test_enrichment_contract_bounded_and_no_url_scope_or_credentials() -> None:
    data = EnrichInput(crawl_run_id=uuid4())
    assert (
        data.synthetic and data.deadline_at is None and data.limits.max_js_pages == 100
    )
    for extra in (
        {"url": "http://127.0.0.1/"},
        {"project_id": str(uuid4())},
        {"api_key": "synthetic"},
        {"deadline_at": "2026-12-10T00:00:00"},
    ):
        with pytest.raises(ValidationError):
            EnrichInput.model_validate({"crawl_run_id": str(uuid4()), **extra})
    for invalid in (
        {"max_js_pages": True},
        {"max_js_pages": 201},
        {"max_psi_samples": 51},
        {"page_timeout_ms": 0},
        {"settle_ms": 1001},
    ):
        with pytest.raises(ValidationError):
            Limits.model_validate(invalid)


def test_template_and_selection_are_deterministic_and_diff_preserves_missing() -> None:
    assert template("https://example.com/product/123?a=1") == template(
        "https://example.com/product/456?b=2"
    )
    assert template("https://example.com/blog/123") != template(
        "https://example.com/product/123"
    )
    assert render_reason({"script_count": 1, "word_count": 100}) == "scripts_present"
    assert render_reason({"word_count": 0}) == "sparse_raw_content"
    assert render_reason({}) == "raw_content_unknown"
    assert render_reason({"word_count": 500}) is None
    assert difference({}, {"title": "visible"}) == {
        "title": {"raw": None, "rendered": "visible"}
    }


def test_container_contract_drops_privilege_and_never_mounts_host_secrets() -> None:
    args = command("sha256:" + "a" * 64, "seo-render-" + "b" * 32)
    for flag, value in (
        ("--network", "none"),
        ("--user", "1000:1000"),
        ("--cap-drop", "ALL"),
        ("--memory", "512m"),
        ("--pids-limit", "256"),
    ):
        assert args[args.index(flag) + 1] == value
    assert "--read-only" in args and "no-new-privileges:true" in args
    assert not set(args) & {
        "--privileged",
        "--volume",
        "--mount",
        "--env-file",
        "--cap-add",
        "--publish",
    }
    with pytest.raises(EnrichError):
        command("untrusted:image", "host-name")
    assert (
        fixture_assets("https://example.com/a", "User-agent: *\nDisallow: /assets/")
        == []
    )


def test_psi_lab_and_field_are_separate_with_no_invented_zero_or_cwv_pass() -> None:
    body = asyncio.run(SyntheticPSI().measure("https://example.com/a", "mobile"))
    result, error = parse(body, "https://example.com/a", "mobile")
    assert error is None and result["source"] == "synthetic"
    assert result["url_field"] is None and result["origin_field"] is None
    assert result["field_status"] == "missing" and result["site_wide_cwv"] is None
    missing, error = parse(
        b'{"id":"https://example.com/a"}', "https://example.com/a", "mobile"
    )
    missing_lab = missing["lab"]
    assert isinstance(missing_lab, dict)
    assert error == "PSI_MISSING_LAB" and all(v is None for v in missing_lab.values())
    parsed = json.loads(body)
    parsed["lighthouseResult"]["categories"]["performance"]["score"] = 0
    zero, _ = parse(json.dumps(parsed).encode(), "https://example.com/a", "mobile")
    zero_lab = zero["lab"]
    assert isinstance(zero_lab, dict) and zero_lab["performance_score"] == 0
    for value in (True, -1, float("nan"), float("inf"), 10**400, "0"):
        assert number(value) is None


@pytest.mark.parametrize(
    "body",
    [
        b"not-json",
        b"{}",
        b'{"id":"http://127.0.0.1/"}',
        b'{"id":"https://example.com/a","x":NaN}',
    ],
)
def test_psi_malformed_foreign_private_or_nonfinite_responses_are_errors(
    body: bytes,
) -> None:
    with pytest.raises(EnrichError):
        parse(body, "https://example.com/a", "mobile")
