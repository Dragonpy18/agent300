const test = require("node:test");
const assert = require("node:assert/strict");
const { grounding, behavior } = require("../agent300/web/review_display.js");
const report = (supported, contradicted, gaps) => ({
  status: "completed",
  summary: {
    total_claims: supported + contradicted + gaps,
    supported,
    contradicted,
    insufficient_evidence: gaps,
    supported_fraction: 99,
  },
});
test("grounding percentage uses counts, never stored confidence or fraction", () => {
  assert.equal(grounding(report(2, 0, 1)).percent, 200 / 3);
  assert.equal(grounding(report(2, 0, 0)).tone, "green");
});
test("any contradiction is red even at 99% support", () => {
  assert.equal(grounding(report(99, 1, 0)).tone, "red");
  assert.equal(grounding(report(99, 1, 0)).percent, 99);
});
test("missing evidence is yellow and distinct from contradiction", () => {
  assert.equal(grounding(report(0, 0, 2)).tone, "yellow");
  assert.equal(grounding(report(0, 0, 2)).percent, 0);
});
test("unassessed and no factual claims never acquire a score", () => {
  for (const status of [
    "not_evaluated",
    "evaluator_error",
    "unable_to_assess",
    "no_factual_claims",
  ]) {
    assert.equal(grounding({ status }).percent, null);
    assert.equal(grounding({ status }).tone, "neutral");
  }
});
test("empty or malformed counts are unassessed", () => {
  assert.equal(grounding(report(0, 0, 0)).percent, null);
  assert.equal(
    grounding({
      status: "completed",
      summary: {
        total_claims: 2,
        supported: 3,
        contradicted: 0,
        insufficient_evidence: 0,
      },
    }).percent,
    null,
  );
});
test("behavior errors, warnings and incomplete coverage remain separate", () => {
  const r = {
    findings: [],
    failure_summary: { failed_tool_span_ids: [], failed_model_span_ids: [] },
    coverage: { status: "complete" },
  };
  assert.equal(behavior(r, "completed").tone, "green");
  r.coverage.status = "partial";
  assert.equal(behavior(r, "completed").tone, "neutral");
  r.findings = [{ severity: "warning" }];
  assert.equal(behavior(r, "completed").tone, "yellow");
  r.failure_summary.failed_tool_span_ids = ["failed"];
  assert.equal(behavior(r, "completed").tone, "red");
  assert.equal(behavior(r, "completed").errors, 1);
});
