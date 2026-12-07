# Eval: traceback-timing (2026-12-07 10:51 UTC)

| Scenario | Answer | Service | Category | Explanation | Rejected evidence | Judge rounds | Cost | Time |
|---|---|---|---|---|---|---|---|---|
| bad-deploy-payments | payments (code_change) | yes | yes | yes | 3/17 | 1 | $0.058 | 33s |
| db-pool-exhaustion | orders (resource_exhaustion) | yes | yes | yes | 1/12 | 1 | $0.058 | 39s |
| gateway-timeout-config | gateway (config_change) | yes | yes | yes | 1/14 | 1 | $0.057 | 34s |
| memory-leak-orders | orders (code_change) | yes | yes | yes | 5/20 | 2 | $0.080 | 53s |
| payment-provider-errors | payments (dependency_error) | yes | yes | yes | 0/10 | 1 | $0.067 | 44s |
| pool-exhaustion-with-noise | orders (resource_exhaustion) | yes | yes | yes | 0/27 | 2 | $0.110 | 68s |
| postgres-down | postgres (infrastructure) | yes | yes | yes | 1/28 | 3 | $0.157 | 88s |
| slow-payment-provider-mild | payment provider (dependency_latency) | yes | yes | yes | 7/22 | 2 | $0.091 | 59s |
| slow-payment-provider | payment provider (dependency_latency) | yes | yes | yes | 3/10 | 1 | $0.053 | 34s |
| slow-provider-with-harmless-deploy | payment provider (dependency_latency) | yes | yes | yes | 1/16 | 1 | $0.064 | 38s |

- **Root cause correct (service and category): 10/10 (100%)**
- Service correct: 10/10 (100%)
- Category correct: 10/10 (100%)
- Explanation correct (LLM-graded): 10/10 (100%)
- Evidence rejected by the Judge: 22/176
- Errors: 0
- Mean cost $0.079, total $0.79
- Mean time 49s

Settings: judge_effort=medium, judge_max_iterations=2, judge_model=claude-sonnet-5-5, planner_effort=medium, planner_model=claude-sonnet-5-5, reporter_effort=medium, reporter_model=claude-sonnet-5-5, worker_effort=low, worker_max_tool_calls=6, worker_model=claude-haiku-5-5
