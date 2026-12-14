"use strict";
const $ = (id) => document.getElementById(id);
const Nav = window.RunNavigation;
const initial = new URLSearchParams(location.search);
let initialSelection = true;
const displayName = (value) =>
  value ? value.replaceAll("-", " ").replaceAll("_", " ") : "Unassigned";
$("content").checked = initial.get("content") === "1";
const state = {
  runs: [],
  issues: [],
  id: null,
  task: null,
  run: null,
  span: null,
  analysis: null,
  groundedness: null,
  comparison: null,
  request: 0,
};
const el = (tag, cls, text) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
};
const count = (n) => (n == null ? "—" : n.toLocaleString());
const ns = (v) => (v == null ? null : BigInt(v));
const date = (v) =>
  v == null
    ? "Time not captured"
    : new Date(Number(BigInt(v) / 1000000n)).toLocaleString([], {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      });
function elapsed(start, end) {
  return start == null || end == null
    ? null
    : Number(ns(end) - ns(start)) / 1e6;
}
function time(ms) {
  return ms == null
    ? "—"
    : ms < 1
      ? `${ms.toFixed(2)} ms`
      : ms < 1000
        ? `${ms.toFixed(1)} ms`
        : `${(ms / 1000).toFixed(2)} s`;
}
function type(s) {
  const op = s.attributes["gen_ai.operation.name"];
  return op === "chat"
    ? "model"
    : op === "execute_tool"
      ? "tool"
      : op === "invoke_agent"
        ? "agent"
        : "framework";
}
function badge(status) {
  return el("span", `badge ${status}`, status);
}
function stringify(v) {
  return typeof v === "string" ? v : JSON.stringify(v, null, 2);
}
function section(title, text) {
  const n = el("section", "detail-section");
  n.append(el("h4", "", title));
  if (text !== undefined) n.append(el("p", "", text));
  return n;
}
function kv(parent, key, value) {
  const n = el("div", "kv");
  n.append(el("span", "", key), el("strong", "", value ?? "Not captured"));
  parent.append(n);
}
async function get(url) {
  const res = await fetch(url, { cache: "no-store" });
  const body = await res.json();
  if (!res.ok) throw Error(body.error || "Unable to load");
  return body;
}
function showNotice(extra = []) {
  const warnings = [
    ...state.issues.map((x) => `${x.file_name}: ${x.message}`),
    ...extra,
  ];
  $("notice").hidden = !warnings.length;
  $("notice").textContent = warnings.join("\n");
}
function options() {
  return {
    source: $("source-filter").value,
    project: $("project-filter").value || null,
    task: state.task,
    instance: $("instance-filter").value || null,
    outcome: $("filter").value,
    review: $("review-filter").value,
    search: $("search").value,
  };
}
function scopedRuns() {
  const o = options();
  return Nav.filterRuns(state.runs, { source: o.source, project: o.project });
}
function visibleRuns() {
  return Nav.filterRuns(state.runs, options());
}
function reviewBadge(review) {
  if (!review || review.state === "unavailable")
    return el("span", "review-badge muted", "Analysis unavailable");
  if (review.needs_review) {
    const text = review.warning_count
      ? `${review.warning_count} review ${review.warning_count === 1 ? "flag" : "flags"}`
      : review.failed_call_count
        ? `${review.failed_call_count} failed ${review.failed_call_count === 1 ? "call" : "calls"}`
        : "Run failed";
    return el("span", "review-badge warning", "! " + text);
  }
  if (review.observation_count)
    return el(
      "span",
      "review-badge observation",
      `${review.observation_count} ${review.observation_count === 1 ? "observation" : "observations"}`,
    );
  return el(
    "span",
    "review-badge muted",
    review.state === "insufficient" ? "Insufficient data" : "No rule flags",
  );
}
function renderProjects() {
  const previous = $("project-filter").value,
    select = $("project-filter");
  select.replaceChildren(new Option("All projects", ""));
  const projects = [
    ...new Set(state.runs.map((r) => r.project_id ?? null)),
  ].sort((a, b) => (a || "").localeCompare(b || ""));
  for (const project of projects)
    select.append(
      new Option(project || "No project assigned", JSON.stringify(project)),
    );
  if ([...select.options].some((o) => o.value === previous))
    select.value = previous;
}
function renderGroups() {
  const runs = scopedRuns(),
    groups = Nav.taskGroups(runs);
  $("task-groups").replaceChildren();
  $("all-task-count").textContent =
    `${groups.length} groups · ${runs.length} runs`;
  $("all-tasks").classList.toggle("active", state.task === null);
  $("all-tasks").setAttribute("aria-pressed", String(state.task === null));
  for (const group of groups) {
    const button = el(
      "button",
      `task-button${group.key === state.task ? " active" : ""}`,
    );
    button.setAttribute("aria-pressed", String(group.key === state.task));
    button.append(
      el("strong", "", displayName(group.label)),
      el(
        "small",
        "",
        `${group.runs.length} ${group.runs.length === 1 ? "run" : "runs"} · ${group.syntheticCount ? `${group.syntheticCount} synthetic · ${group.runs.length - group.syntheticCount} captured` : group.agent || "agent not assigned"}`,
      ),
    );
    if (group.reviewCount)
      button.append(
        el("span", "task-review-count", `${group.reviewCount} need review`),
      );
    button.title = `Project: ${group.project || "unassigned"}; agent: ${group.agent || "unassigned"}; task: ${group.ungrouped ? "unassigned" : group.label}`;
    button.addEventListener("click", () => selectTask(group.key));
    $("task-groups").append(button);
  }
  if (!groups.length)
    $("task-groups").append(
      el("p", "hint", "No task groups in this source/project."),
    );
  const group = groups.find((g) => g.key === state.task);
  const title = group ? displayName(group.label) : "Execution workspace";
  $("task-title").textContent = title;
  $("breadcrumb-task").textContent = title;
  $("task-description").textContent = group?.ungrouped
    ? "These historical runs have no task definition ID. They remain unassigned; we have not inferred a relationship."
    : group
      ? `${runs.length} saved executions · ${displayName(group.agent)}`
      : "Follow an agent’s actions and investigate potential issues using recorded evidence.";
}
function renderInstances() {
  const select = $("instance-filter"),
    previous = select.value;
  select.replaceChildren();
  select.disabled = state.task === null;
  if (select.disabled) {
    select.append(new Option("Select a task first", ""));
    return;
  }
  select.append(new Option("All occurrences", ""));
  const runs = Nav.filterRuns(scopedRuns(), { task: state.task });
  for (const instance of [
    ...new Set(runs.map((r) => r.task_instance_id ?? null)),
  ].sort((a, b) => (a || "").localeCompare(b || "")))
    select.append(
      new Option(
        instance || "No occurrence assigned",
        JSON.stringify(instance),
      ),
    );
  if ([...select.options].some((o) => o.value === previous))
    select.value = previous;
}
function renderList() {
  const runs = visibleRuns();
  $("runs").replaceChildren();
  const flagged = runs.filter((r) => r.review?.needs_review).length;
  $("run-list-count").textContent =
    `· ${runs.length} shown · ${flagged} need review`;
  $("scope-note").textContent = runs.some(Nav.isExample)
    ? "Sample executions are labeled; their actions are constructed."
    : "Select an execution to open its recorded actions.";
  if (!runs.length) {
    const row = el("tr"),
      cell = el(
        "td",
        "hint",
        "No runs match these filters. Reset run filters or choose another task/source.",
      );
    cell.colSpan = 4;
    row.append(cell);
    $("runs").append(row);
    return;
  }
  for (const run of runs) {
    const row = el("tr", run.id === state.id ? "selected" : ""),
      first = el("td"),
      button = el("button", "run-select");
    button.setAttribute("aria-pressed", String(run.id === state.id));
    button.append(
      el("strong", "", run.agent || "Agent run"),
      el(
        "small",
        "",
        `${run.id.slice(0, 8)} · ${run.task_instance_id ? displayName(run.demo?.scenario || "Recorded execution") : "No occurrence assigned"}`,
      ),
    );
    if (run.demo)
      button.append(el("small", "", displayName(run.demo.scenario)));
    if (Nav.isExample(run))
      button.append(el("span", "example-tag", "Sample execution"));
    button.title = run.file_name;
    button.addEventListener("click", () => loadRun(run.id, { reveal: true }));
    first.append(button);
    const started = el("td", "", date(run.start_time_unix_nano)),
      outcome = el("td");
    outcome.append(badge(run.status));
    const review = el("td");
    review.append(reviewBadge(run.review));
    row.append(first, started, outcome, review);
    $("runs").append(row);
  }
}
function resetRunFilters() {
  $("search").value = "";
  $("filter").value = "all";
  $("review-filter").value = "all";
  $("instance-filter").value = "";
}
function selectTask(key) {
  state.task = key;
  resetRunFilters();
  renderGroups();
  renderInstances();
  filterAndSelect();
}
function scopeChanged() {
  state.task = null;
  resetRunFilters();
  renderGroups();
  renderInstances();
  filterAndSelect();
}
function filterAndSelect() {
  const runs = visibleRuns(),
    chosen = Nav.chooseRun(runs, state.id);
  if (!chosen) {
    state.request++;
    state.id = null;
    state.run = null;
    state.analysis = null;
    $("workspace").hidden = true;
    $("load-state").hidden = false;
    $("load-state").textContent = state.runs.length
      ? "Choose another task/source or reset the filters to see a run."
      : "No readable runs. Capture a run and import it if using SQLite, then refresh.";
    renderList();
    return;
  }
  if (chosen !== state.id || !state.run) {
    loadRun(chosen);
  } else renderList();
}
async function refresh() {
  $("refresh").disabled = true;
  try {
    const data = await get("/api/runs?review=1");
    state.runs = data.runs;
    state.issues = data.issues;
    renderProjects();
    if (
      state.task !== null &&
      !Nav.taskGroups(scopedRuns()).some((g) => g.key === state.task)
    )
      state.task = null;
    renderGroups();
    renderInstances();
    showNotice();
    const linked = initialSelection
      ? state.runs.find((r) => r.id === initial.get("run"))
      : null;
    if (linked) {
      state.task = Nav.taskKey(linked);
      $("project-filter").value = JSON.stringify(linked.project_id ?? null);
      resetRunFilters();
      renderGroups();
      renderInstances();
      $("runs-panel").open = false;
    }
    const chosen = linked?.id || Nav.chooseRun(visibleRuns(), state.id);
    if (chosen) await loadRun(chosen);
    else filterAndSelect();
    if (initialSelection && location.hash === "#comparison-body" && state.run)
      $("comparison-body").scrollIntoView();
    initialSelection = false;
  } catch (err) {
    $("workspace").hidden = true;
    showNotice([err.message]);
    $("load-state").hidden = false;
    $("load-state").textContent = "Unable to load saved runs.";
  } finally {
    $("refresh").disabled = false;
  }
}
async function loadRun(id, { reveal = false } = {}) {
  const request = ++state.request,
    priorId = state.id;
  state.id = id;
  renderList();
  $("load-state").hidden = false;
  $("load-state").textContent = "Reading saved run…";
  $("workspace").hidden = true;
  try {
    const [data, analysis, groundedness, comparison] = await Promise.all([
      get(
        `/api/runs/${encodeURIComponent(id)}?content=${$("content").checked ? "1" : "0"}`,
      ),
      get(`/api/runs/${encodeURIComponent(id)}/analysis`).catch((error) => ({
        error: error.message,
      })),
      get(
        `/api/runs/${encodeURIComponent(id)}/groundedness?content=${$("content").checked ? "1" : "0"}`,
      ).catch((error) => ({ status: "unavailable", reason: error.message })),
      get(`/api/runs/${encodeURIComponent(id)}/comparison`).catch((error) => ({
        error: error.message,
      })),
    ]);
    if (request !== state.request) return;
    state.analysis = analysis.error
      ? analysis
      : analysis.trace_id !== data.run.trace_id ||
          analysis.source_sha256 !== (data.source.sha256 ?? null)
        ? {
            error:
              "Run changed while reading. Refresh to analyze the same capture.",
          }
        : analysis;
    state.groundedness =
      groundedness.trace_id &&
      (groundedness.trace_id !== data.run.trace_id ||
        groundedness.source_sha256 !== (data.source.sha256 ?? null))
        ? {
            status: "unavailable",
            reason: "Run changed while reading; refresh.",
          }
        : groundedness;
    state.comparison =
      comparison.trace_id &&
      (comparison.trace_id !== data.run.trace_id ||
        comparison.source_sha256 !== (data.source.sha256 ?? null))
        ? { error: "Capture changed; refresh to compare the same saved run." }
        : comparison;
    const previous = priorId === id ? state.span : null;
    state.run = data;
    const linkedStep = initialSelection ? initial.get("step") : null;
    state.span = Nav.chooseSpan(data.spans, {
      requested: linkedStep,
      previous,
      preferIssue: initialSelection && initial.get("view") === "issue",
    });
    if (
      state.span &&
      type(data.spans.find((s) => s.span_id === state.span)) === "framework"
    )
      $("framework").checked = true;
    renderRun();
    $("load-state").hidden = true;
    $("workspace").hidden = false;
    if (reveal) {
      $("runs-panel").open = false;
      $("workspace").scrollIntoView({ behavior: "smooth", block: "start" });
    }
    syncLink();
  } catch (err) {
    if (request !== state.request) return;
    state.run = null;
    $("load-state").textContent = err.message;
    $("workspace").hidden = true;
  }
}
function renderRun() {
  const data = state.run,
    r = data.run,
    spans = data.spans,
    summary = state.runs.find((x) => x.id === state.id);
  $("run-title").textContent = summary?.agent || r.name || "Agent run";
  $("run-date").textContent = date(summary?.start_time_unix_nano);
  $("status").replaceChildren(badge(r.status));
  $("model").textContent = r.configured_model || "Model not captured";
  $("short-id").textContent = r.trace_id.slice(0, 12);
  $("short-id").title = r.trace_id;
  $("duration").textContent = time(summary?.duration_ms);
  $("model-calls").textContent = count(r.usage.model_spans);
  $("tool-calls").textContent = spans.filter((s) => type(s) === "tool").length;
  $("model-subtitle").textContent =
    `${r.usage.model_spans_with_usage} with token usage`;
  $("tokens").textContent =
    r.usage.input_tokens == null || r.usage.output_tokens == null
      ? "—"
      : count(r.usage.input_tokens + r.usage.output_tokens);
  $("token-subtitle").textContent =
    `${count(r.usage.input_tokens)} in / ${count(r.usage.output_tokens)} out${r.usage.complete ? "" : " · partial"}`;
  renderIdentityAndVerdict();
  renderIssueStrip();
  $("span-count").textContent = `${spans.length} STEPS`;
  showNotice(data.warnings);
  renderTree();
  renderDetails();
  renderContext();
  renderAnalysis();
  renderGroundedness();
  renderComparison();
}
function renderTree() {
  const all = state.run.spans;
  const spans = Nav.executionSpans(all, $("framework").checked);
  const ids = new Set(spans.map((s) => s.span_id));
  $("tree").replaceChildren();
  $("span-count").textContent =
    `${spans.length} ${$("framework").checked ? "spans" : "actions"}`;
  const starts = spans
    .filter((s) => s.start_time_unix_nano != null)
    .map((s) => ns(s.start_time_unix_nano));
  const ends = spans
    .filter((s) => s.end_time_unix_nano != null)
    .map((s) => ns(s.end_time_unix_nano));
  const base = starts.length ? starts.reduce((a, b) => (a < b ? a : b)) : 0n,
    end = ends.length ? ends.reduce((a, b) => (a > b ? a : b)) : base,
    total = Number(end - base) || 1;
  const visited = new Set();
  function visit(s, depth) {
    if (visited.has(s.span_id)) return;
    visited.add(s.span_id);
    const kind = type(s),
      error = s.status.code === "ERROR";
    const flagged = state.analysis?.findings?.some(
      (f) => f.severity === "warning" && f.span_ids.includes(s.span_id),
    );
    const row = el(
      "button",
      `trace-row${s.span_id === state.span ? " selected" : ""}${error ? " error" : ""}${flagged ? " flagged" : ""}`,
    );
    row.id = "span-" + s.span_id;
    row.setAttribute("aria-pressed", String(s.span_id === state.span));
    const label = el("span", "operation");
    label.style.paddingLeft = `${Math.min(depth, 5) * 12}px`;
    label.append(
      el(
        "span",
        `type-icon ${kind}`,
        kind === "model"
          ? "↗"
          : kind === "tool"
            ? "⌁"
            : kind === "agent"
              ? "◈"
              : "·",
      ),
    );
    const readable =
      kind === "model"
        ? "Model call"
        : kind === "tool"
          ? s.attributes["gen_ai.tool.name"] || s.name
          : s.name;
    const name = el("span", "op-name", readable);
    name.append(
      el(
        "small",
        "",
        `${kind}${error ? " · ERROR" : ""}${flagged ? " · FINDING" : ""}${s.capture_complete ? "" : " · unfinished"}`,
      ),
    );
    label.append(name);
    const track = el("span", "track");
    if (s.start_time_unix_nano != null && s.end_time_unix_nano != null) {
      const bar = el("span", `bar ${kind}${error ? " error" : ""}`);
      bar.style.left = `${Math.max(0, (Number(ns(s.start_time_unix_nano) - base) / total) * 100)}%`;
      bar.style.width = `${Math.min(100, (Number(ns(s.end_time_unix_nano) - ns(s.start_time_unix_nano)) / total) * 100)}%`;
      track.append(bar);
    }
    row.append(
      label,
      track,
      el(
        "span",
        "duration",
        time(elapsed(s.start_time_unix_nano, s.end_time_unix_nano)),
      ),
    );
    row.addEventListener("click", () => {
      state.span = s.span_id;
      renderTree();
      renderDetails();
      syncLink();
    });
    $("tree").append(row);
    for (const child of spans.filter((c) => c.parent_span_id === s.span_id))
      visit(child, depth + 1);
  }
  if (!$("framework").checked) {
    for (const s of spans) visit(s, 0);
  } else
    for (const s of spans.filter((s) => !ids.has(s.parent_span_id)))
      visit(s, 0);
  for (const s of spans) visit(s, 0);
  if (!spans.length)
    $("tree").append(el("p", "hint", "No operation spans were captured."));
}
function renderDetails() {
  const s = state.run.spans.find((s) => s.span_id === state.span),
    body = $("details-body");
  body.replaceChildren();
  if (!s) {
    $("step-title").textContent = "No step selected";
    return;
  }
  const a = s.attributes,
    kind = type(s);
  $("step-title").textContent =
    kind === "model" ? "Model call" : a["gen_ai.tool.name"] || s.name;
  $("step-kind").textContent =
    kind === "model" ? "MODEL" : kind === "tool" ? "TOOL" : "SDK";
  const facts = section("Execution");
  kv(
    facts,
    "Duration",
    time(elapsed(s.start_time_unix_nano, s.end_time_unix_nano)),
  );
  kv(
    facts,
    "Span status",
    s.status.code === "UNSET" ? "No recorded error" : s.status.code,
  );
  kv(facts, "Capture", s.capture_complete ? "End captured" : "Unfinished");
  if (kind === "model") {
    kv(facts, "Requested model", a["gen_ai.request.model"]);
    kv(facts, "Returned model", a["gen_ai.response.model"]);
    kv(
      facts,
      "Input / output tokens",
      `${count(a["gen_ai.usage.input_tokens"])} / ${count(a["gen_ai.usage.output_tokens"])}`,
    );
    kv(
      facts,
      "Reasoning tokens",
      count(a["gen_ai.usage.reasoning.output_tokens"]),
    );
  }
  body.append(facts);

  if (s.status.code === "ERROR") {
    const error = section(
      "Recorded tool failure",
      s.status.description ||
        "An error was recorded. Enable recorded content to inspect the available message.",
    );
    error.classList.add("error-evidence");
    body.prepend(error);
  }
  const finding = state.analysis?.findings?.find((f) =>
    f.span_ids.includes(s.span_id),
  );
  if (finding) {
    const issue = section(finding.title);
    issue.classList.add("observation-evidence");
    issue.append(
      el("p", "", finding.description),
      evidenceLinks(finding.span_ids),
    );
    body.append(issue);
  }
  if (!$("content").checked) {
    body.append(
      section(
        "Content is hidden",
        "Enable “Show recorded content” to load saved prompts and outputs. This cannot recover content that was not captured.",
      ),
    );
  } else {
    const fields =
      kind === "model"
        ? [
            ["Input messages", "gen_ai.input.messages"],
            ["Output messages", "gen_ai.output.messages"],
          ]
        : kind === "tool"
          ? [
              ["Tool arguments", "gen_ai.tool.call.arguments"],
              ["Tool result", "gen_ai.tool.call.result"],
            ]
          : [];
    for (const [title, key] of fields) {
      const sec = section(title);
      if (a[key] !== undefined) {
        let value = a[key];
        if (kind === "model" && Array.isArray(value)) {
          value = value.map((m) => ({
            role: m.role,
            parts: m.parts.map((p) => {
              const { id, ...part } = p;
              return part;
            }),
          }));
        }
        sec.append(el("pre", "", stringify(value)));
      } else
        sec.append(
          el(
            "p",
            "",
            key === "gen_ai.tool.call.result" && s.status.code === "ERROR"
              ? "The tool failed; no successful result was captured."
              : "Not captured for this step. Older runs and content-off runs do not contain these payloads.",
          ),
        );
      body.append(sec);
    }
    if (a["agent300.content.omitted_items"])
      body.append(
        section(
          "Content coverage",
          `${a["agent300.content.omitted_items"]} unsupported items omitted. Do not treat this as complete evidence.`,
        ),
      );
  }
  const meta = section("Technical details"),
    disclosure = el("details"),
    summary = el("summary", "", "IDs and attributes");
  disclosure.append(
    summary,
    el(
      "pre",
      "",
      JSON.stringify(
        { span_id: s.span_id, parent_span_id: s.parent_span_id, attributes: a },
        null,
        2,
      ),
    ),
  );
  meta.append(disclosure);
  body.append(meta);
}
function renderContext() {
  const body = $("context-body");
  body.replaceChildren();
  const r = state.run.run;
  if (!$("content").checked) {
    body.append(
      el(
        "p",
        "hint",
        "Run text is hidden. Enable “Show recorded content” to inspect the prompt and final answer saved with this run.",
      ),
    );
    return;
  }
  const grid = el("div", "context-grid");
  for (const [title, key] of [
    ["USER REQUEST", "prompt"],
    ["FINAL ANSWER", "final_output"],
  ]) {
    const box = el("div");
    box.append(el("h4", "", title));
    box.append(
      el(
        "pre",
        "",
        r.content?.[key] ??
          (key === "final_output" && ["failed", "cancelled"].includes(r.status)
            ? "No final answer: execution did not complete."
            : "Not captured. Enable --capture-content when running the agent to save this content."),
      ),
    );
    grid.append(box);
  }
  body.append(grid);
  if (r.error) {
    const sec = section("Run error");
    sec.append(el("pre", "", stringify(r.error)));
    body.append(sec);
  }
}
function selectEvidence(spanId) {
  state.span = spanId;
  renderTree();
  renderDetails();
  syncLink();
  document
    .getElementById("span-" + spanId)
    ?.scrollIntoView({ behavior: "smooth", block: "center" });
}
function evidenceLinks(ids) {
  const links = el("div", "evidence-links");
  for (const id of ids) {
    const span = state.run.spans.find((s) => s.span_id === id);
    if (!span) continue;
    const button = el(
      "button",
      "evidence-link",
      `${span.name} · ${id.slice(0, 6)}`,
    );
    button.addEventListener("click", () => selectEvidence(id));
    links.append(button);
  }
  return links;
}
function statusPill(view) {
  return el("span", `signal-status ${view.tone}`, view.label);
}
function disclosure(title, cls = "review-disclosure") {
  const details = el("details", cls);
  details.append(el("summary", "", title));
  return details;
}
function renderAnalysis() {
  const body = $("analysis-body");
  body.replaceChildren();
  const report = state.analysis;
  const view = window.ReviewDisplay.behavior(report, state.run.run.status),
    hero = el("div", "review-hero");
  hero.append(statusPill(view));
  body.append(hero);
  if (!report || report.error) {
    hero.append(
      el(
        "p",
        "review-caption",
        report?.error || "No behavioral analysis available.",
      ),
    );
    return;
  }
  const failure = report.failure_summary,
    coverage = report.coverage;
  hero.append(
    el(
      "p",
      "review-caption",
      `${view.warnings} review ${view.warnings === 1 ? "flag" : "flags"} · ${view.errors} recorded call ${view.errors === 1 ? "error" : "errors"} · ${view.observations} ${view.observations === 1 ? "observation" : "observations"}`,
    ),
  );
  if (!report.findings.length && !view.errors)
    hero.append(
      el(
        "p",
        "review-footnote",
        coverage.status === "complete"
          ? "No repeated matching calls found."
          : coverage.status === "not_applicable"
            ? "No tool calls were captured."
            : "Missing capture limits what these rules can establish.",
      ),
    );
  for (const finding of report.findings) {
    const card = disclosure(
        finding.title,
        "finding-disclosure " + finding.severity,
      ),
      content = el("div", "finding-content");
    content.append(
      el("p", "", finding.description),
      evidenceLinks(finding.span_ids),
    );
    card.append(content);
    body.append(card);
  }
  if (view.errors) {
    const card = disclosure(`Recorded failures · ${view.errors}`),
      content = el("div", "finding-content");
    content.append(
      el(
        "p",
        "",
        "Tool/model span errors; propagated wrapper errors are excluded.",
      ),
      evidenceLinks([
        ...failure.failed_tool_span_ids,
        ...failure.failed_model_span_ids,
      ]),
    );
    for (const candidate of failure.recovery_candidates)
      content.append(
        el(
          "p",
          "",
          candidate.later_outcome === "no_recorded_error"
            ? "A later matching call has no recorded error; recovery is possible."
            : "A later matching call also recorded an error.",
        ),
        evidenceLinks([candidate.failed_span_id, candidate.later_span_id]),
      );
    card.append(content);
    body.append(card);
  }
  const meta = disclosure(
    "How this check works",
    "review-disclosure review-meta",
  );
  meta.append(
    el(
      "p",
      "",
      `${coverage.comparable_argument_calls}/${coverage.tool_calls} tool calls have comparable captured arguments. Coverage: ${coverage.status.replaceAll("_", " ")}.`,
    ),
  );
  for (const limitation of report.limitations)
    meta.append(el("p", "", limitation));
  meta.append(
    el(
      "p",
      "",
      `Analyzer: ${report.analyzer_version}. Within-run rules; no extra LLM call or cross-run baseline.`,
    ),
  );
  body.append(meta);
}
function renderIdentityAndVerdict() {
  const r = state.run.run,
    summary = state.runs.find((x) => x.id === state.id),
    identity = $("run-identity");
  identity.replaceChildren();
  $("picker-summary").textContent = summary?.agent || "Saved local executions";
  const demo = $("demo-label");
  demo.hidden = !r.demo;
  demo.textContent =
    r.demo?.kind === "synthetic"
      ? "Sample execution · constructed actions and timing"
      : r.demo?.scenario === "local-news-injected-failure"
        ? "Recorded model execution · fictional local news · one injected retrieval failure"
        : "Recorded execution · fictional demo data";
  for (const [label, value] of [
    ["Task", r.task_definition_id],
    ["Occurrence", r.task_instance_id],
    ["Project", r.project_id],
  ])
    identity.append(el("span", "", `${label}: ${value || "not assigned"}`));
  const banner = $("run-verdict");
  banner.replaceChildren();
  const report = state.analysis;
  if (report?.error) {
    banner.className = "run-verdict";
    banner.append(
      el("strong", "", "Analysis unavailable"),
      el("span", "", report.error),
    );
    return;
  }
  const warnings = report.findings.filter(
      (f) => f.severity === "warning",
    ).length,
    errors =
      report.failure_summary.failed_tool_span_ids.length +
      report.failure_summary.failed_model_span_ids.length;
  const needsReview = warnings > 0 || errors > 0 || r.status === "failed";
  banner.className = `run-verdict${needsReview ? " warning" : ""}`;
  const label = needsReview
    ? `Needs review · ${warnings} rule ${warnings === 1 ? "flag" : "flags"} · ${errors} recorded call ${errors === 1 ? "error" : "errors"}`
    : report.findings.length
      ? `${report.findings.length} behavioral ${report.findings.length === 1 ? "observation" : "observations"} · no review flags`
      : ["insufficient", "partial"].includes(report.coverage.status)
        ? "Analysis has insufficient captured evidence"
        : "No repetition review flags in captured data";
  banner.append(
    el("strong", "", label),
    el(
      "span",
      "",
      Nav.isExample(summary || {})
        ? "Synthetic example — constructed test data, not a live agent execution."
        : "Within-run rule findings. Groundedness is a separate, explicitly requested evaluation below. Cross-run anomaly detection is not implemented.",
    ),
  );
}
$("refresh").addEventListener("click", refresh);
$("project-filter").addEventListener("change", scopeChanged);
$("source-filter").addEventListener("change", scopeChanged);
$("all-tasks").addEventListener("click", () => selectTask(null));
$("search").addEventListener("input", filterAndSelect);
$("filter").addEventListener("change", filterAndSelect);
$("review-filter").addEventListener("change", filterAndSelect);
$("instance-filter").addEventListener("change", filterAndSelect);
$("clear-filters").addEventListener("click", () => {
  resetRunFilters();
  filterAndSelect();
});
$("framework").addEventListener("change", () => {
  if (!state.run) return;
  if (
    !$("framework").checked &&
    !["model", "tool"].includes(
      type(
        state.run.spans.find((s) => s.span_id === state.span) || {
          attributes: {},
        },
      ),
    )
  )
    state.span = state.run.spans.find((s) =>
      ["model", "tool"].includes(type(s)),
    )?.span_id;
  renderTree();
  renderDetails();
  syncLink();
});
$("change-execution").addEventListener("click", () => {
  $("runs-panel").open = true;
});
$("content").addEventListener("change", () => {
  if (state.id) loadRun(state.id);
});
refresh();

function renderGroundedness() {
  const body = $("groundedness-body"),
    report = state.groundedness,
    view = window.ReviewDisplay.grounding(report);
  body.replaceChildren();
  const hero = el("div", "review-hero");
  hero.append(statusPill(view));
  body.append(hero);
  if (view.percent === null) {
    hero.append(
      el("div", "support-score", "—"),
      el(
        "p",
        "review-caption",
        report?.reason ||
          (report?.status === "no_factual_claims"
            ? "No factual claims were identified; no score calculated."
            : "No saved, usable evaluation for this run."),
      ),
      el(
        "p",
        "review-footnote",
        "An unassessed answer has no support percentage.",
      ),
    );
    return;
  }
  const score = el("div", "score-line");
  score.append(
    el(
      "strong",
      "support-score",
      view.percent === 100
        ? "100%"
        : view.percent === 0
          ? "0%"
          : `${view.percent.toFixed(1).replace(/\.0$/, "")}%`,
    ),
    el("span", "score-label", "Claim support"),
  );
  hero.append(score);
  hero.append(
    el(
      "p",
      "review-caption",
      `${view.supported} of ${view.total_claims} assessed claims supported`,
    ),
  );
  const bar = el("div", "support-bar");
  bar.setAttribute("role", "img");
  bar.setAttribute(
    "aria-label",
    `${view.supported} supported, ${view.contradicted} contradicted, ${view.insufficient_evidence} with evidence gaps`,
  );
  for (const [key, tone] of [
    ["supported", "green"],
    ["insufficient_evidence", "yellow"],
    ["contradicted", "red"],
  ]) {
    if (!view[key]) continue;
    const segment = el("span", tone);
    segment.style.width = `${(view[key] / view.total_claims) * 100}%`;
    bar.append(segment);
  }
  hero.append(bar);
  const counts = el("div", "claim-counts");
  for (const [key, label, tone] of [
    ["supported", "Supported", "green"],
    ["insufficient_evidence", "Evidence gaps", "yellow"],
    ["contradicted", "Contradicted", "red"],
  ])
    counts.append(el("span", tone, `${view[key]} ${label}`));
  hero.append(counts);
  hero.append(
    el(
      "p",
      "review-footnote",
      "Share of assessed claims supported by captured sources. This is not model confidence or a guarantee of truth.",
    ),
  );
  if (!$("content").checked) {
    const button = el(
      "button",
      "secondary-button inspect-claims",
      "Inspect claims & evidence",
    );
    button.addEventListener("click", () => {
      $("content").checked = true;
      loadRun(state.id);
    });
    hero.append(
      button,
      el("p", "privacy-note", "Loads captured text for this run."),
    );
  } else {
    const claims = disclosure(`Claims & evidence · ${report.claims.length}`);
    claims.open = true;
    for (const claim of report.claims) {
      const item = disclosure(claim.claim, "claim-item"),
        head = item.querySelector("summary");
      head.append(
        el(
          "span",
          `claim-verdict ${claim.verdict}`,
          claim.verdict === "insufficient_evidence"
            ? "Evidence gap"
            : claim.verdict === "contradicted"
              ? "Contradicted"
              : "Supported",
        ),
      );
      const detail = el("div", "claim-evidence");
      detail.append(
        el("p", "", claim.explanation),
        el("p", "answer-excerpt", `Answer: “${claim.answer_excerpt}”`),
      );
      for (const citation of claim.citations)
        detail.append(
          el("blockquote", "", citation.quote),
          el(
            "small",
            "source-reference",
            `Captured source ${citation.source_id}`,
          ),
        );
      detail.append(
        evidenceLinks([
          ...new Set(
            claim.citations
              .map(
                (c) =>
                  report.sources.find((s) => s.source_id === c.source_id)
                    ?.model_span_id,
              )
              .filter(Boolean),
          ),
        ]),
      );
      item.append(detail);
      claims.append(item);
    }
    body.append(claims);
  }
  const meta = disclosure(
    "Evaluation details & limitations",
    "review-disclosure review-meta",
  );
  const timestamp = new Date(report.created_at);
  meta.append(
    el(
      "p",
      "",
      `Evaluator: ${report.evaluator.returned_model || report.evaluator.requested_model} · ${Number.isNaN(timestamp.valueOf()) ? report.created_at : timestamp.toLocaleString()}`,
    ),
    el(
      "p",
      "",
      `Prompt: ${report.prompt_version}. Saved evaluation; viewing this page makes no model calls.`,
    ),
    el(
      "p",
      "",
      "The LLM extracts claims and judges support. Code checks quotations and calculates counts. Claims have equal weight; extraction and judgments can be wrong. Any contradiction produces a red status regardless of the support percentage.",
    ),
  );
  const demo = state.run.run.demo;
  if (demo?.kind === "synthetic")
    meta.append(
      el(
        "p",
        "",
        `Synthetic variant: ${demo.scenario}. Based on captured trace ${demo.based_on_trace_id || "not recorded"}.`,
      ),
    );
  body.append(meta);
}

function renderComparison() {
  const body = $("comparison-body"),
    report = state.comparison;
  body.replaceChildren();
  if (!report || report.error) {
    body.append(
      el("p", "comparison-note", report?.error || "Comparison unavailable."),
    );
    return;
  }
  const intro = el("div", "comparison-intro");
  intro.append(
    el(
      "strong",
      "",
      `${report.baseline_count} matching ${report.baseline_count === 1 ? "run" : "runs"}`,
    ),
    el(
      "span",
      "",
      report.status === "available"
        ? report.selected_synthetic
          ? "Average of matching recorded executions."
          : report.baseline_count === 1
            ? "Only this execution has a matching capture."
            : "Average includes this execution."
        : report.reason,
    ),
  );
  body.append(intro);
  if (report.selected_synthetic)
    body.append(
      el(
        "p",
        "comparison-note",
        "Selected run is synthetic. Its tool/error counts are constructed; synthetic duration is not compared.",
      ),
    );
  if (report.status === "no_baseline") {
    const note = disclosure(
      "Why there is no baseline",
      "review-disclosure review-meta",
    );
    note.append(
      el("p", "", report.cohort_rule),
      el(
        "p",
        "",
        "More comparable recorded executions are needed. Missing comparisons are not treated as anomalies.",
      ),
    );
    body.append(note);
    return;
  }
  const table = el("table", "comparison-table"),
    head = el("thead"),
    hr = el("tr");
  for (const title of ["Metric", "Selected run", "Average", "Difference"])
    hr.append(el("th", "", title));
  head.append(hr);
  table.append(head);
  const rows = el("tbody");
  const labels = {
    duration_ms: "Run duration",
    tokens: "Total tokens",
    model_calls: "Model calls",
    tool_calls: "Tool calls",
    call_errors: "Recorded call errors",
  };
  function format(key, value) {
    return value == null
      ? "—"
      : key === "duration_ms"
        ? time(value)
        : count(value);
  }
  for (const metric of report.metrics) {
    const row = el("tr");
    let delta = "—";
    if (metric.delta != null) {
      delta =
        metric.delta === 0
          ? "No difference"
          : `${metric.delta > 0 ? "+" : "−"}${format(metric.key, Math.abs(metric.delta))}`;
      if (metric.relative_percent != null && metric.delta !== 0)
        delta += ` (${metric.relative_percent > 0 ? "+" : ""}${metric.relative_percent.toFixed(1)}%)`;
    }
    for (const value of [
      labels[metric.key] || metric.key,
      format(metric.key, metric.selected),
      format(metric.key, metric.baseline_mean),
      delta,
    ])
      row.append(el("td", "", value));
    rows.append(row);
  }
  table.append(rows);
  const wrap = el("div", "comparison-scroll");
  wrap.append(table);
  body.append(wrap);
  const details = disclosure(
    "Baseline selection & limitations",
    "review-disclosure review-meta",
  );
  details.append(
    el("p", "", report.cohort_rule),
    el(
      "p",
      "",
      "Each metric uses only available complete values. Missing data is not zero; a zero average has no percentage difference. Grounding is shown separately in Answer grounding, not averaged into performance.",
    ),
  );
  for (const limitation of report.limitations)
    details.append(el("p", "", limitation));
  for (const [reason, n] of Object.entries(report.excluded))
    details.append(
      el("p", "", `${reason.replaceAll("_", " ")}: ${n} excluded`),
    );
  if (report.baseline_run_ids.length) {
    const links = el("div", "evidence-links");
    for (const id of report.baseline_run_ids.filter((id) => id !== state.id)) {
      const button = el(
        "button",
        "evidence-link",
        `Inspect matching run ${id.slice(0, 8)}`,
      );
      button.addEventListener("click", () => {
        resetRunFilters();
        $("source-filter").value = "all";
        renderGroups();
        renderInstances();
        loadRun(id, { reveal: true });
      });
      links.append(button);
    }
    details.append(links);
  }
  body.append(details);
}

function syncLink() {
  const url = new URL(location.href);
  if (state.id) url.searchParams.set("run", state.id);
  if (state.span) url.searchParams.set("step", state.span);
  if ($("content").checked) url.searchParams.set("content", "1");
  else url.searchParams.delete("content");
  history.replaceState(null, "", url);
}
function renderIssueStrip() {
  const strip = $("issue-strip");
  strip.replaceChildren();
  const report = state.analysis;
  if (!report || report.error) {
    strip.hidden = true;
    return;
  }
  const errors = [
      ...report.failure_summary.failed_tool_span_ids,
      ...report.failure_summary.failed_model_span_ids,
    ],
    warning = report.findings.find((f) => f.severity === "warning");
  strip.hidden = !errors.length && !warning;
  if (strip.hidden) return;
  const label = errors.length
    ? `${errors.length} recorded call ${errors.length === 1 ? "failure" : "failures"}`
    : warning.title;
  strip.append(
    el("strong", "", label),
    el(
      "span",
      "",
      errors.length
        ? "Execution outcome and individual call status are separate."
        : "Heuristic flag · inspect the matching calls.",
    ),
  );
  const button = el("button", "issue-button", "Inspect evidence →");
  button.addEventListener("click", () =>
    selectEvidence(errors[0] || warning.span_ids[0]),
  );
  strip.append(button);
}
