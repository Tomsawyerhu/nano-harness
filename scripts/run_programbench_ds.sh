# OPENAI_API_KEY="${OPENAI_API_KEY:?set OPENAI_API_KEY}" mini-extra programbench \
#     --environment-class docker \
#     -c src/minisweagent/config/benchmarks/programbench.yaml \
#     -c src/minisweagent/config/benchmarks/programbench_bailian.yaml \
#     -c model.tool_names='["bash"]' \
#     --model deepseek-v4-pro \
#     -o runs/programbench_bailian_ds4pro_bash \
#     --workers 4

OPENAI_API_KEY="${OPENAI_API_KEY:?set OPENAI_API_KEY}" mini-extra programbench \
    --environment-class docker \
    -c src/minisweagent/config/benchmarks/programbench.yaml \
    -c src/minisweagent/config/benchmarks/programbench_bailian.yaml \
    --model deepseek-v4-pro \
    -o runs/programbench_bailian_ds4pro_tools \
    --workers 4

OPENAI_API_KEY="${OPENAI_API_KEY:?set OPENAI_API_KEY}" mini-extra programbench \
    --environment-class docker \
    -c src/minisweagent/config/benchmarks/programbench.yaml \
    -c src/minisweagent/config/benchmarks/programbench_bailian.yaml \
    -c model.tool_names='["bash"]' \
    --model deepseek-v4-pro \
    -o runs/programbench_bailian_ds4pro_planning \
    --planning \
    --workers 4

OPENAI_API_KEY="${OPENAI_API_KEY:?set OPENAI_API_KEY}" mini-extra programbench \
    --environment-class docker \
    -c src/minisweagent/config/benchmarks/programbench.yaml \
    -c src/minisweagent/config/benchmarks/programbench_bailian.yaml \
    -c model.tool_names='["bash"]' \
    -o runs/programbench_bailian_ds4pro_special_subagents \
    --model deepseek-v4-pro \
    --subagents behavior_analyst,differential_tester,submission_reviewer \
    --workers 4

OPENAI_API_KEY="${OPENAI_API_KEY:?set OPENAI_API_KEY}" mini-extra programbench \
    --environment-class docker \
    -c src/minisweagent/config/benchmarks/programbench.yaml \
    -c src/minisweagent/config/benchmarks/programbench_bailian.yaml \
    -c model.tool_names='["bash"]' \
    -o runs/programbench_bailian_ds4pro_generic_subagents \
    --model deepseek-v4-pro \
    --generic-subagents \
    --workers 4

OPENAI_API_KEY="${OPENAI_API_KEY:?set OPENAI_API_KEY}" mini-extra programbench \
    --environment-class docker \
    -c src/minisweagent/config/benchmarks/programbench.yaml \
    -c src/minisweagent/config/benchmarks/programbench_bailian.yaml \
    -c model.tool_names='["bash"]' \
    -c agent.skills.skills_dirs='["skills"]' \
    --model deepseek-v4-pro \
    -o runs/programbench_bailian_ds4pro_skills \
    --skills \
    --workers 8

OPENAI_API_KEY="${OPENAI_API_KEY:?set OPENAI_API_KEY}" mini-extra programbench \
  --environment-class docker \
  -c src/minisweagent/config/benchmarks/programbench.yaml \
  -c src/minisweagent/config/benchmarks/programbench_bailian.yaml \
  -c agent.skills.skills_dirs='["skills"]' \
  --model deepseek-v4-pro \
  -o runs/programbench_bailian_ds4pro_all \
  --planning \
  --skills \
  --subagents behavior_analyst,differential_tester,submission_reviewer \
  --workers 4

OPENAI_API_KEY="${OPENAI_API_KEY:?set OPENAI_API_KEY}" mini-extra programbench \
    --environment-class docker \
    -c src/minisweagent/config/benchmarks/programbench.yaml \
    -c src/minisweagent/config/benchmarks/programbench_bailian.yaml \
    -c model.tool_names='["bash"]' \
    --model deepseek-v4-pro \
    -o runs/programbench_bailian_ds4pro_context \
    --context-compact \
    --workers 4