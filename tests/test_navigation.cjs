const test = require("node:test");
const assert = require("node:assert/strict");
const {
  taskKey,
  filterRuns,
  taskGroups,
  chooseRun,
} = require("../agent300/web/navigation.js");
const runs = [
  {
    id: "a",
    agent: "News",
    project_id: "p1",
    agent_id: "news",
    task_definition_id: "digest",
    task_instance_id: "nov-12",
    status: "completed",
    review: { state: "review", needs_review: true },
  },
  {
    id: "b",
    agent: "News",
    project_id: "p1",
    agent_id: "news",
    task_definition_id: "digest",
    task_instance_id: "nov-12",
    status: "failed",
    review: { state: "review", needs_review: true },
  },
  {
    id: "c",
    agent: "News",
    project_id: "p1",
    agent_id: "news",
    task_definition_id: "digest",
    task_instance_id: "nov-13",
    status: "completed",
    review: { state: "observations", needs_review: false },
  },
  {
    id: "d",
    project_id: "p2",
    agent_id: "news",
    task_definition_id: "digest",
    status: "completed",
  },
  {
    id: "e",
    project_id: "p1",
    agent_id: "other",
    task_definition_id: "digest",
    status: "completed",
  },
  { id: "old", status: "unknown" },
  {
    id: "demo",
    agent: "Synthetic · redundant",
    project_id: "agent300-analysis-demo",
    task_definition_id: "synthetic-redundant",
    status: "completed",
    review: { state: "review", needs_review: true },
  },
];
test("task cohorts remain scoped by project and agent", () => {
  assert.equal(taskGroups(runs).length, 5);
  assert.equal(
    taskGroups(runs).find((g) => g.key === taskKey(runs[0])).runs.length,
    3,
  );
  assert.equal(
    taskGroups(runs).find((g) => g.key === taskKey(runs[0])).reviewCount,
    2,
  );
});
test("instance filter groups retries, distinguishes new occurrences", () => {
  assert.deepEqual(
    filterRuns(runs, {
      task: taskKey(runs[0]),
      instance: JSON.stringify("nov-12"),
    }).map((r) => r.id),
    ["a", "b"],
  );
});
test("ungrouped records remain explicit, not assigned a made-up task", () => {
  const group = taskGroups(runs).find((g) => g.ungrouped);
  assert.equal(group.label, "Ungrouped runs");
  assert.deepEqual(
    group.runs.map((r) => r.id),
    ["old"],
  );
  assert.equal(runs[5].task_definition_id, undefined);
});
test("source and project filters do not mix synthetic examples with captures", () => {
  assert.deepEqual(
    filterRuns(runs, { source: "examples" }).map((r) => r.id),
    ["demo"],
  );
  assert.equal(filterRuns(runs, { source: "captures" }).length, 6);
  assert.equal(filterRuns(runs, { project: JSON.stringify("p2") })[0].id, "d");
});
test("search includes task and instance IDs", () => {
  assert.deepEqual(
    filterRuns(runs, { search: "nov-13" }).map((r) => r.id),
    ["c"],
  );
  assert.equal(filterRuns(runs, { search: "digest" }).length, 5);
});
test("review filters preserve execution versus analysis distinctions", () => {
  assert.deepEqual(
    filterRuns(runs, { review: "review", outcome: "completed" }).map(
      (r) => r.id,
    ),
    ["a", "demo"],
  );
  assert.deepEqual(
    filterRuns(runs, { review: "observations" }).map((r) => r.id),
    ["c"],
  );
});
test("selection stays within visible runs and prioritizes review when needed", () => {
  assert.equal(chooseRun(runs, "c"), "c");
  assert.equal(chooseRun(runs, "missing"), "a");
  assert.equal(chooseRun([], null), null);
  assert.equal(
    chooseRun(filterRuns(runs, { source: "examples" }), "a"),
    "demo",
  );
});

test("live and synthetic news variants share a task while source filtering stays explicit", () => {
  const live = {
    id: "live-news",
    project_id: "news",
    agent_id: "assistant",
    task_definition_id: "digest",
    demo: { kind: "live" },
  };
  const synthetic = {
    ...live,
    id: "synthetic-news",
    demo: { kind: "synthetic" },
  };
  const group = taskGroups([live, synthetic])[0];
  assert.equal(taskGroups([live, synthetic]).length, 1);
  assert.equal(group.examples, false);
  assert.equal(group.syntheticCount, 1);
  assert.deepEqual(
    filterRuns([live, synthetic], { source: "examples" }).map((r) => r.id),
    ["synthetic-news"],
  );
  assert.deepEqual(
    filterRuns([live, synthetic], { source: "captures" }).map((r) => r.id),
    ["live-news"],
  );
});

test("execution sequence hides SDK wrappers and sorts exact nanosecond timestamps", () => {
  const { executionSpans } = require("../agent300/web/navigation.js");
  const s = [
    { span_id: "wrapper", attributes: {} },
    {
      span_id: "tool",
      start_time_unix_nano: "1790000000000000002",
      attributes: { "gen_ai.operation.name": "execute_tool" },
    },
    {
      span_id: "model",
      start_time_unix_nano: "1790000000000000001",
      attributes: { "gen_ai.operation.name": "chat" },
    },
  ];
  assert.deepEqual(
    executionSpans(s).map((s) => s.span_id),
    ["model", "tool"],
  );
  assert.equal(executionSpans(s, true).length, 3);
  assert.equal(s[0].span_id, "wrapper");
});
test("action selection preserves selection on reload and supports issue deep links", () => {
  const { chooseSpan } = require("../agent300/web/navigation.js");
  const s = [
    { span_id: "wrapper", attributes: {}, status: { code: "ERROR" } },
    { span_id: "model", attributes: { "gen_ai.operation.name": "chat" } },
    {
      span_id: "failed",
      attributes: { "gen_ai.operation.name": "execute_tool" },
      status: { code: "ERROR" },
    },
  ];
  assert.equal(chooseSpan(s), "model");
  assert.equal(chooseSpan(s, { previous: "failed" }), "failed");
  assert.equal(chooseSpan(s, { preferIssue: true }), "failed");
  assert.equal(
    chooseSpan(s, { requested: "model", preferIssue: true }),
    "model",
  );
  assert.equal(chooseSpan(s, { requested: "missing" }), "model");
  assert.equal(chooseSpan([]), null);
});
