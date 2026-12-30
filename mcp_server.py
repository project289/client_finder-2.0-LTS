from typing import Any
from fastmcp import FastMCP
import ai_providers, client_finder, scraper

mcp = FastMCP("client-finder-lts")


@mcp.tool()
def list_providers() -> dict[str, Any]:
    """Show configured AI providers without leaking API keys."""
    return {"providers": ai_providers.list_configured_providers()}


@mcp.tool()
def list_search_engines() -> dict[str, Any]:
    """List the 10 free search engines."""
    return {"total_engines": len(scraper.ALL_ENGINES), "engines": scraper.ALL_ENGINES}


@mcp.tool()
def plan_lead_search(topic: str, countries: list[str] | None = None, budget: str = "", payment_method: str = "", provider: str = "auto") -> dict[str, Any]:
    """Plan buyer-intent queries for ANY topic using AI (rule-based fallback if no key)."""
    tc = countries or ["USA", "UK", "Canada", "Pakistan"]
    try:
        return client_finder.think_and_route(f"Find clients for {topic} in {', '.join(tc)} budget {budget} payment {payment_method}", [], provider)
    except Exception as e:
        fb = scraper.fallback_build_queries(topic, tc, budget, payment_method)
        fb["fallback_reason"] = str(e)[:200]
        return fb


@mcp.tool()
def search_10_engines(query: str, countries: list[str] | None = None, max_results_per_engine: int = 8, timelimit: str | None = "y", engines: list[str] | None = None) -> dict[str, Any]:
    """Search across 10 free engines in parallel and deduplicate URLs."""
    return scraper.search_10_engines(query, countries, max_results_per_engine, timelimit, engines)


@mcp.tool()
def scrape_leads(items: list[dict[str, str]], topic_keywords: list[str] | None = None, target_countries: list[str] | None = None, payment_method: str = "", min_budget_usd: float = 0, require_email: bool = False, min_score: int = 0) -> dict[str, Any]:
    """Scrape URLs (+ contact pages) for emails, phones, socials, budget, and payment signals."""
    leads = scraper.scrape_batch(items[:25], topic_keywords, target_countries, payment_method, min_budget_usd, require_email, min_score)
    return {"scraped_count": len(items[:25]), "returned_count": len(leads), "with_emails_count": sum(1 for x in leads if x["emails"]), "leads": leads}


@mcp.tool()
def qualify_leads_with_ai(leads: list[dict[str, Any]], topic: str, countries: list[str] | None = None, budget: str = "", payment_method: str = "", provider: str = "auto") -> dict[str, Any]:
    """Qualify scraped leads and draft cold outreach emails via configured AI."""
    enriched, used_model = client_finder.ai_qualify_leads(leads, topic, countries or ["USA", "UK", "Canada", "Pakistan"], budget, payment_method, provider)
    return {"ai_used": used_model, "buyers_found": sum(1 for x in enriched if x.get("is_buyer")), "leads": enriched}


@mcp.tool()
def save_leads(leads: list[dict[str, Any]], csv_path: str = "", json_path: str = "") -> dict[str, Any]:
    """Save deduplicated leads to CSV (default ~/Desktop/client_leads.csv) and optional JSON."""
    return scraper.save_leads(leads, csv_path, json_path)


if __name__ == "__main__":
    mcp.run(transport="stdio", show_banner=False)
