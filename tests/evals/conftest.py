"""Collects eval results and prints a summary (pass rate, tool calls, tokens, time) per model;
also writes var/evals/<model>-last-run.json."""

import json
from pathlib import Path
from typing import Any

import pytest

from tests.support.app_server import ROOT

RESULTS: list[dict[str, Any]] = []


def pytest_terminal_summary(terminalreporter: Any) -> None:
    if not RESULTS:
        return
    write = terminalreporter.write_line
    for model in sorted({r["model"] for r in RESULTS}):
        rows = [r for r in RESULTS if r["model"] == model]
        passed = sum(1 for r in rows if not r["failures"])
        tokens_in = sum(r["input_tokens"] for r in rows)
        tokens_out = sum(r["output_tokens"] for r in rows)
        write("")
        write(f"assistant evals ({model}): {passed}/{len(rows)} passed")
        for r in rows:
            mark = "PASS" if not r["failures"] else "FAIL"
            write(
                f"  {mark} {r['case']:<22} tools={','.join(r['tools']) or '-':<60} "
                f"tokens={r['input_tokens']}/{r['output_tokens']} {r['seconds']:.1f}s"
            )
            for failure in r["failures"]:
                write(f"       - {failure}")
        write(f"  total tokens in/out: {tokens_in}/{tokens_out}")
        out = ROOT / "var" / "evals"
        out.mkdir(parents=True, exist_ok=True)
        Path(out / f"{model}-last-run.json").write_text(json.dumps(rows, indent=2))


@pytest.fixture
def eval_results() -> list[dict[str, Any]]:
    return RESULTS
