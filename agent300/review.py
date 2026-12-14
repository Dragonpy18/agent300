"""Content-free presentation summary of deterministic run analysis."""

from agent300.analysis import analyze_run


def review_summary(document, *, policies=None):
    report = analyze_run(document, policies=policies)
    warnings = sum(f["severity"] == "warning" for f in report["findings"])
    observations = sum(f["severity"] == "info" for f in report["findings"])
    failures = len(report["failure_summary"]["failed_tool_span_ids"]) + len(
        report["failure_summary"]["failed_model_span_ids"]
    )
    coverage = report["coverage"]["status"]
    needs_review = bool(warnings or failures or report["run_status"] == "failed")
    return {
        "warning_count": warnings,
        "observation_count": observations,
        "failed_call_count": failures,
        "coverage": coverage,
        "needs_review": needs_review,
        "state": "review"
        if needs_review
        else "observations"
        if observations
        else "insufficient"
        if coverage in {"partial", "insufficient"}
        else "no_flags",
    }
