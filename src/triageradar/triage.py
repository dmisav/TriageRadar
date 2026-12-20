"""Triage artifact validation and safe HTML rendering."""

from datetime import UTC, datetime
from html import escape
from pathlib import Path

from triageradar.models.digest import DigestDocument
from triageradar.models.triage import (
    ProposedAction,
    TriageDocument,
    TriageEvidence,
    TriageMetadata,
    TriageRow,
    TriageSection,
    TriageVerdict,
)


def load(path: Path) -> TriageDocument:
    """Load and validate a triage artifact, including its evidence guardrail."""
    document = TriageDocument.model_validate_json(path.read_text(encoding="utf-8"))
    for section in document.sections:
        for row in section.rows:
            if not row.evidence:
                raise ValueError(f"triage row {row.item_id!r} has no evidence")
    return document


def requires_fallback(document: TriageDocument, threshold: float) -> bool:
    """Return whether any agent decision is below the configured confidence gate."""
    return any(
        row.confidence < threshold
        for section in document.sections
        for row in section.rows
    )


def deterministic_fallback(
    digest: DigestDocument, digest_path: Path, reason: str
) -> TriageDocument:
    """Produce a safe, reviewable triage artifact without model reasoning."""
    rows_by_section: list[TriageSection] = []
    observed_at = digest.generated_at.astimezone(UTC)
    health = ", ".join(
        f"{item.source_id}={item.status}" for item in digest.status.source_health
    ) or "no source health records"
    for section in sorted(digest.sections, key=lambda item: (item.ordering, item.id)):
        rows = [
            TriageRow(
                item_id=item.fingerprint,
                fingerprint=item.fingerprint,
                signal=item.signal,
                evidence=[
                    TriageEvidence(
                        kind="deterministic_gate",
                        summary=f"AI output was gated ({reason}); source health: {health}.",
                        source="digest.json",
                        link=item.signal.links[0] if item.signal.links else None,
                        observed_at=observed_at,
                    )
                ],
                verdict=TriageVerdict(
                    value="insufficient_evidence",
                    rationale="Deterministic fallback requires human review before action.",
                ),
                proposed_action=ProposedAction(kind="recheck_tomorrow"),
                confidence=0.0,
            )
            for item in section.items
        ]
        rows_by_section.append(
            TriageSection(
                section_id=section.id,
                title=section.title,
                ordering=section.ordering,
                rows=rows,
            )
        )
    return TriageDocument(
        triage_date=digest.generated_at.date(),
        run_id=digest.run_id,
        team_id=digest.team_id,
        digest_path=str(digest_path),
        generated_at=datetime.now(UTC),
        sections=rows_by_section,
        metadata=TriageMetadata(
            skill_revision="1",
            processor_version=digest.metadata.processor_version,
            evaluation_context=f"deterministic-fallback: {reason}",
        ),
    )


def render(document: TriageDocument) -> str:
    """Render a triage artifact as escaped, static HTML."""
    rows: list[str] = []
    for section in sorted(document.sections, key=lambda item: (item.ordering, item.section_id)):
        for row in section.rows:
            evidence = "<br>".join(escape(item.summary) for item in row.evidence)
            rows.append(
                "<tr>"
                f"<td>{escape(section.title)}</td>"
                f"<td>{escape(row.signal.component)}: {escape(row.signal.message)}</td>"
                f"<td>{escape(evidence)}</td>"
                f"<td>{escape(row.verdict.value)}</td>"
                f"<td>{escape(row.proposed_action.kind)} "
                f"({escape(row.proposed_action.status)})</td>"
                "</tr>"
            )
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<title>AI-assisted triage</title>"
        "<style>body{font-family:system-ui;margin:2rem}table{border-collapse:collapse;width:100%}"
        "td,th{border:1px solid #ccc;padding:.5rem;text-align:left;vertical-align:top}</style>"
        "</head><body>"
        f"<h1>{escape(document.team_id)} triage for {document.triage_date}</h1>"
        "<p>All actions remain subject to explicit approval.</p>"
        "<table><thead><tr><th>Item</th><th>Signal</th><th>Evidence</th>"
        "<th>Verdict</th><th>Proposed action</th></tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></body></html>"
    )


def write_html(document: TriageDocument, output: Path) -> None:
    output.write_text(render(document), encoding="utf-8")
