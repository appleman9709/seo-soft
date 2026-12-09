from scripts.audit_dependencies import python_queries
from scripts.scan_secrets import findings


def test_scan_redacts_findings_and_detects_known_credentials() -> None:
    canary = b"synthetic-only-secret"
    assert findings(b"arbitrary source " + canary, (canary,)) == ["LOCAL_CREDENTIAL"]
    assert findings(b"AK" + b"IA" + b"A" * 16) == ["AWS_ACCESS_KEY"]
    assert findings(b"-----BEGIN " + b"PRIVATE KEY-----") == ["PRIVATE_KEY"]
    assert findings(b"gh" + b"p_" + b"a" * 40) == ["GITHUB_TOKEN"]
    assert findings(b"s" + b"k-" + b"x" * 24) == ["PROVIDER_KEY"]
    assert not findings(b"password=synthetic-only-fixture; default budget=0")


def test_dependency_queries_contain_only_locked_public_package_metadata() -> None:
    queries = python_queries()
    assert queries
    for row in queries:
        assert set(row) == {"package", "version"}
        assert isinstance(row["version"], str)
        assert isinstance(row["package"], dict)
        assert row["package"]["ecosystem"] == "PyPI"
