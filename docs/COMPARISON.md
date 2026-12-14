# Compare matching runs

The viewer shows the selected execution, the arithmetic mean, and the difference
for duration, tokens, model calls, tool calls, and recorded call errors.
The mean includes the selected execution if eligible and uses both older and
newer matching runs. With one matching execution, the mean is that run's value.

Matching still requires the same project, agent, task definition, configured
model, captured prompt and instructions, tool names, and distinct successful
tool results. Repetition and failed calls do not add distinct successful results.
Only closed, completed recorded executions contribute; duplicate captures and
synthetic samples are excluded. A synthetic selection can be compared with a
recorded cohort without contributing its constructed values to the mean.

Each metric uses available values only. Partial token totals are excluded, and a
zero mean has no percentage difference. These differences describe the saved
executions and do not establish anomalies. Groundedness remains separate.

The local read-only endpoint is `GET /api/runs/ID/comparison`. Version 2 returns
`baseline_mean` per metric and retains per-metric sample counts in the API, though
the table does not display them. No prompts or source content are returned.
No model calls or database migration are needed. Restart the viewer to load the
new backend.
