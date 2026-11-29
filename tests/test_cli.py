"""Smoke tests for the ``recommender`` command-line interface."""
import sys

from src import cli


def _run(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["recommender", *argv])
    cli.main()


def test_cli_search(monkeypatch, capsys):
    _run(monkeypatch, "search", "open-source vector database for Python", "--top-k", "2")
    output = capsys.readouterr().out
    assert "Ranked Recommendations" in output


def test_cli_evaluate(monkeypatch, capsys):
    _run(monkeypatch, "evaluate")
    output = capsys.readouterr().out
    assert "Model Comparison Benchmark" in output
    assert "nDCG@5" in output


def test_cli_audit(monkeypatch, capsys):
    _run(monkeypatch, "audit", "--limit", "5")
    output = capsys.readouterr().out
    assert "Audit Events" in output


def test_cli_without_command_prints_help(monkeypatch, capsys):
    _run(monkeypatch)
    output = capsys.readouterr().out
    assert "Available commands" in output


def test_cli_doctor(monkeypatch, capsys):
    _run(monkeypatch, "doctor")
    output = capsys.readouterr().out
    assert "LoRA environment doctor" in output
