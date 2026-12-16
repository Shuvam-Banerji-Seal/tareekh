"""CLI for the Indian News Database."""

import logging
import click

from src.db import Database
from src.config import DB_PATH, LOG_FORMAT, LOG_DATE_FORMAT

# Setup logging
logging.basicConfig(level=logging.INFO, format=LOG_FORMAT, datefmt=LOG_DATE_FORMAT)
logger = logging.getLogger(__name__)


@click.group()
def cli():
    """Indian News Database - collect and analyze news articles."""
    pass


@cli.command()
def init():
    """Initialize database with schema and seed data."""
    db = Database()
    db.init_schema()
    db.seed_data()
    click.echo(f"Database initialized at {DB_PATH}")
    stats = db.get_stats()
    click.echo(f"Outlets: {len(stats.get('by_outlet', {}))}")
    db.close()


@cli.command()
@click.option("--outlet", default="the_wire", help="Outlet slug to scrape")
@click.option("--start", default="2015-01-01", help="Start date (YYYY-MM-DD)")
@click.option("--end", default="2026-05-17", help="End date (YYYY-MM-DD)")
def scrape(outlet, start, end):
    """Scrape articles from an outlet."""
    from src.pipeline.orchestrator import Orchestrator
    orch = Orchestrator()
    stats = orch.run_outlet_scrape(outlet, start, end)
    click.echo(f"Scrape complete: {stats}")


@cli.command()
@click.option("--outlet", default="the_wire", help="Outlet slug")
def rss(outlet):
    """Scrape latest articles from RSS feed."""
    from src.pipeline.orchestrator import Orchestrator
    orch = Orchestrator()
    stats = orch.run_rss_scrape(outlet)
    click.echo(f"RSS scrape: {stats}")


@cli.command()
def rss_all():
    """Scrape RSS feeds for all outlets."""
    from src.pipeline.orchestrator import Orchestrator
    orch = Orchestrator()
    results = orch.run_all_rss()
    for outlet, stats in results.items():
        click.echo(f"{outlet}: {stats}")


@cli.command()
@click.option("--outlet", required=True, help="Outlet slug")
@click.option("--domain", required=True, help="Domain to scrape")
@click.option("--start-year", default=1999, type=int)
@click.option("--end-year", default=2010, type=int)
@click.option("--samples", default=1, type=int, help="Samples per month")
def wayback(outlet, domain, start_year, end_year, samples):
    """Scrape articles from Wayback Machine."""
    from src.pipeline.orchestrator import Orchestrator
    orch = Orchestrator()
    stats = orch.run_wayback_scrape(outlet, domain, start_year, end_year, samples)
    click.echo(f"Wayback complete: {stats}")


@cli.command()
@click.option("--scope", default="all", type=click.Choice(["all", "lok_sabha", "rajya_sabha", "states"]))
def politicians(scope):
    """Scrape politician data from MyNeta."""
    from src.pipeline.orchestrator import Orchestrator
    orch = Orchestrator()
    stats = orch.run_myneta_scrape(scope)
    click.echo(f"MyNeta complete: {stats}")


@cli.command()
def stats():
    """Show database statistics."""
    db = Database()
    stats = db.get_stats()

    click.echo("=" * 60)
    click.echo("INDIAN NEWS DATABASE - STATISTICS")
    click.echo("=" * 60)

    click.echo(f"\nTotal Articles: {stats['total_articles']:,}")
    click.echo(f"Total Politicians: {stats['total_politicians']:,}")
    click.echo(f"Total Cases: {stats['total_cases']:,}")
    click.echo(f"Total Properties: {stats['total_properties']:,}")

    click.echo("\n--- Articles by Outlet ---")
    for name, count in stats.get("by_outlet", {}).items():
        click.echo(f"  {name}: {count:,}")

    click.echo("\n--- Articles by Year ---")
    for year, count in stats.get("by_year", {}).items():
        click.echo(f"  {year}: {count:,}")

    click.echo("\n--- Politicians by Party ---")
    for party, count in stats.get("politicians_by_party", {}).items():
        click.echo(f"  {party}: {count:,}")

    click.echo("\n--- Cases by Status ---")
    for status, count in stats.get("cases_by_status", {}).items():
        click.echo(f"  {status}: {count:,}")

    db.close()


@cli.command()
@click.argument("query")
@click.option("--limit", default=20, type=int)
def search(query, limit):
    """Search articles by keyword."""
    db = Database()
    rows = db.conn.execute(
        """SELECT a.title, o.name as outlet, a.published_date, a.canonical_url
           FROM articles_fts fts
           JOIN articles a ON fts.rowid = a.article_id
           JOIN outlets o ON a.outlet_id = o.outlet_id
           WHERE articles_fts MATCH ?
           ORDER BY a.published_date DESC
           LIMIT ?""",
        (query, limit)
    ).fetchall()

    click.echo(f"\nResults for '{query}':")
    for row in rows:
        click.echo(f"  [{row['outlet']}] {row['published_date']} - {row['title']}")
        click.echo(f"    {row['canonical_url']}")
    db.close()


if __name__ == "__main__":
    cli()
