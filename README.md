# GuideLLM regression lab

**How can 14 requests produce 15 rows?** In one conversation, a failed branch can cause a running sibling to be reported as cancelled. The sibling can then finish successfully. Both rows have the same GuideLLM request ID.

[Scheduler PR #1727](https://github.com/vllm-project/guidellm/pull/1727) · [中文复盘](docs/accounting.zh-CN.md) · [Public tests](tests/test_accounting.py) · [Replay counts](evidence/replay.csv) · [Scheduler issue #1725](https://github.com/vllm-project/guidellm/issues/1725) · [Streaming issue #1724](https://github.com/vllm-project/guidellm/issues/1724)

## Reproduce without a model

Use Python 3.12 and uv. Run from this repository. The first setup downloads the GuideLLM development dependencies. The tests run locally, using a synthetic stream and an event-controlled worker. They import an upstream test helper, so keep the source checkout.

```bash
LAB="$PWD"
git clone https://github.com/vllm-project/guidellm.git /tmp/guidellm-lab-checkout
cd /tmp/guidellm-lab-checkout
git checkout --detach b997c7b2fcd3f9137e1415d92576c02d10e8ecfc
uv sync --frozen --group dev --python 3.12
check_accounting() {
  EXPECT_SCHEDULER="$1" EXPECT_ABORT="$2" PYTHONPATH="$PWD/src:$PWD" \
    uv run --no-sync python -m pytest -c pyproject.toml -s -q --import-mode=importlib \
    "$LAB/tests/test_accounting.py"
}
check_accounting 0 0
git fetch https://github.com/sweetcoolhl-maker/guidellm.git fix/branch-terminal-accounting
git checkout --detach 39ca06106abcbe5bb90912e89f0c179294c99d93
check_accounting 1 0
```

A passing baseline test confirms the bug. Compare the printed terminal events. The baseline reports left/error, right/cancelled, right/completed with a stale error. The candidate reports left/error and right/completed with a clean result. The first argument selects the expected scheduler behavior. The second controls the expected treatment of an explicit abort.

To compare [PR #1726](https://github.com/vllm-project/guidellm/pull/1726) at the tested revision, continue in the same disposable checkout with the scheduler candidate selected.

```bash
git fetch origin refs/pull/1726/head
git diff b997c7b 1038e16a5e2c52ab7c99cabe18759d1ee7ab3dd3 -- src/ | git apply
check_accounting 1 1726
```

The four stream cases check explicit abort, length, stop and missing reason. Usage arrives after content. The worker case triggers an ordinary error independently of the streaming change. These five tests check two mechanisms separately. The larger replay below exercised them together.

## Controlled HTTP replay

| Setup | Scenario | Sent | Report rows | Duplicated request IDs |
| --- | --- | ---: | ---: | ---: |
| Base | Ordinary error | 14 | 15 | 1 |
| Scheduler change | Ordinary error | 14 | 14 | 0 |
| #1726 | One abort | 14 | 15 | 1 |
| #1726 + scheduler | One abort | 14 | 14 | 0 |
| #1726 + scheduler | Both abort | 14 | 14 | 0 |
| #1726 + scheduler | Normal | 18 | 18 | 0 |

The replay used the documented multiple-branch graph, two sessions, one worker and 18 planned nodes. A loopback server held the sixth response until the fifth could fail. Captured vLLM streams were reused across requests. Some streams contained 256 tokens against a 128-token request cap. Count by GuideLLM request ID because server IDs repeat. The CSV summarizes that separate experiment. The small public tests do not regenerate the CSV.

The controlled order demonstrates reporting behavior. It provides no production frequency, throughput estimate or proof of a specific token saving. A backend that never finishes can still hold a slot without a timeout or a global stop.

The tests and notes were prepared with OpenAI Codex. GuideLLM is an independent upstream project.
