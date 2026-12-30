#!/usr/bin/env python3
import argparse
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any

try:
    import readline
except ImportError:
    pass

import ai_providers
import scraper

USE_COLOR = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def _s(code: str, text: str) -> str:
    return f"\033[{code}m{text}\033[0m" if USE_COLOR else text


def bold(text: str) -> str: return _s("1", text)
def dim(text: str) -> str: return _s("2", text)
def cyan(text: str) -> str: return _s("1;36", text)
def green(text: str) -> str: return _s("1;32", text)
def yellow(text: str) -> str: return _s("1;33", text)
def red(text: str) -> str: return _s("1;31", text)
def magenta(text: str) -> str: return _s("1;35", text)


def term_width() -> int:
    return max(50, min(120, shutil.get_terminal_size((80, 24)).columns))


def center_plain(text: str, width: int) -> str:
    pad = max(0, (width - len(text)) // 2)
    return (" " * pad) + text


def clear_screen() -> None:
    if sys.stdout.isatty():
        os.system("clear" if os.name != "nt" else "cls")


def print_banner(provider_label: str, rounds: int) -> None:
    w = term_width()
    line = "═" * min(w, 72)
    line_pad = " " * max(0, (w - len(line)) // 2)
    print()
    print(cyan(line_pad + line))
    print()
    print(bold(center_plain("Client finder 2.0 LTS", w)))
    print(dim(center_plain("made by project 289", w)))
    print()
    print(cyan(line_pad + line))
    print(dim(center_plain(f"AI: {provider_label}  |  Engines: {len(scraper.ALL_ENGINES)}  |  Max Rounds: {rounds}", w)))
    print(dim(center_plain("Type anything to chat or find clients  •  /help for commands", w)))
    print()


def parse_min_budget_usd(budget_text: str) -> float:
    nums = re.findall(r"\d[\d,]*", budget_text or "")
    try:
        return float(nums[0].replace(",", "")) if nums else 0.0
    except ValueError:
        return 0.0


def active_ai_names() -> list[str]:
    return [p["provider"] for p in ai_providers.list_configured_providers() if p["configured"]]


def looks_like_search_request(text: str) -> bool:
    low = text.lower()
    return any(t in low for t in ("find", "search", "scrape", "client", "clients", "lead", "leads", "email", "hire", "buyer"))


def think_and_route(user_msg: str, history: list[dict[str, str]], provider: str = "auto") -> dict[str, Any]:
    system_prompt = """You are the thinking router for "Client finder 2.0 LTS" (made by project 289).
Analyze the user's message and choose:
- "multi_search": when they want to find clients, leads, buyers, contacts, or emails for ANY service/niche.
- "chat": when they are greeting you, asking general questions, editing emails, or asking about previous leads.

If "multi_search", create 4-6 diverse buyer-intent web search queries (NOT docs, tutorials, or competing sellers).
Return STRICT JSON ONLY:
{
  "thought": "1-2 concise sentences showing your reasoning",
  "action": "chat" or "multi_search",
  "reply": "Full reply if action is chat, else empty string",
  "topic": "short service/niche",
  "topic_keywords": ["kw1", "kw2", "kw3"],
  "countries": ["USA", "UK", "Canada", "Pakistan"],
  "budget": "e.g. $100-$300+ or empty string",
  "payment_method": "e.g. Payoneer or empty string",
  "queries": ["query 1", "query 2", "query 3", "query 4"]
}"""
    msgs = [{"role": "system", "content": system_prompt}] + history[-8:] + [{"role": "user", "content": user_msg}]
    res = ai_providers.chat_completion(msgs, provider=provider, temperature=0.25, max_tokens=900, timeout=45.0)
    data = ai_providers.extract_json(res["content"])
    if not isinstance(data, dict):
        raise ValueError("Router did not return a JSON object.")
    data["_provider"] = f"{res['provider']} ({res['model']})"
    return data


def think_followup_queries(
    topic: str, countries: list[str], budget: str, payment_method: str,
    used_queries: list[str], found_summary: str, provider: str = "auto",
) -> dict[str, Any]:
    prompt = f"""We ran Round 1 of multi-search for:
- Topic: {topic}
- Countries: {', '.join(countries) if countries else 'Worldwide'}
- Budget: {budget or 'Any'}
- Payment: {payment_method or 'Any'}
Already used queries: {used_queries}
Found so far: {found_summary}

Think briefly about why results were limited and create 3-4 NEW, DIFFERENT search queries.
Return STRICT JSON ONLY:
{{"thought": "brief reasoning", "queries": ["new query 1", "new query 2", "new query 3"]}}"""
    res = ai_providers.chat_completion([{"role": "user", "content": prompt}], provider=provider, temperature=0.4, max_tokens=500, timeout=40.0)
    data = ai_providers.extract_json(res["content"])
    return {
        "thought": str(data.get("thought", "")),
        "queries": [str(q) for q in data.get("queries", []) if q][:4],
    }


def ai_qualify_leads(
    leads: list[dict[str, Any]], topic: str, countries: list[str],
    budget: str, payment_method: str, provider: str = "auto", max_leads: int = 18,
) -> tuple[list[dict[str, Any]], str]:
    compact = [
        {
            "id": i, "title": lead.get("title", "")[:120], "url": lead.get("url", ""),
            "emails": lead.get("emails", []), "countries": lead.get("countries", []),
            "budget_mentions": lead.get("budget_mentions", []),
            "payment_status": lead.get("payment_status", ""),
            "excerpt": (lead.get("page_excerpt") or lead.get("snippet", ""))[:650],
        }
        for i, lead in enumerate(leads[:max_leads])
    ]
    prompt = f"""Qualify these scraped leads for:
- Service: {topic}
- Countries: {', '.join(countries) if countries else 'Worldwide'}
- Budget: {budget or 'Any paid'}
- Payment preference: {payment_method or 'Any'}

Set is_buyer=false for tutorials, docs, Wikipedia, news, job aggregators, or competing sellers.
For promising buyers, write a short natural cold email (<85 words) mentioning their page and politely confirming {payment_method or 'remote invoicing'}.

Leads: {compact}

Return STRICT JSON array ONLY:
[{{"id": 0, "is_buyer": true, "ai_score": 82, "why_fit": "One sentence", "outreach_email": "Short email or empty string"}}]"""
    res = ai_providers.chat_completion([{"role": "user", "content": prompt}], provider=provider, temperature=0.2, max_tokens=2200, timeout=75.0)
    judgments = ai_providers.extract_json(res["content"])
    if isinstance(judgments, dict):
        judgments = judgments.get("leads", judgments.get("results", []))
    by_id = {int(item["id"]): item for item in judgments if isinstance(item, dict) and "id" in item}
    enriched = []
    for i, lead in enumerate(leads):
        copy = dict(lead)
        if (j := by_id.get(i)):
            copy["is_buyer"] = bool(j.get("is_buyer", False))
            try:
                copy["ai_score"] = int(max(0, min(100, int(j.get("ai_score", 0)))))
            except (ValueError, TypeError):
                copy["ai_score"] = int(copy.get("rule_score", 0))
            copy["why_fit"] = str(j.get("why_fit", ""))[:300]
            copy["outreach_email"] = str(j.get("outreach_email", ""))[:1000]
        enriched.append(copy)
    enriched.sort(key=lambda x: (1 if x.get("is_buyer") else 0, x.get("ai_score", x.get("rule_score", 0)), len(x.get("emails", []))), reverse=True)
    return enriched, f"{res['provider']} ({res['model']})"


def display_leads(leads: list[dict[str, Any]], limit: int = 10) -> None:
    print(bold("\n─── TOP LEADS ───"))
    if not leads:
        print(yellow("  No leads matched. Try broader wording or a different region."))
        return
    for i, lead in enumerate(leads[:limit], 1):
        sc = lead.get("ai_score", lead.get("rule_score", 0))
        badge = green(" [BUYER]") if lead.get("is_buyer") else dim(" [REVIEW]")
        print(f"\n{bold(f'{i}.')} {cyan(f'({sc}/100)')}{badge} {bold(lead.get('title', '(untitled)')[:80])}")
        print(f"   {dim('URL:')}     {lead.get('url', '')}")
        emails_str = ", ".join(lead.get("emails") or [])
        print(f"   {dim('Emails:')}  {green(emails_str) if emails_str else dim('(none found)')}")
        countries_str = ", ".join(lead.get("countries") or []) or "unknown"
        budget_str = ", ".join((lead.get("budget_mentions") or [])[:3]) or "not stated"
        print(f"   {dim('Meta:')}    {countries_str}  |  Budget: {budget_str}  |  Payment: {lead.get('payment_status', '')}")
        if lead.get("why_fit"):
            print(f"   {dim('Fit:')}     {lead['why_fit']}")
        if lead.get("outreach_email"):
            preview = lead["outreach_email"].strip().replace("\n", "\n            ")
            print(f"   {dim('Draft:')}   {preview}")
    print()


def run_multi_search(
    topic: str, countries: list[str], budget: str, payment_method: str,
    initial_queries: list[str], topic_keywords: list[str] | None = None,
    provider: str = "auto", max_rounds: int = 2, max_scrape: int = 20,
    require_email: bool = False,
) -> list[dict[str, Any]]:
    has_ai = bool(active_ai_names())
    used_queries: list[str] = []
    seen_urls: set[str] = set()
    all_scraped: list[dict[str, Any]] = []
    current_queries = list(dict.fromkeys([q.strip() for q in initial_queries if q.strip()]))[:6]
    min_budget = parse_min_budget_usd(budget)

    for rnd in range(1, max(1, max_rounds) + 1):
        if not current_queries:
            break
        print(bold(f"\n◆ Multi-Search Round {rnd}/{max_rounds} ({len(current_queries)} queries × {len(scraper.ALL_ENGINES)} engines)"))
        round_candidates: dict[str, dict[str, Any]] = {}
        for qi, q in enumerate(current_queries, 1):
            used_queries.append(q)
            print(f"  {cyan(f'[{qi}/{len(current_queries)}]')} {q}")
            sr = scraper.search_10_engines(q, countries=countries, max_results_per_engine=6)
            ok = [k for k, v in sr["engine_status"].items() if v["ok"]]
            print(dim(f"        → {sr['total_unique_results']} unique URLs ({len(ok)}/10 engines: {', '.join(ok) or 'none'})"))
            for item in sr["results"]:
                u = item["url"]
                if u not in seen_urls and u not in round_candidates:
                    round_candidates[u] = item

        ordered = sorted(round_candidates.values(), key=lambda x: len(x.get("engines", [])), reverse=True)
        batch = ordered[: max(6, max_scrape // max(1, max_rounds))]
        for b in batch:
            seen_urls.add(b["url"])
        if not batch:
            print(yellow("  No new unseen URLs in this round."))
            break

        print(f"  {magenta('Scraping')} {len(batch)} pages (+ contact pages)...")
        scraped = scraper.scrape_batch(batch, topic_keywords=topic_keywords, target_countries=countries, payment_method=payment_method, min_budget_usd=min_budget, require_email=require_email)
        all_scraped.extend(scraped)
        with_emails = sum(1 for x in all_scraped if x.get("emails"))
        print(green(f"  ✓ Scraped {len(scraped)} pages  |  Total with emails so far: {with_emails}"))

        if rnd < max_rounds and with_emails < 4 and has_ai:
            print(magenta("\n[Thinking...] Evaluating Round 1 results & planning refined Round 2..."))
            sample_titles = "; ".join(l.get("title", "")[:50] for l in all_scraped[:6])
            summary = f"{len(all_scraped)} pages scraped, {with_emails} with emails. Sample titles: {sample_titles}"
            try:
                nxt = think_followup_queries(topic, countries, budget, payment_method, used_queries, summary, provider)
                if nxt.get("thought"):
                    print(dim(f"  Thought: {nxt['thought']}"))
                current_queries = [q for q in nxt.get("queries", []) if q not in used_queries]
            except Exception as e:
                print(dim(f"  (Skipping Round 2 think: {e})"))
                break
        elif rnd < max_rounds and with_emails >= 4:
            print(dim("  Enough strong email candidates collected — moving straight to qualification."))
            break
        else:
            break

    dedup_map = {}
    for lead in all_scraped:
        u = lead.get("url", "")
        if u and u not in dedup_map:
            dedup_map[u] = lead
    leads = sorted(dedup_map.values(), key=lambda x: (x.get("rule_score", 0), len(x.get("emails", []))), reverse=True)

    if leads and has_ai:
        print(magenta("\n[Thinking...] Qualifying leads & drafting personalized outreach emails..."))
        try:
            leads, used_model = ai_qualify_leads(leads, topic, countries, budget, payment_method, provider)
            print(green(f"  ✓ Qualified via {used_model}: {sum(1 for l in leads if l.get('is_buyer'))} likely buyer(s)"))
        except Exception as e:
            print(yellow(f"  ! AI qualification skipped ({e}); keeping rule-based ranking."))

    desktop = Path.home() / "Desktop"
    base_dir = desktop if desktop.exists() else Path.home()
    saved = scraper.save_leads(leads, json_path=str(base_dir / "client_leads.json"))
    print(green(f"\n✓ Saved to {saved['csv_path']} (+{saved['added_rows']} new, {saved['skipped_duplicates']} duplicates skipped)"))
    if saved["json_path"]:
        print(dim(f"  JSON backup: {saved['json_path']}"))

    display_leads(leads)
    return leads


def print_help() -> None:
    print(bold("\nCommands:"))
    print(f"  {cyan('<anything>')}      Natural chat — AI thinks & auto-runs multi-search when you ask for leads")
    print(f"  {cyan('/find <topic>')}   Force a multi-search directly (works even without an AI key)")
    print(f"  {cyan('/providers')}      Show configured AI endpoints")
    print(f"  {cyan('/engines')}        List the 10 free search engines")
    print(f"  {cyan('/rounds <1-3>')}   Set max Think + Multi-Search rounds (default: 2)")
    print(f"  {cyan('/leads')}          Re-display top leads from your last search")
    print(f"  {cyan('/clear')}          Clear screen and chat memory")
    print(f"  {cyan('/quit')}           Exit\n")


def chat_loop(provider: str = "auto", max_rounds: int = 2, max_scrape: int = 20) -> None:
    clear_screen()
    ai_list = active_ai_names()
    print_banner(", ".join(ai_list) if ai_list else "offline (rule-based)", max_rounds)

    history: list[dict[str, str]] = []
    last_leads: list[dict[str, Any]] = []

    while True:
        try:
            user_msg = input(cyan("you > ")).strip()
        except (EOFError, KeyboardInterrupt):
            print("\n" + dim("Bye from project 289!"))
            break
        if not user_msg:
            continue
        low = user_msg.lower()
        if low in ("/quit", "/exit", "exit", "quit"):
            print(dim("Bye from project 289!"))
            break
        if low == "/help":
            print_help()
            continue
        if low == "/providers":
            print(bold("\nAI Providers:"))
            for p in ai_providers.list_configured_providers():
                st = green("ON ") if p["configured"] else dim("off")
                print(f"  [{st}] {bold(p['provider']):<12} model={p['model']}  url={p['base_url']}")
            print()
            continue
        if low == "/engines":
            print(bold(f"\nSearch Engines ({len(scraper.ALL_ENGINES)}):"))
            print("  " + ", ".join(scraper.ALL_ENGINES) + "\n")
            continue
        if low.startswith("/rounds"):
            parts = low.split()
            if len(parts) == 2 and parts[1].isdigit():
                max_rounds = max(1, min(3, int(parts[1])))
                print(green(f"Max rounds set to {max_rounds}.\n"))
            else:
                print(dim(f"Current max rounds: {max_rounds}. Usage: /rounds 2\n"))
            continue
        if low == "/leads":
            display_leads(last_leads)
            continue
        if low == "/clear":
            history.clear()
            clear_screen()
            ai_list = active_ai_names()
            print_banner(", ".join(ai_list) if ai_list else "offline (rule-based)", max_rounds)
            continue

        try:
            if low.startswith("/find "):
                topic = user_msg[6:].strip()
                c_raw = input(dim("  Countries [USA,UK,Canada,Pakistan]: ")).strip()
                countries = [c.strip() for c in c_raw.split(",") if c.strip()] or ["USA", "UK", "Canada", "Pakistan"]
                budget = input(dim("  Budget (e.g. $100-$300+, Enter for any): ")).strip()
                payment = input(dim("  Payment method (e.g. Payoneer, Enter for any): ")).strip()
                fb = scraper.fallback_build_queries(topic, countries, budget, payment)
                last_leads = run_multi_search(topic, countries, budget, payment, fb["queries"], fb["topic_keywords"], provider, max_rounds, max_scrape)
                history.extend([{"role": "user", "content": user_msg}, {"role": "assistant", "content": f"Ran multi-search for {topic}: {len(last_leads)} leads."}])
                continue

            if not active_ai_names():
                if looks_like_search_request(user_msg):
                    print(yellow("\n[Offline mode] No AI key found in .env — running rule-based Multi-Search..."))
                    fb = scraper.fallback_build_queries(user_msg, ["USA", "UK", "Canada", "Pakistan"], "", "")
                    last_leads = run_multi_search(user_msg, fb["target_countries"], "", "", fb["queries"], fb["topic_keywords"], provider, 1, max_scrape)
                else:
                    print(yellow("\nAdd an API key to .env (OpenRouter / Gemini / Bytez / Grok) or enable Ollama for AI chat & thinking. Or type /find <topic> right now!\n"))
                continue

            print(magenta("\n[Thinking...]"))
            plan = think_and_route(user_msg, history, provider=provider)
            if plan.get("thought"):
                print(dim(f"  Thought: {plan['thought']}"))

            if (plan.get("action") or "chat").lower() == "multi_search":
                topic = (plan.get("topic") or user_msg).strip()
                countries = [str(c) for c in (plan.get("countries") or []) if str(c).strip()] or ["USA", "UK", "Canada", "Pakistan"]
                budget = str(plan.get("budget") or "").strip()
                payment = str(plan.get("payment_method") or "").strip()
                queries = [str(q) for q in (plan.get("queries") or []) if str(q).strip()]
                keywords = [str(k) for k in (plan.get("topic_keywords") or []) if str(k).strip()]
                if not queries:
                    fb = scraper.fallback_build_queries(topic, countries, budget, payment)
                    queries, keywords = fb["queries"], (keywords or fb["topic_keywords"])
                print(bold(f"\nPlan → {topic} | {', '.join(countries)} | Budget: {budget or 'Any'} | Pay: {payment or 'Any'}"))
                last_leads = run_multi_search(topic, countries, budget, payment, queries, keywords, provider, max_rounds, max_scrape)
                top_summary = "\n".join(f"#{i+1} {l.get('title','')[:60]} | emails={l.get('emails',[])} | fit={l.get('why_fit','')}" for i, l in enumerate(last_leads[:6]))
                history.extend([{"role": "user", "content": user_msg}, {"role": "assistant", "content": f"Ran multi-search for '{topic}' ({len(last_leads)} leads saved).\n{top_summary}"}])
            else:
                reply = (plan.get("reply") or "").strip()
                if not reply:
                    reply = ai_providers.chat_completion(history[-10:] + [{"role": "user", "content": user_msg}], provider=provider)["content"]
                print(f"\n{bold('ai >')} {reply}\n")
                history.extend([{"role": "user", "content": user_msg}, {"role": "assistant", "content": reply}])
        except KeyboardInterrupt:
            print(yellow("\n  [Cancelled current task — back to chat]\n"))
        except Exception as e:
            print(red(f"\n  [Error] {e}\n"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Client finder 2.0 LTS — made by project 289")
    parser.add_argument("--topic", help="One-shot multi-search instead of chat")
    parser.add_argument("--countries", default="USA,UK,Canada,Pakistan")
    parser.add_argument("--budget", default="")
    parser.add_argument("--payment", default="")
    parser.add_argument("--provider", default="auto")
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--max-scrape", type=int, default=20)
    parser.add_argument("--require-email", action="store_true")
    args = parser.parse_args()

    if args.topic:
        countries = [c.strip() for c in args.countries.split(",") if c.strip()]
        print_banner(", ".join(active_ai_names()) or "offline (rule-based)", args.rounds)
        fb = scraper.fallback_build_queries(args.topic, countries, args.budget, args.payment)
        queries, kws = fb["queries"], fb["topic_keywords"]
        if active_ai_names():
            try:
                plan = think_and_route(f"Find clients for {args.topic} in {', '.join(countries)} budget {args.budget} payment {args.payment}", [], args.provider)
                if plan.get("thought"):
                    print(dim(f"[Thought] {plan['thought']}"))
                queries = plan.get("queries") or queries
                kws = plan.get("topic_keywords") or kws
            except Exception as e:
                print(dim(f"(Planner fallback: {e})"))
        run_multi_search(args.topic, countries, args.budget, args.payment, queries, kws, args.provider, args.rounds, args.max_scrape, args.require_email)
        return

    chat_loop(provider=args.provider, max_rounds=args.rounds, max_scrape=args.max_scrape)


if __name__ == "__main__":
    main()
