# Official inference search configs

## `rollout4_sampled.json` — official OTS inference config (2026-12-24)

- Candidate: `v49a_e2.onnx` (sha256
  `6e64b191d1b17d237a084c85e877f13fb1ceebcbb761bdf3ec57bcd2908a3a71`)
  + this SearchConfig.
- Config sha256:
  `d8074d8e4e7d3242418756a98fe54b4ec7756291aa01cf11f4ea86172cfda9a1`.
- Settings: `payoff=rollout`, `rollout_count=4`, `rollout_max_turns=30`,
  `opp_first_action=sampled`, `blend_weight=0.5`, `prior_weight=0.15`,
  `time_limit_ms=1500`, `top_k_per_slot=2`, `max_joint_candidates=2`,
  `opp_top_k_per_slot=1`, `opp_max_joint_candidates=1`,
  `max_targets_per_move=2`, `roll_branches=4`.
- Evidence: plan 010 step 4 (`docs/DIAGNOSTICS.md` §7.61) and plan 011
  promotion gate (`docs/DIAGNOSTICS.md` §7.62): confirmatory OTS 4,096 games
  2,465-1,631-0, wr .6018, 95% CI [.5867,.6167]; tactic matrix OTS 20/27,
  search_harm 0; human OTS ≥1300 replay non-inferiority within 2pp
  (31 replays/683 slots, small-sample limitation); live parity tests
  `test_shallow_search.py` 17 OK / `test_showdown_client.py` 33 OK.
- Known limitation / waiver: on the 27-scenario tactic set,
  `rollout_unfinished` is 8/216=3.70% (>0.1% preregistered threshold), all
  from `last_respects` hitting the 30-turn horizon (not step errors); formal
  G1 4v4 eval is 0/226,480 and G3 is 0/3,440. User explicitly accepted this
  waiver on 2026-12-24 without changing the threshold or config.
- Deployment: OTS only. CTS, non-greedy, request-illegal candidates, or
  timeout (including partial timeout) fall back to the plain policy and
  increment search health counters. Live `search_health` is recorded as a
  per-battle delta; candidate validation also enforces active-slot legality,
  `allowed_team_indices`, and per-slot Mega eligibility.
- The `OnnxPolicy` library default remains `shallow_search=False` to keep old
  baselines reproducible. Official deployment/eval must pass this config
  explicitly, e.g. `play.py --shallow-search-config <this file>` or
  `eval_cross_team.py --shallow-search --search-config <this file>`.
- Live ranked games remain frozen until separately approved; this config is
  not a claim of Top-500 ladder strength.
