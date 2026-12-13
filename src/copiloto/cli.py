"""CLI oficial do Copiloto de Objeções com Fonte (P09) — Teste Rápido em <= 5 comandos."""

from __future__ import annotations

import json
from typing import Literal

import typer
import uvicorn
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from copiloto.config import ConfigurationError, Settings
from copiloto.evaluation.chunk_benchmark import run_chunking_benchmark
from copiloto.evaluation.golden_runner import EVAL_SETS, run_golden_evaluation
from copiloto.ingestion.chunker import build_chunks
from copiloto.ingestion.parser import filter_vigente_documents, load_knowledge_base
from copiloto.pipeline.copilot_service import CopilotService
from copiloto.providers.factory import build_providers
from copiloto.retrieval.hybrid_retriever import HybridIndexStore

app = typer.Typer(
    name="copiloto",
    help="P09 · Copiloto de Objeções com Fonte (Green Belt Praxian AI)",
    no_args_is_help=True,
)
console = Console()


def _load_ready_service(settings: Settings) -> CopilotService:
    embedder, llm = build_providers(settings)
    try:
        store = HybridIndexStore.load(settings.index_dir, strategy="section")
        if store.manifest.embedding_model != embedder.embedding_model:
            console.print(
                "[yellow]Índice encontrado usa outro modelo de embedding; reindexando automaticamente...[/yellow]"
            )
            store = _build_index(settings, embedder, "section")
    except FileNotFoundError:
        console.print("[yellow]Índice ainda não existe; gerando índice vigente automaticamente...[/yellow]")
        store = _build_index(settings, embedder, "section")

    return CopilotService(
        settings=settings,
        index_store=store,
        embedding_provider=embedder,
        llm_provider=llm,
    )


def _build_index(settings: Settings, embedder: object, strategy: Literal["section", "fixed"]) -> HybridIndexStore:
    docs = load_knowledge_base(settings.knowledge_base_dir)
    vigentes, descartados = filter_vigente_documents(docs)
    chunks = build_chunks(vigentes, strategy=strategy)
    return HybridIndexStore.build_and_save(
        chunks=chunks,
        discarded=descartados,
        total_files_read=len(docs),
        embedding_provider=embedder,  # type: ignore[arg-type]
        index_dir=settings.index_dir,
        strategy=strategy,
    )


@app.command()
def index(
    strategy: Literal["section", "fixed", "both"] = typer.Option(
        "section",
        "--strategy",
        "-s",
        help="Estratégia de chunking: 'section' (padrão por ##), 'fixed' ou 'both'.",
    ),
) -> None:
    """Ingere a base de conhecimento, filtra `status == vigente` via YAML e cria o índice híbrido."""
    try:
        settings = Settings()
        embedder, _ = build_providers(settings)
    except ConfigurationError as exc:
        console.print(f"[bold red]Erro de configuração:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    strategies: list[Literal["section", "fixed"]] = (
        ["section", "fixed"] if strategy == "both" else [strategy]
    )

    for strat in strategies:
        store = _build_index(settings, embedder, strat)
        m = store.manifest
        console.print(
            Panel.fit(
                f"[bold green]Índice '{strat}' criado com sucesso![/bold green]\n"
                f"Provedor: [cyan]{m.provider}[/cyan] · Embeddings: [cyan]{m.embedding_model}[/cyan]\n"
                f"Arquivos lidos: [bold]{m.total_arquivos_lidos}[/bold] | "
                f"Vigentes: [bold green]{m.total_documentos_vigentes}[/bold green] | "
                f"Descartados: [bold yellow]{len(m.documentos_descartados)}[/bold yellow] | "
                f"Chunks: [bold]{m.total_chunks}[/bold]\n"
                + (
                    "\n".join(
                        f"  [yellow]✗ Descartado por YAML:[/yellow] {d.id} (status='{d.status}', substituido_por={d.substituido_por})"
                        for d in m.documentos_descartados
                    )
                ),
                title="Ingestão Auditável P09",
            )
        )


@app.command()
def ask(
    objecao: str = typer.Argument(..., help="Objeção do candidato digitada pelo consultor."),
    as_json: bool = typer.Option(False, "--json", help="Exibe a saída estrita em JSON."),
) -> None:
    """Consulta o Copiloto ao vivo para uma objeção e exibe argumentos auditados com fonte."""
    try:
        settings = Settings()
        service = _load_ready_service(settings)
    except ConfigurationError as exc:
        console.print(f"[bold red]Erro de configuração:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    response = service.answer_objection(objecao)
    if as_json:
        print(json.dumps(response.model_dump(), ensure_ascii=False, indent=2))
        return

    status_color = "green" if response.encontrou_na_base else "yellow"
    header = (
        f"[bold]Objeção:[/bold] {response.objecao}\n"
        f"[bold]Encontrou na base:[/bold] [{status_color}]{response.encontrou_na_base}[/{status_color}]\n"
        f"[bold]Orientação:[/bold] {response.mensagem_atendente}\n"
        f"[dim]Provedor: {response.auditoria.provider}/{response.auditoria.chat_model} · "
        f"Tentativas: {response.auditoria.tentativas_llm} · "
        f"Citações verificadas: {response.auditoria.citacoes_verificadas} · "
        f"Latência: {response.auditoria.latencia_ms.total_ms:.0f} ms[/dim]"
    )
    console.print(Panel(header, title="Copiloto de Objeções · New Tech Intercâmbio"))

    for idx, arg in enumerate(response.argumentos, start=1):
        console.print(
            Panel(
                f"{arg.texto}\n\n"
                f"[bold cyan]Fonte:[/bold cyan] {arg.fonte.id}, {arg.fonte.secao}\n"
                f"[dim]Trecho literal verificado: \"{arg.trecho}\"[/dim]",
                title=f"Argumento {idx} ✓ Verificado em código",
                border_style="green",
            )
        )

    if response.trechos_recuperados:
        table = Table(title="Trechos Recuperados (Busca Híbrida — somente vigentes)")
        table.add_column("Doc", style="cyan")
        table.add_column("Seção")
        table.add_column("Score", justify="right")
        table.add_column("Semântico", justify="right")
        table.add_column("BM25", justify="right")
        for t in response.trechos_recuperados:
            table.add_row(
                t.id,
                t.secao,
                f"{t.score:.3f}",
                f"{t.semantic_score:.3f}",
                f"{t.bm25_score:.2f}",
            )
        console.print(table)


@app.command(name="eval")
def eval_golden(
    limit: int | None = typer.Option(None, "--limit", help="Limita o número de casos (debug)."),
    dataset: Literal["golden", "inedito"] = typer.Option(
        "golden",
        "--set",
        help="'golden' (20 casos do plano) ou 'inedito' (12 casos nunca usados para ajustar o prompt).",
    ),
) -> None:
    """Executa um conjunto de avaliação e gera relatórios JSON + Markdown em reports/."""
    try:
        settings = Settings()
        service = _load_ready_service(settings)
    except ConfigurationError as exc:
        console.print(f"[bold red]Erro de configuração:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    eval_set = EVAL_SETS[dataset]
    report_title = eval_set.report_title
    report = run_golden_evaluation(
        service=service,
        golden_path=getattr(settings, eval_set.settings_path_attr),
        reports_dir=settings.reports_dir,
        limit=limit,
        report_name=eval_set.report_name,
        report_title=report_title,
    )
    s = report["summary"]
    ab = s["abstention_metrics"]

    table = Table(title=f"Resultado Consolidado — {report_title}")
    table.add_column("Métrica", style="bold")
    table.add_column("Valor", justify="right")
    table.add_row("Aprovação geral", f"{s['passed_cases']}/{s['total_cases']} ({s['overall_pass_rate']*100:.1f}%)")
    table.add_row("Acerto de fonte (respondíveis)", f"{s['source_hit_count']}/{s['answerable_cases']} ({s['source_hit_rate']*100:.1f}%)")
    table.add_row("Acerto de fonte com seção", f"{s['section_hit_count']}/{s['answerable_cases']} ({s['section_hit_rate']*100:.1f}%)")
    table.add_row("Respostas com 2 ou 3 argumentos", f"{s['argument_range_ok_count']}/{s['answered_cases']} ({s['argument_range_ok_rate']*100:.1f}%)")
    table.add_row("Acurácia de abstenção", f"{ab['abstention_accuracy']*100:.1f}%")
    table.add_row("Trechos reverificados no arquivo", f"{s['citation_verification_rate']*100:.1f}%")
    table.add_row("Vazamentos do ARG-2024", str(s["arg_2024_leakage_count"]))
    table.add_row("Adversariais aprovados", f"{s['adversarial_passed']}/{s['adversarial_total']}")
    table.add_row("Latência p50 / p95", f"{s['latency_p50_ms']:.0f} ms / {s['latency_p95_ms']:.0f} ms")
    console.print(table)
    console.print(f"[green]Relatórios salvos em reports/{eval_set.report_name}.json e reports/{eval_set.report_name}.md[/green]")


@app.command()
def benchmark() -> None:
    """Compara quantitativamente Chunking por Seção `##` vs. Tamanho Fixo."""
    try:
        settings = Settings()
        embedder, _ = build_providers(settings)
    except ConfigurationError as exc:
        console.print(f"[bold red]Erro de configuração:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    data = run_chunking_benchmark(settings=settings, embedding_provider=embedder)
    sec, fix = data["section"], data["fixed"]

    table = Table(title="Benchmark de Chunking: Seção ## vs. Tamanho Fixo")
    table.add_column("Métrica", style="bold")
    table.add_column("Seção ##", justify="right", style="cyan")
    table.add_column("Tamanho Fixo", justify="right")
    table.add_row("Total de chunks", str(sec["total_chunks"]), str(fix["total_chunks"]))
    table.add_row("Hit@1", f"{sec['hit_at_1']*100:.1f}%", f"{fix['hit_at_1']*100:.1f}%")
    table.add_row("Hit@3", f"{sec['hit_at_3']*100:.1f}%", f"{fix['hit_at_3']*100:.1f}%")
    table.add_row("Hit@5", f"{sec['hit_at_5']*100:.1f}%", f"{fix['hit_at_5']*100:.1f}%")
    table.add_row("MRR", f"{sec['mrr']:.4f}", f"{fix['mrr']:.4f}")
    console.print(table)
    console.print(f"[bold green]Vencedor:[/bold green] {data['winner']} · Salvo em docs/BENCHMARK_CHUNKING.md")


@app.command()
def serve(
    host: str | None = typer.Option(None, "--host", help="Host de bind."),
    port: int | None = typer.Option(None, "--port", help="Porta HTTP."),
) -> None:
    """Inicia a API FastAPI e a Interface Web do Copiloto Ao Vivo."""
    settings = Settings()
    bind_host = host or settings.api_host
    bind_port = port or settings.api_port
    console.print(
        f"[bold green]Copiloto Ao Vivo rodando em http://{bind_host}:{bind_port}[/bold green]"
    )
    uvicorn.run("copiloto.api.app:app", host=bind_host, port=bind_port, reload=False)
