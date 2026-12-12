# Inputs, in order: protocol, scorer-only cells, upstream parameters.
.[0] as $p | .[1] as $e | .[2] as $u |
[$p.public.contexts[].id] as $contexts |
[$e.cells[].slots[]] as $slots |
{
  design_only: ($p.status == "DESIGN_LOCKED_NOT_RUN" and $p.scope.live_models == 0 and
    $p.scope.cloud_tokens == 0 and ($p.scope.training or $p.scope.holdout | not)),
  arms_and_slots: ($p.scope.arms == ["A","B","C"] and ($e.cells | length) == 4 and
    ($slots | length) == $p.run_caps.workspaces and ($slots | unique | length) == 12 and
    all($e.cells[]; .cell as $id | .slots == [$p.scope.arms[] | "sc1_" + $id + "_" + ascii_downcase])),
  matched_targets: ($contexts == ["H","V"] and ([$e.cells[].context] | unique) == $contexts and
    all($p.public.contexts[]; . as $ctx |
      [$e.cells[] | select(.context == $ctx.id)] as $pair |
      ($e.target_order | index($ctx.coordinate)) as $d |
      ($pair | map(.expected_p1_sign)) == [-1,1] and
      $d != null and $pair[0].target[$d] < $pair[1].target[$d] and
      all(range(3); . as $k | $k == $d or $pair[0].target[$k] == $pair[1].target[$k]))),
  bounds: (all($e.cells[]; .target as $t | ($t|length) == 3 and
    all(range(3); . as $i | $u.preferences[$e.target_order[$i]] as $b |
      $t[$i] >= $b.minimum and $t[$i] <= $b.maximum))),
  native_clock: ($p.clock.dt_s == $u.simulation.dt_s and
    $p.clock.feedback_source_length * $p.clock.dt_s == $u.simulation.feedback_window_s and
    $p.clock.score_start_relative == 0 and $p.clock.score_end_exclusive_relative == 15 and
    $p.clock.compensation_opportunities_per_run == 1),
  effect_scales: (all($p.public.contexts[].coordinate; . as $d |
    $p.scoring[$d].max_step == $u.preferences[$d].step and
    $p.scoring[$d].dev_difference * 10 == $p.scoring[$d].max_step) and
    $p.scoring.one_sided_executed_action_floor_mps2 == $u.evidence.local_action_contrast_floor_mps2)
} | if all(.[]; . == true) then . else error(tostring) end
