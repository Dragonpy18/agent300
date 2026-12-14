/* Presentation rules only. Percentages are claim counts, never model confidence. */
(function (root) {
  function grounding(report) {
    const status = report?.status;
    const unavailable = {
      tone: "neutral",
      label: "Not assessed",
      percent: null,
    };
    if (status !== "completed") {
      const labels = {
        not_evaluated: "Not evaluated",
        unable_to_assess: "Unable to assess",
        evaluator_error: "Evaluation failed",
        no_factual_claims: "No factual claims",
        unavailable: "Unavailable",
      };
      return { ...unavailable, label: labels[status] || unavailable.label };
    }
    const s = report.summary;
    if (
      !s ||
      ![
        "total_claims",
        "supported",
        "contradicted",
        "insufficient_evidence",
      ].every((k) => Number.isInteger(s[k]) && s[k] >= 0) ||
      s.total_claims === 0 ||
      s.supported + s.contradicted + s.insufficient_evidence !== s.total_claims
    )
      return unavailable;
    return {
      tone: s.contradicted
        ? "red"
        : s.insufficient_evidence
          ? "yellow"
          : "green",
      label: s.contradicted
        ? "Contradiction found"
        : s.insufficient_evidence
          ? "Evidence gaps"
          : "All assessed claims supported",
      percent: (100 * s.supported) / s.total_claims,
      ...s,
    };
  }
  function behavior(report, runStatus) {
    if (!report || report.error)
      return {
        tone: "neutral",
        label: "Analysis unavailable",
        warnings: 0,
        errors: 0,
        observations: 0,
      };
    const warnings = report.findings.filter(
      (f) => f.severity === "warning",
    ).length;
    const observations = report.findings.filter(
      (f) => f.severity === "info",
    ).length;
    const errors =
      report.failure_summary.failed_tool_span_ids.length +
      report.failure_summary.failed_model_span_ids.length;
    const partial = ["partial", "insufficient"].includes(
      report.coverage.status,
    );
    return {
      tone:
        errors || runStatus === "failed"
          ? "red"
          : warnings
            ? "yellow"
            : partial
              ? "neutral"
              : observations
                ? "blue"
                : "green",
      label: errors
        ? "Recorded call failures"
        : runStatus === "failed"
          ? "Run failed"
          : warnings
            ? "Repetition needs review"
            : partial
              ? "Limited captured evidence"
              : observations
                ? "Behavioral observations"
                : "No rule flags",
      warnings,
      errors,
      observations,
    };
  }
  const api = { grounding, behavior };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.ReviewDisplay = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
