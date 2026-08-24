import pytest
from pydantic import ValidationError

from pentestdag.report.schema import Finding, FindingsDocument


def _finding(**overrides) -> Finding:
    base = dict(
        id="f1",
        title="Reflected XSS",
        severity="high",
        affected_endpoint="https://example.com/search?q=",
        description="desc",
        evidence="evidence",
        remediation="sanitize input",
        source_node="triage",
    )
    base.update(overrides)
    return Finding(**base)


def test_finding_defaults() -> None:
    f = _finding()
    assert f.validated is False
    assert f.validation_evidence is None
    assert f.cvss_score is None
    assert f.owasp_category is None


def test_finding_rejects_bad_severity() -> None:
    with pytest.raises(ValidationError):
        _finding(severity="apocalyptic")


def test_finding_rejects_out_of_range_cvss() -> None:
    with pytest.raises(ValidationError):
        _finding(cvss_score=11.0)


def test_finding_requires_nonempty_title() -> None:
    with pytest.raises(ValidationError):
        _finding(title="")


def test_findings_document_partitions_validated_and_unconfirmed() -> None:
    doc = FindingsDocument(
        target="example.com",
        findings=[
            _finding(id="a", validated=True, validation_evidence="replayed the request"),
            _finding(id="b", validated=False),
            _finding(id="c", validated=True, validation_evidence="script confirmed it"),
        ],
    )
    assert {f.id for f in doc.validated_findings} == {"a", "c"}
    assert {f.id for f in doc.unconfirmed_findings} == {"b"}
    assert len(doc.findings) == 3


def test_findings_document_defaults_to_empty() -> None:
    doc = FindingsDocument(target="example.com")
    assert doc.findings == []
    assert doc.validated_findings == []
    assert doc.unconfirmed_findings == []
