OPENAI_API_KEY="${OPENAI_API_KEY:?set OPENAI_API_KEY}" mini-extra programbench \
    --environment-class docker \
    -c src/minisweagent/config/benchmarks/programbench.yaml \
    -c src/minisweagent/config/benchmarks/programbench_bailian.yaml \
    -c model.tool_names='["bash"]' \
    --model qwen3.7-max \
    -o runs/programbench_bailian_qwen37 \
    --workers 8

OPENAI_API_KEY="${OPENAI_API_KEY:?set OPENAI_API_KEY}" mini-extra programbench \
    --environment-class docker \
    -c src/minisweagent/config/benchmarks/programbench.yaml \
    -c src/minisweagent/config/benchmarks/programbench_bailian.yaml \
    --model qwen3.7-max \
    -o runs/programbench_bailian_qwen37_tools \
    --workers 4

OPENAI_API_KEY="${OPENAI_API_KEY:?set OPENAI_API_KEY}" mini-extra programbench \
    --environment-class docker \
    -c src/minisweagent/config/benchmarks/programbench.yaml \
    -c src/minisweagent/config/benchmarks/programbench_bailian.yaml \
    -c model.tool_names='["bash"]' \
    --model qwen3.7-max \
    -o runs/programbench_bailian_qwen37_context \
    --context-compact \
    --workers 12

OPENAI_API_KEY="${OPENAI_API_KEY:?set OPENAI_API_KEY}" mini-extra programbench \
    --environment-class docker \
    -c src/minisweagent/config/benchmarks/programbench.yaml \
    -c src/minisweagent/config/benchmarks/programbench_bailian.yaml \
    -c model.tool_names='["bash"]' \
    --model qwen3.7-max \
    -o runs/programbench_bailian_qwen37_planning_bash \
    --planning \
    --workers 12

OPENAI_API_KEY="${OPENAI_API_KEY:?set OPENAI_API_KEY}" mini-extra programbench \
    --environment-class docker \
    -c src/minisweagent/config/benchmarks/programbench.yaml \
    -c src/minisweagent/config/benchmarks/programbench_bailian.yaml \
    -c model.tool_names='["bash"]' \
    -o runs/programbench_bailian_qwen37_generic_subagents \
    --generic-subagents \
    --workers 16

OPENAI_API_KEY="${OPENAI_API_KEY:?set OPENAI_API_KEY}" mini-extra programbench \
    --environment-class docker \
    -c src/minisweagent/config/benchmarks/programbench.yaml \
    -c src/minisweagent/config/benchmarks/programbench_bailian.yaml \
    -c model.tool_names='["bash"]' \
    -c agent.skills.skills_dirs='["skills"]' \
    --model qwen3.7-max \
    -o runs/programbench_bailian_qwen37_skills \
    --skills \
    --workers 16
