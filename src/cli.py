"""Command-Line Interface (CLI) for the Agentic Digital Product Recommender."""
import argparse
import asyncio
import sys
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from src.agents.orchestrator import orchestrator
from src.config import settings
from src.models.query import UserQuery
from src.lora.evaluation import evaluator
from src.lora.trainer import LoRATrainer, LoRATrainingUnavailable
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
    subparsers.add_parser("evaluate", help="Run comparative benchmark")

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
    elif args.command == "train-lora":
        train_lora_command(args)
    elif args.command == "audit":
        audit_command(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
