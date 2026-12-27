"""Cross-notebook CLI commands — query across multiple notebooks."""

import typer
from rich.panel import Panel
from rich.text import Text

from notebooklm_tools.cli.utils import make_console
from notebooklm_tools.services.errors import ServiceError

console = make_console()
app = typer.Typer(
    help="Cross-notebook operations",
    rich_markup_mode="rich",
    no_args_is_help=True,
)


@app.command("query")
def cross_query(
    query: str = typer.Argument(..., help="Question to ask across notebooks"),
    notebooks: str | None = typer.Option(
        None,
        "--notebooks",
        "-n",
        help="Comma-separated notebook names or IDs",
    ),
    tags: str | None = typer.Option(
        None,
        "--tags",
        "-t",
        help="Comma-separated tags to select notebooks",
    ),
    all_notebooks: bool = typer.Option(
        False,
        "--all",
        "-a",
        help="Query ALL notebooks (rate limits apply)",
    ),
) -> None:
    """Query multiple notebooks and get aggregated answers."""
    from notebooklm_tools.cli.utils import get_client
    from notebooklm_tools.services import cross_notebook as cross_notebook_service

    try:
        client = get_client()

        names_list = None
        if notebooks:
            names_list = [n.strip() for n in notebooks.split(",") if n.strip()]

        tags_list = None
        if tags:
            tags_list = [t.strip() for t in tags.split(",") if t.strip()]

        with console.status("[dim]Querying notebooks...[/dim]"):
            result = cross_notebook_service.cross_notebook_query(
                client=client,
                query_text=query,
                notebook_names=names_list,
                tags=tags_list,
                all_notebooks=all_notebooks,
            )

        console.print("\n[bold]Cross-notebook query:[/bold]", Text(query))
        console.print(
            f"[dim]{result['notebooks_succeeded']}/{result['notebooks_queried']} "
            f"notebooks responded[/dim]\n"
        )

        for r in result["results"]:
            title = r.get("notebook_title") or r["notebook_id"][:12]
            if r["error"]:
                color = "red"
                body = Text.assemble(("Error: ", "red"), str(r["error"]))
            else:
                color = "cyan"
                body = Text(r["answer"] or "")
                if r["sources_used"]:
                    source_names = []
                    for s in r["sources_used"]:
                        if isinstance(s, dict):
                            source_names.append(s.get("title") or s.get("id") or "?")
                        else:
                            source_names.append(str(s))
                    body.append(f"\n\nSources: {', '.join(source_names)}", style="dim")
            console.print(Panel(body, title=Text(title, style=color), border_style=color))

    except ServiceError as e:
        console.print("[red]Error:[/red]", Text(e.user_message))
        raise typer.Exit(1) from e
    except Exception as e:
        console.print("[red]Error:[/red]", Text(str(e)))
        raise typer.Exit(1) from e
