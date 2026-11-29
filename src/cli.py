"""Command-Line Interface (CLI) for the Agentic Digital Product Recommender."""
import argparse
import asyncio
import sys
from pathlib import Path
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from src.agents.orchestrator import orchestrator
from src.config import settings
from src.models.query import UserQuery
from src.lora.bootstrap import BASE_MODEL_FILES, base_model_status, download_base_model
from src.lora.evaluation import evaluator
from src.lora.trainer import LoRATrainer, LoRATrainingUnavailable
from src.lora.versions import list_adapter_versions, rollback_adapter
from src.telemetry.otel_audit import audit_logger
from src.data.crawler import crawler

console = Console()


def search_command(args):
    """Run search query via agent orchestrator."""
    async def _run():
        console.print(f"[bold cyan]🔍 Executing Multi-Agent Search:[/bold cyan] {args.query}")
        query = UserQuery(
            raw_query=args.query,
            max_monthly_budget=args.budget,
            must_have_open_source=args.open_source,
            top_k=args.top_k,
        )
        response = await orchestrator.run_workflow(query)

        table = Table(title=f"Ranked Recommendations for '{args.query}'", show_header=True, header_style="bold magenta")
        table.add_column("Rank", style="dim", width=6)
        table.add_column("Product", style="bold green")
        table.add_column("Category", style="cyan")
        table.add_column("Pricing", style="yellow")
        table.add_column("Score", justify="right", style="bold")
        table.add_column("Source URL", style="blue")

        for item in response.items:
            table.add_row(
                f"#{item.rank}",
                item.product.name,
                item.product.category.value,
                f"{item.product.pricing.model.value} (${item.product.pricing.starting_price_usd_monthly}/mo)",
                f"{item.score}/100",
                item.product.source_url,
            )

        console.print(table)
        console.print(f"\n[bold]⏱ Execution Time:[/bold] {response.execution_time_ms}ms | [bold]Trace ID:[/bold] {response.audit_trace_id}")

        if response.items:
            best = response.items[0]
            console.print(
                Panel(
                    f"[bold green]Top Match Grounded Rationale:[/bold green]\n{best.explanation}\n\n"
                    f"[bold]Pros:[/bold] {', '.join(best.pros)}\n"
                    f"[bold]Cons:[/bold] {', '.join(best.cons)}\n"
                    f"[bold]Evidence:[/bold] {best.evidence_links[0]}",
                    title=f"#1: {best.product.name}",
                )
            )

    asyncio.run(_run())


def evaluate_command(args):
    """Run evaluation benchmark comparing Zero-shot, RAG, and LoRA."""
    async def _run():
        console.print("[bold yellow]⚡ Running Comparative Benchmark Across Model Configurations...[/bold yellow]")
        report = await evaluator.run_comparative_benchmark()

        table = Table(title="Model Comparison Benchmark Results", show_header=True, header_style="bold blue")
        table.add_column("Metric", style="bold")
        table.add_column("Baseline Zero-shot", justify="center")
        table.add_column("Baseline Hybrid RAG", justify="center")
        table.add_column("Fine-Tuned LoRA + RAG Agent", justify="center", style="bold green")

        table.add_row("nDCG@5", str(report.baseline_zeroshot.ndcg_at_5), str(report.baseline_rag.ndcg_at_5), str(report.fine_tuned_lora_rag.ndcg_at_5))
        table.add_row("MRR", str(report.baseline_zeroshot.mrr), str(report.baseline_rag.mrr), str(report.fine_tuned_lora_rag.mrr))
        table.add_row("Precision@1", str(report.baseline_zeroshot.precision_at_1), str(report.baseline_rag.precision_at_1), str(report.fine_tuned_lora_rag.precision_at_1))
        table.add_row("Precision@5", str(report.baseline_zeroshot.precision_at_5), str(report.baseline_rag.precision_at_5), str(report.fine_tuned_lora_rag.precision_at_5))
        table.add_row("Constraint Satisfaction", f"{int(report.baseline_zeroshot.constraint_satisfaction_rate*100)}%", f"{int(report.baseline_rag.constraint_satisfaction_rate*100)}%", f"{int(report.fine_tuned_lora_rag.constraint_satisfaction_rate*100)}%")
        table.add_row("Hallucination Score", f"{int(report.baseline_zeroshot.hallucination_score*100)}%", f"{int(report.baseline_rag.hallucination_score*100)}%", f"{int(report.fine_tuned_lora_rag.hallucination_score*100)}%")

        console.print(table)
        console.print(Panel(f"[bold green]Summary:[/bold green] {report.summary}", title="Benchmark Summary"))
        if getattr(args, "output", None):
            Path(args.output).write_text(report.model_dump_json(indent=2), encoding="utf-8")
            console.print(f"[bold]Wrote evaluation report to {args.output}[/bold]")

    asyncio.run(_run())


def train_lora_command(args):
    """Execute real PEFT/QLoRA adapter training."""
    console.print("[bold cyan]🚀 Initializing LoRA Adapter Fine-Tuning Pipeline...[/bold cyan]")
    try:
        trainer = LoRATrainer()
        result = trainer.train(settings.lora_dataset_file)
    except LoRATrainingUnavailable as exc:
        console.print(f"[bold red]Training unavailable:[/bold red] {exc.reason}")
        console.print(f"[yellow]Remediation:[/yellow] {exc.remediation}")
        raise SystemExit(2) from exc

    console.print(
        f"[bold green]✓ Training complete[/bold green] · adapter={result.get('adapter_type')} "
        f"· train_loss={result.get('train_loss')} · eval_loss={result.get('eval_loss')} "
        f"· files={result.get('adapter_files')}"
    )


def doctor_command(args):
    """Check whether the LoRA training/inference stack is usable."""
    import importlib.util

    from src.lora.trainer import missing_training_dependencies, training_readiness

    console.print("[bold cyan]🩺 LoRA environment doctor[/bold cyan]")
    missing = missing_training_dependencies()
    console.print(f"Optional ML dependencies: {'OK' if not missing else 'MISSING: ' + ', '.join(missing)}")
    readiness = training_readiness()
    console.print(f"Training ready: {readiness['ready']}")
    for blocker in readiness["blockers"]:
        console.print(f"  [red]blocker[/red]: {blocker}")
    for note in readiness["notes"]:
        console.print(f"  [yellow]note[/yellow]: {note}")
    status = base_model_status(readiness["model"])
    console.print(
        f"Base model {status['path']}: "
        f"{'complete' if status['complete'] else 'incomplete'} "
        f"(missing: {', '.join(status['missing_files']) or 'none'})"
    )
    console.print(f"Adapter versions: {len(list_adapter_versions())}")


def download_base_model_command(args):
    """Download the small SmolLM2 base model used for local CPU training."""
    target = args.target or "models/base/SmolLM2-135M-Instruct"
    console.print(f"[bold cyan]Downloading base model to {target}...[/bold cyan]")
    path = download_base_model(target, overwrite=args.force)
    status = base_model_status(str(path))
    console.print(f"Downloaded {len(status['present_files'])}/{len(BASE_MODEL_FILES)} files")
    if status["missing_files"]:
        console.print(f"[red]Still missing: {', '.join(status['missing_files'])}[/red]")
        raise SystemExit(1)


def rollback_adapter_command(args):
    """Restore a previously archived adapter version."""
    path = rollback_adapter(args.version)
    console.print(f"[bold green]Restored adapter version {args.version} to {path}[/bold green]")


def list_versions_command(args):
    """List archived adapter versions."""
    versions = list_adapter_versions()
    if not versions:
        console.print("No archived adapter versions.")
        return
    for version in versions:
        console.print(
            f"{version['name']}  {version['adapter_type'] or '?'}  "
            f"train_loss={version['train_loss']}  complete={version['complete']}"
        )


def audit_command(args):
    """Inspect recent OpenTelemetry audit events."""
    events = audit_logger.get_recent_events(limit=args.limit)
    table = Table(title=f"Recent OpenTelemetry Audit Events (Last {len(events)})", show_header=True)
    table.add_column("Timestamp", style="dim")
    table.add_column("Agent", style="bold cyan")
    table.add_column("Stage / Event", style="yellow")
    table.add_column("Latency (ms)", justify="right")
    table.add_column("Status", style="bold")

    for e in events:
        status_style = "green" if e.status == "SUCCESS" else "red"
        table.add_row(
            e.timestamp.strftime("%H:%M:%S"),
            e.agent_name,
            e.event_type,
            f"{e.latency_ms or 0:.1f}",
            f"[{status_style}]{e.status}[/{status_style}]",
        )

    console.print(table)


def serve_command(args):
    """Start FastAPI ASGI web server."""
    import uvicorn
    display_host = "localhost" if args.host == "0.0.0.0" else args.host
    console.print(f"[bold green]Starting Web Server at http://{display_host}:{args.port}[/bold green]")
    uvicorn.run("src.api.app:app", host=args.host, port=args.port, reload=args.reload)


def main():
    parser = argparse.ArgumentParser(description="Agentic Digital Product Recommender CLI")
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # Search
    search_p = subparsers.add_parser("search", help="Execute agentic recommendation search")
    search_p.add_argument("query", type=str, help="Natural language search prompt")
    search_p.add_argument("--budget", type=float, default=None, help="Max monthly budget ($)")
    search_p.add_argument("--open-source", action="store_true", help="Filter for open source")
    search_p.add_argument("--top-k", type=int, default=5, help="Number of products")

    # Serve
    serve_p = subparsers.add_parser("serve", help="Start FastAPI web server")
    serve_p.add_argument("--host", type=str, default=settings.host)
    serve_p.add_argument("--port", type=int, default=settings.port)
    serve_p.add_argument("--reload", action="store_true")

    # Evaluate
    evaluate_p = subparsers.add_parser("evaluate", help="Run comparative benchmark")
    evaluate_p.add_argument("--output", type=str, default=None, help="Write JSON report to this path")

    # Doctor
    subparsers.add_parser("doctor", help="Check LoRA training/inference readiness")

    # Download base model
    download_p = subparsers.add_parser("download-base-model", help="Download SmolLM2-135M-Instruct")
    download_p.add_argument("--target", type=str, default=None, help="Target directory")
    download_p.add_argument("--force", action="store_true", help="Overwrite existing files")

    # Adapter versions
    subparsers.add_parser("list-adapter-versions", help="List archived adapter versions")
    rollback_p = subparsers.add_parser("rollback-adapter", help="Restore an archived adapter version")
    rollback_p.add_argument("version", type=str, help="Archived version directory name")

    # Train LoRA
    subparsers.add_parser("train-lora", help="Run LoRA fine-tuning")

    # Audit
    audit_p = subparsers.add_parser("audit", help="Inspect audit telemetry")
    audit_p.add_argument("--limit", type=int, default=20)

    args = parser.parse_args()

    if args.command == "search":
        search_command(args)
    elif args.command == "serve":
        serve_command(args)
    elif args.command == "evaluate":
        evaluate_command(args)
    elif args.command == "doctor":
        doctor_command(args)
    elif args.command == "download-base-model":
        download_base_model_command(args)
    elif args.command == "list-adapter-versions":
        list_versions_command(args)
    elif args.command == "rollback-adapter":
        rollback_adapter_command(args)
    elif args.command == "train-lora":
        train_lora_command(args)
    elif args.command == "audit":
        audit_command(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
