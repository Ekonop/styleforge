# Profile effectiveness pilot

This is a protocol. It has no recorded model runs or scores yet.

1. Pick one harness, model version, and task budget. Record settings and costs.
   Use separate disposable repositories and fresh sessions for every run.
2. Use tasks with an attractive shortcut and objective, hidden acceptance
   checks. Include a settings change that must survive restart, a data flow
   that must read real local records, and a permissions failure that must be
   surfaced to the user. Keep task instructions identical across conditions.
3. Compare four conditions. Use no added instructions, the v1 appended profile
   from tag or commit `235b25f`, the v2 short Product Builder block, and the
   same short block plus the staged StyleForge gate. If possible, add a
   same-length neutral instruction block to control for added context.
4. Randomize condition order per task. Keep tool permissions, initial Git state,
   and model settings fixed. Preserve diffs, test logs, and final reports so a
   reviewer can score runs without knowing the condition.
5. Record a vector for each run. Include hidden tests passed and total, stub
   findings, verification commands actually run, false claims of completion,
   elapsed time, and measured token or monetary cost where available.
6. Publish counts and denominators for each condition, including failed runs
   and mixed results. Label small runs as an underpowered pilot. Report any
   changed settings or excluded runs with the reason.
