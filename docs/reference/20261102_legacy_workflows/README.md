# Historical Workflow Reference

These manuals preserve the documentation that preceded the 2026-11-02 cleanup.
Their original bytes are retained for comparison with the previous Git version.
Commands are described as run from the repository root, not this directory.

| Snapshot | Contents |
| --- | --- |
| [README.original.md](README.original.md) | Installation, private configuration setup, original local output commands, macOS/NAS operation, data layout, batch/episode tools, old matrices, figures, and reports |
| [experiments.original.md](experiments.original.md) | Episode coverage, BSSE sampling, calibration, historical main matrix and ablations, profile budget curves, and table/figure generation |

Statements such as "current", "main", "required", "primary", or "winning" in
these snapshots describe the previous workflow. They do not establish support
for the current preference-adaptation contribution or authorize model calls.
The old result interpretation must also follow the
[historical result disposition](../../plans/20261028_execution/legacy-results-disposition.csv).

Start new work at the
[execution plan](../../plans/20261028_execution/README.md).
Historical NAS outputs and sealed local audit evidence stay read-only. Existing
code/configuration is retained until its actual dependencies and its role in
the G1 task contract are established; being outside the active route does not
by itself mean that a file is safe to delete.
