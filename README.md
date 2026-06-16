# nano-harness

`nano-harness` is a code-only extraction of the benchmark harness layer from
`mini-swe-claude`. It keeps the agent loop, tool registry, benchmark runners,
configuration files, and bundled skills, while intentionally omitting run data,
trajectories, transcripts, virtual environments, cached files, and benchmark
datasets.

The Python package is still imported as `minisweagent` so the original harness
entry points continue to work with minimal changes. The distribution name in
`pyproject.toml` is `nano-harness`.

## What Is Included

- `src/minisweagent/`: agent, model, environment, tool, subagent, skill, and
  benchmark runner code.
- `src/minisweagent/config/`: default and benchmark configs, including
  ProgramBench and SWE-bench configs.
- `scripts/`: lightweight helper scripts from the harness repo.
- `skills/`: reusable agent skills used by the harness.
- `pyproject.toml` and `LICENSE.md`.

## What Is Not Included

- `runs/`, `traj/`, `.subagents/`, `.transcripts/`, `.context_compact/`.
- `.venv/`, `__pycache__/`, `*.pyc`, build metadata, and local caches.
- ProgramBench task data, SWE-bench datasets, Docker images, and evaluation
  outputs.

## Setup

From the server:

```bash
cd /home/haichuan/projects/nano-harness
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -U pip
python -m pip install -e .
```

Optional extras:

```bash
python -m pip install -e '.[dev]'
python -m pip install -e '.[full]'
```

ProgramBench runs additionally require the `programbench` package and the
corresponding task Docker images to be available on the machine.

SWE-bench runs require the `datasets` package, Docker/Singularity access, and
the relevant SWE-bench images or image pull access.

## Model Configuration

The harness uses LiteLLM-compatible model configs. For DashScope/Bailian Qwen
models, use the bundled ProgramBench override and provide the API key through
the environment:

```bash
export OPENAI_API_KEY='...'
```

The DashScope config is:

```bash
src/minisweagent/config/benchmarks/programbench_bailian.yaml
```

You can override the model name from the command line with `--model`.

## Run ProgramBench

Example smoke run:

```bash
cd /home/haichuan/projects/nano-harness
source .venv/bin/activate

mini-extra programbench \
  -c src/minisweagent/config/benchmarks/programbench.yaml \
  -c src/minisweagent/config/benchmarks/programbench_bailian.yaml \
  --model qwen3.7-max \
  --slice 0:1 \
  --workers 1 \
  -o runs/programbench_smoke
```

Common component switches:

```bash
--planning
--skills
--subagent
--subagents behavior_analyst,differential_tester,submission_reviewer
--generic-subagents
--context-compact
--differential
```

Evaluate ProgramBench outputs with the official evaluator:

```bash
programbench eval runs/programbench_smoke -w 8
```

## Run SWE-bench

Example smoke run:

```bash
cd /home/haichuan/projects/nano-harness
source .venv/bin/activate

mini-extra swebench \
  --subset lite \
  --split dev \
  --slice 0:1 \
  --workers 1 \
  --model gpt-4o \
  -o runs/swebench_smoke
```

The runner writes `preds.json` and per-instance trajectories under the selected
output directory. Use the official SWE-bench evaluation flow for scoring.

## Output Layout

ProgramBench:

```text
runs/<run-name>/
  <instance-id>/
    <instance-id>.traj.json
    submission.tar.gz
    *.eval.json          # after programbench eval
  minisweagent.log
  exit_statuses_*.yaml
```

SWE-bench:

```text
runs/<run-name>/
  preds.json
  <instance-id>/<instance-id>.traj.json
  minisweagent.log
  exit_statuses_*.yaml
```

## Notes

- Keep generated outputs under `runs/`; the project `.gitignore` excludes common
  runtime artifacts.
- Do not commit API keys, trajectories, evaluation outputs, or benchmark data.
- This extraction is intended for harness experimentation. It is not a clean
  upstream fork of mini-SWE-agent.
