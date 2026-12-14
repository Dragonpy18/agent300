/* Pure task navigation helpers, shared by the UI and Node regression tests. */
(function (root) {
  const UNGROUPED_LABEL = "Ungrouped runs";
  function isExample(run) {
    return (
      run.demo?.kind === "synthetic" ||
      run.project_id === "agent300-analysis-demo"
    );
  }
  function taskKey(run) {
    return JSON.stringify([
      run.project_id ?? null,
      run.agent_id ?? null,
      run.task_definition_id ?? null,
    ]);
  }
  function sourceMatch(run, source) {
    return (
      source === "all" ||
      (source === "examples" ? isExample(run) : !isExample(run))
    );
  }
  function filterRuns(runs, options = {}) {
    return runs.filter((run) => {
      const search = [
        run.agent,
        run.model,
        run.file_name,
        run.id,
        run.project_id,
        run.agent_id,
        run.task_definition_id,
        run.task_instance_id,
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return (
        sourceMatch(run, options.source || "all") &&
        (options.project == null ||
          JSON.stringify(run.project_id ?? null) === options.project) &&
        (options.task == null || taskKey(run) === options.task) &&
        (options.instance == null ||
          JSON.stringify(run.task_instance_id ?? null) === options.instance) &&
        (!options.outcome ||
          options.outcome === "all" ||
          run.status === options.outcome) &&
        (!options.review ||
          options.review === "all" ||
          (options.review === "review"
            ? run.review?.needs_review
            : options.review === "observations"
              ? run.review?.state === "observations"
              : run.review?.state === "insufficient")) &&
        search.includes((options.search || "").trim().toLowerCase())
      );
    });
  }
  function taskGroups(runs) {
    const groups = new Map();
    for (const run of runs) {
      const key = taskKey(run);
      if (!groups.has(key))
        groups.set(key, {
          key,
          label: run.task_definition_id || UNGROUPED_LABEL,
          project: run.project_id ?? null,
          agent: run.agent_id ?? null,
          ungrouped: !run.task_definition_id,
          examples: isExample(run),
          runs: [],
          reviewCount: 0,
        });
      const group = groups.get(key);
      group.runs.push(run);
      if (run.review?.needs_review) group.reviewCount++;
    }
    for (const group of groups.values()) {
      group.examples = group.runs.every(isExample);
      group.syntheticCount = group.runs.filter(isExample).length;
    }
    return [...groups.values()].sort(
      (a, b) =>
        Number(a.examples) - Number(b.examples) ||
        Number(b.ungrouped) - Number(a.ungrouped) ||
        a.label.localeCompare(b.label) ||
        a.key.localeCompare(b.key),
    );
  }
  function chooseRun(runs, current) {
    return (
      runs.find((r) => r.id === current)?.id ||
      runs.find((r) => r.review?.needs_review)?.id ||
      runs[0]?.id ||
      null
    );
  }
  function operation(span) {
    const op = span.attributes?.["gen_ai.operation.name"];
    return op === "chat" ? "model" : op === "execute_tool" ? "tool" : "sdk";
  }
  function executionSpans(spans, includeFramework = false) {
    if (includeFramework) return spans;
    return spans
      .filter((s) => operation(s) !== "sdk")
      .sort((a, b) => {
        if (a.start_time_unix_nano == null)
          return b.start_time_unix_nano == null ? 0 : 1;
        if (b.start_time_unix_nano == null) return -1;
        const x = BigInt(a.start_time_unix_nano),
          y = BigInt(b.start_time_unix_nano);
        return x < y ? -1 : x > y ? 1 : 0;
      });
  }
  function chooseSpan(
    spans,
    { previous = null, requested = null, preferIssue = false } = {},
  ) {
    return (
      spans.find((s) => s.span_id === requested)?.span_id ||
      spans.find((s) => s.span_id === previous)?.span_id ||
      (preferIssue
        ? spans.find(
            (s) => s.status?.code === "ERROR" && operation(s) !== "sdk",
          )?.span_id
        : null) ||
      executionSpans(spans).find((s) => operation(s) === "model")?.span_id ||
      executionSpans(spans)[0]?.span_id ||
      spans[0]?.span_id ||
      null
    );
  }
  const api = {
    taskKey,
    filterRuns,
    taskGroups,
    chooseRun,
    isExample,
    executionSpans,
    chooseSpan,
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.RunNavigation = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
