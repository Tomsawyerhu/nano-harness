#!/usr/bin/env bash
set -euo pipefail

# Run ProgramBench with every harness enabled in one agent.
#
# This is not a sequential A/B harness runner. It launches a single ProgramBench
# run where the agent has the normal tool harness plus:
#   - context compact
#   - planning
#   - on-demand skills
#   - ProgramBench-specialized subagents
#
# Usage:
#   OPENAI_API_KEY=... scripts/run_programbench_all_harnesses.sh
#   OPENAI_API_KEY=... scripts/run_programbench_all_harnesses.sh --slice 0:10
#   MODEL=qwen3.7-max WORKERS=8 OPENAI_API_KEY=... scripts/run_programbench_all_harnesses.sh --redo-existing
#
# Any arguments passed to this script are forwarded to `mini-extra programbench`,
# so use them for common selectors such as --slice, --filter, or --redo-existing.

: "${OPENAI_API_KEY:?Set OPENAI_API_KEY before running this script.}"

MODEL="${MODEL:-qwen3.7-max}"
WORKERS="${WORKERS:-16}"
OUTPUT_DIR="${OUTPUT_DIR:-runs/programbench_bailian_qwen37_all_harnesses}"

echo "==== Running ProgramBench all-harness agent ===="
echo "model=${MODEL}"
echo "output=${OUTPUT_DIR}"
echo "workers=${WORKERS}"
echo "subagents=behavior_analyst,differential_tester,submission_reviewer"

mini-extra programbench \
  --environment-class docker \
  -c src/minisweagent/config/benchmarks/programbench.yaml \
  -c src/minisweagent/config/benchmarks/programbench_bailian.yaml \
  -c agent.skills.skills_dirs='["skills"]' \
  --model "$MODEL" \
  -o "$OUTPUT_DIR" \
  --context-compact \
  --planning \
  --skills \
  --subagents behavior_analyst,differential_tester,submission_reviewer \
  --workers "$WORKERS" \
  "$@"

echo
echo "==== All-harness ProgramBench run finished ===="
