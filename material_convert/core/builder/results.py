"""Structured build outcomes shared by core and UI.

Pure stdlib so the builder result model and its classification can be
unit-tested in plain Python without pulling Maya into the reporting path.
"""

from dataclasses import dataclass, field


@dataclass
class BuildResult:
    """Outcome of building one material in a batch.

    ``built`` is True only when the whole material network was created;
    ``reason`` carries the failure cause otherwise.  Kept separate from
    ``ConversionResult`` because conversion-specific wiring semantics
    (``wired`` / ``total_sgs``) do not apply to builds.  ``issues`` records
    non-critical per-channel failures on an otherwise built material.
    """

    material: str
    new_material: str = None
    built: bool = False
    reason: str = ""
    issues: list = field(default_factory=list)
    #: Concrete critical failures (e.g. prerequisite items) behind ``reason``.
    failures: list = field(default_factory=list)

    @property
    def has_issues(self):
        return bool(self.issues)


def summarize_build_results(results):
    """Classify a list of BuildResult into headline counts.

    Returns a dict with keys: built / failed / with_issues.
    """
    summary = {"built": 0, "failed": 0, "with_issues": 0}
    for result in results:
        if result.built:
            summary["built"] += 1
            if result.has_issues:
                summary["with_issues"] += 1
        else:
            summary["failed"] += 1
    return summary
