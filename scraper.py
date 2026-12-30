import csv
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from ddgs import DDGS

DDGS_ENGINES = [
    "google", "bing", "brave", "duckduckgo",
    "yahoo", "yandex", "mojeek", "startpage",
]
DIRECT_ENGINES = ["ecosia", "searxng"]
ALL_ENGINES = DDGS_ENGINES + DIRECT_ENGINES

PUBLIC_SEARXNG_INSTANCES = [
    "https://searx.be",
    "https://priv.au",
    "https://search.ononoki.org",
    "https://searx.tiekoetter.com",
]

COUNTRY_REGIONS = {
    "usa": "us-en", "united states": "us-en", "us": "us-en",
    "uk": "uk-en", "united kingdom": "uk-en",
    "canada": "ca-en", "ca": "ca-en",
    "pakistan": "pk-en", "pk": "pk-en",
    "australia": "au-en", "germany": "de-de", "india": "in-en", "uae": "wt-wt",
}

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

EMAIL_RE = re.compile(r"\b[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,24}\b")
OBFUSCATED_EMAIL_RE = re.compile(
    r"\b([a-zA-Z0-9._%+\-]+)\s*(?:\[at\]|\(at\)|\s+at\s+)\s*"
    r"([a-zA-Z0-9.\-]+)\s*(?:\[dot\]|\(dot\)|\s+dot\s+)\s*([a-zA-Z]{2,12})\b",
    re.IGNORECASE,
)
PHONE_RE = re.compile(r"(?:\+?\d{1,3}[\s.\-]?)?(?:\(?\d{3}\)?[\s.\-]?)\d{3}[\s.\-]?\d{4}")
BUDGET_RE = re.compile(
    r"(?:(?:\$|USD|£|GBP|€|EUR|CAD|C\$|AUD|PKR|Rs\.?|INR)\s*\d[\d,]*(?:\s*[-–to]+\s*(?:\$|£|€|C\$)?\d[\d,]*)?)"
    r"|(?:\d{2,6}\s*(?:usd|dollars|gbp|pounds|eur|euros|cad|pkr|\/hr|per\s+hour))",
    re.IGNORECASE,
)

IGNORED_EMAIL_FRAGMENTS = (
    "example.com", "example.org", "sentry.io", "wixpress.com",
    "cloudflare.com", "schema.org", "w3.org", "noreply", "no-reply",
    "donotreply", "mailer-daemon", "privacy@", "abuse@", "legal@",
    "dmca@", "copyright@", "wght@", "email@domain", "your@email",
    "name@domain", "test@test", "user@example",
)
IGNORED_EMAIL_EXTS = (
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp",
    ".css", ".js", ".woff", ".woff2", ".ico", ".bmp",
)
SKIP_SCRAPE_DOMAINS = ("facebook.com", "instagram.com", "tiktok.com", "pinterest.com")
NOISE_DOMAINS = ("wikipedia.org", "youtube.com", "youtu.be", "amazon.com", "udemy.com", "coursera.org")
CONTACT_PATH_HINTS = ("contact", "about", "hire", "services", "team", "support", "quote", "careers")

KNOWN_COUNTRY_PATTERNS = {
    "USA": re.compile(r"\b(usa|u\.s\.a\.?|united states|california|texas|florida|new york|chicago|austin|seattle)\b|\.us\b", re.I),
    "UK": re.compile(r"\b(uk|u\.k\.?|united kingdom|britain|england|scotland|wales|london|manchester|birmingham)\b|\.co\.uk\b|\.uk\b", re.I),
    "Canada": re.compile(r"\b(canada|canadian|toronto|vancouver|montreal|calgary|ottawa|ontario|alberta)\b|\.ca\b", re.I),
    "Pakistan": re.compile(r"\b(pakistan|pakistani|karachi|lahore|islamabad|rawalpindi|faisalabad|peshawar|multan)\b|\.pk\b", re.I),
    "Australia": re.compile(r"\b(australia|australian|sydney|melbourne|brisbane|perth)\b|\.com\.au\b", re.I),
    "Germany": re.compile(r"\b(germany|german|berlin|munich|hamburg|frankfurt)\b|\.de\b", re.I),
    "UAE": re.compile(r"\b(uae|dubai|abu dhabi|sharjah)\b|\.ae\b", re.I),
    "India": re.compile(r"\b(india|indian|mumbai|bangalore|bengaluru|delhi|hyderabad|pune)\b|\.in\b", re.I),
}

INTENT_KEYWORDS = (
    "looking for", "need help", "hire", "hiring", "freelancer", "consultant",
    "setup", "set up", "configure", "install", "build", "redesign", "developer",
    "budget", "willing to pay", "quote", "dm me", "email me", "rfp",
    "need someone", "contractor", "expert needed", "agency needed", "seeking",
)


def log(msg: str) -> None:
    print(f"[client-finder:scraper] {msg}", file=sys.stderr, flush=True)


def normalize_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return ""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return ""
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path}".rstrip("/") + (
        f"?{parsed.query}" if parsed.query else ""
    )


def get_region(countries: list[str] | None) -> str:
    if not countries:
        return "wt-wt"
    return COUNTRY_REGIONS.get(countries[0].strip().lower(), "wt-wt")


def decode_cfemail(hex_str: str) -> str:
    try:
        key = int(hex_str[:2], 16)
        return "".join(chr(int(hex_str[i:i + 2], 16) ^ key) for i in range(2, len(hex_str), 2))
    except Exception:
        return ""


def clean_email(raw: str) -> str | None:
    email = raw.strip().strip(".,;:()[]<>\"'").lower()
    if "@" not in email or email.startswith(".") or len(email) > 120:
        return None
    if any(email.endswith(ext) for ext in IGNORED_EMAIL_EXTS):
        return None
    if any(bad in email for bad in IGNORED_EMAIL_FRAGMENTS):
        return None
    local, _, domain = email.partition("@")
    if not local or "." not in domain or len(domain.split(".")[-1]) < 2:
        return None
    return email


def extract_emails(soup: BeautifulSoup, text: str) -> list[str]:
    found: set[str] = set()
    for a in soup.select("a[href^='mailto:']"):
        candidate = a.get("href", "").split("mailto:", 1)[1].split("?", 1)[0]
        if (cleaned := clean_email(candidate)):
            found.add(cleaned)
    for el in soup.select("[data-cfemail]"):
        if (cleaned := clean_email(decode_cfemail(el.get("data-cfemail", "")))):
            found.add(cleaned)
    for m in EMAIL_RE.findall(text):
        if (cleaned := clean_email(m)):
            found.add(cleaned)
    for local, domain, tld in OBFUSCATED_EMAIL_RE.findall(text):
        if (cleaned := clean_email(f"{local}@{domain}.{tld}")):
            found.add(cleaned)
    return sorted(found)


def detect_countries(text: str, url: str = "", target_countries: list[str] | None = None) -> list[str]:
    haystack = f"{text} {url}"
    hits = [name for name, rx in KNOWN_COUNTRY_PATTERNS.items() if rx.search(haystack)]
    for custom in (target_countries or []):
        c = custom.strip()
        if not c or c.lower() in ("any", "worldwide", "global", "remote"):
            continue
        if any(c.lower() == h.lower() for h in hits):
            continue
        if re.search(rf"\b{re.escape(c)}\b", haystack, re.I):
            hits.append(c)
    return hits


def detect_payment_signal(text: str, payment_method: str = "") -> dict[str, Any]:
    pref = (payment_method or "").strip().lower()
    explicit_pref = bool(pref and pref not in ("any", "none") and re.search(rf"\b{re.escape(pref)}\b", text, re.I))
    invoice_bank = bool(re.search(r"\b(invoice|invoicing|bank transfer|wire transfer|wise|swift|iban)\b", text, re.I))
    other_pay = bool(re.search(r"\b(payoneer|paypal|stripe|upwork|fiverr|escrow|crypto|usdt)\b", text, re.I))
    remote_hire = bool(re.search(r"\b(freelance|freelancer|contractor|remote|consultant|fixed price|project[- ]based)\b", text, re.I))

    if explicit_pref:
        status = f"explicit_{pref}"
    elif invoice_bank or remote_hire:
        status = "likely_invoice_friendly"
    elif other_pay:
        status = "other_payment_mentioned"
    else:
        status = "unknown_confirm"

    return {
        "payment_status": status,
        "explicit_payment_match": explicit_pref,
        "mentions_invoice_or_bank": invoice_bank,
        "mentions_remote_or_freelance": remote_hire,
    }


def extract_numeric_budget_usd(mentions: list[str]) -> float | None:
    values: list[float] = []
    for m in mentions:
        low = m.lower()
        nums = re.findall(r"\d[\d,]*", m)
        if not nums:
            continue
        try:
            raw_val = float(nums[-1].replace(",", ""))
        except ValueError:
            continue
        if "pkr" in low or "rs" in low:
            values.append(round(raw_val / 280.0, 2))
        elif "inr" in low:
            values.append(round(raw_val / 85.0, 2))
        elif "£" in low or "gbp" in low:
            values.append(round(raw_val * 1.25, 2))
        elif "€" in low or "eur" in low:
            values.append(round(raw_val * 1.08, 2))
        elif "cad" in low or "c$" in low:
            values.append(round(raw_val * 0.72, 2))
        else:
            values.append(raw_val)
    return max(values) if values else None


def rule_score_lead(
    text: str,
    url: str,
    emails: list[str],
    budget_mentions: list[str],
    countries: list[str],
    payment_info: dict[str, Any],
    topic_keywords: list[str] | None = None,
    target_countries: list[str] | None = None,
    min_budget_usd: float = 0,
) -> tuple[int, list[str]]:
    score = 0
    reasons: list[str] = []
    low = text.lower()

    kws = [k.lower() for k in (topic_keywords or []) if len(k.strip()) >= 2]
    if kws:
        t_hits = sum(1 for kw in kws if kw in low)
        if t_hits >= 2:
            score += 25
            reasons.append(f"strong topic match ({t_hits} keywords)")
        elif t_hits == 1:
            score += 12
            reasons.append("partial topic match")

    i_hits = sum(1 for kw in INTENT_KEYWORDS if kw in low)
    if i_hits >= 2:
        score += 20
        reasons.append(f"buying/hiring intent ({i_hits} signals)")
    elif i_hits == 1:
        score += 10
        reasons.append("possible buying intent")

    if emails:
        score += 20
        reasons.append(f"found {len(emails)} email(s)")

    est = extract_numeric_budget_usd(budget_mentions)
    if est is not None:
        if est >= max(1, min_budget_usd):
            score += 18
            reasons.append(f"budget ~${est:.0f}+")
        else:
            score += 6
            reasons.append(f"budget mentioned (~${est:.0f})")
    elif any(w in low for w in ("budget", "quote", "paid", "hourly", "fixed price")):
        score += 8
        reasons.append("mentions paid project")

    if countries:
        tc_lower = {c.lower() for c in (target_countries or [])}
        if not tc_lower or any(c.lower() in tc_lower for c in countries) or "any" in tc_lower or "worldwide" in tc_lower:
            score += 10
            reasons.append(f"country: {', '.join(countries)}")

    if payment_info["explicit_payment_match"]:
        score += 15
        reasons.append(f"explicit payment match ({payment_info['payment_status']})")
    elif payment_info["mentions_invoice_or_bank"] or payment_info["mentions_remote_or_freelance"]:
        score += 5
        reasons.append("remote/invoice friendly")

    host = urlparse(url).netloc.lower()
    if any(bad in host for bad in NOISE_DOMAINS):
        score -= 20
        reasons.append("likely reference/video site")

    return max(0, min(100, score)), reasons


def fallback_build_queries(
    topic: str,
    countries: list[str] | None = None,
    budget: str = "",
    payment_method: str = "",
) -> dict[str, Any]:
    target_countries = [c.strip() for c in (countries or []) if c.strip()] or ["USA", "UK", "Canada", "Pakistan"]
    raw_words = [w for w in re.findall(r"[a-zA-Z0-9+#\-]+", topic.lower()) if len(w) >= 3]
    stop = {"for", "and", "the", "with", "that", "from", "need", "find", "clients", "client", "who", "are", "around", "more"}
    topic_keywords = list(dict.fromkeys([w for w in raw_words if w not in stop]))[:10]

    pay_clause = f'"{payment_method}" OR invoice' if payment_method and payment_method.lower() not in ("any", "none") else "invoice OR paid"
    budget_clause = f'("{budget}" OR budget OR quote)' if budget else "(budget OR quote OR paid)"

    queries = [
        f'"{topic}" ("looking for" OR "need help" OR "hiring") email OR "@"',
        f'"{topic}" {budget_clause}',
        f'"{topic}" (freelancer OR contractor OR consultant) {pay_clause}',
        f'site:reddit.com ("forhire" OR "slavelabour" OR "freelance" OR "hiring") "{topic}"',
    ]
    for c in target_countries[:4]:
        if c.lower() not in ("any", "worldwide", "global", "remote"):
            queries.append(f'"{topic}" ("looking for" OR need OR contact) "{c}"')

    return {
        "topic": topic,
        "topic_keywords": topic_keywords,
        "target_countries": target_countries,
        "payment_method": payment_method,
        "budget": budget,
        "queries": list(dict.fromkeys(queries))[:8],
    }


def _search_ddgs_engine(engine: str, query: str, region: str, max_results: int, timelimit: str | None) -> list[dict[str, str]]:
    kwargs: dict[str, Any] = {
        "region": region, "safesearch": "off", "max_results": max_results, "backend": engine,
    }
    if timelimit:
        kwargs["timelimit"] = timelimit
    try:
        raw = DDGS(timeout=12).text(query, **kwargs)
    except Exception:
        kwargs["region"] = "wt-wt"
        raw = DDGS(timeout=12).text(query, **kwargs)

    results = []
    for item in raw or []:
        url = normalize_url(item.get("href", ""))
        if url:
            results.append({
                "title": (item.get("title") or "").strip(),
                "url": url,
                "snippet": (item.get("body") or "").strip(),
                "engine": engine,
            })
    return results


def _search_ecosia(query: str, max_results: int) -> list[dict[str, str]]:
    with httpx.Client(headers=DEFAULT_HEADERS, follow_redirects=True, timeout=12.0) as client:
        resp = client.get("https://www.ecosia.org/search", params={"q": query})
        resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    results: list[dict[str, str]] = []
    seen: set[str] = set()
    for block in soup.select("div.result, article.result, section.mainline div[data-test-id='mainline-result-web']"):
        a = block.select_one("a.result__link, a[data-test-id='result-link'], h2 a")
        if not a:
            continue
        url = normalize_url(a.get("href", ""))
        if not url or "ecosia.org" in urlparse(url).netloc or url in seen:
            continue
        seen.add(url)
        title_el = block.select_one("h2, .result__title")
        snip_el = block.select_one(".result__description, p")
        results.append({
            "title": title_el.get_text(" ", strip=True) if title_el else a.get_text(" ", strip=True),
            "url": url,
            "snippet": snip_el.get_text(" ", strip=True) if snip_el else "",
            "engine": "ecosia",
        })
        if len(results) >= max_results:
            break
    return results


def _search_searxng(query: str, max_results: int) -> list[dict[str, str]]:
    custom = os.environ.get("SEARXNG_URL", "").strip().rstrip("/")
    instances = ([custom] if custom else []) + PUBLIC_SEARXNG_INSTANCES
    last_err: Exception | None = None
    for base in instances:
        try:
            with httpx.Client(headers=DEFAULT_HEADERS, follow_redirects=True, timeout=10.0) as client:
                resp = client.get(f"{base}/search", params={"q": query, "format": "json", "language": "en"})
                resp.raise_for_status()
                data = resp.json()
            results = []
            for item in (data.get("results") or [])[:max_results]:
                url = normalize_url(item.get("url", ""))
                if url:
                    results.append({
                        "title": (item.get("title") or "").strip(),
                        "url": url,
                        "snippet": (item.get("content") or "").strip(),
                        "engine": "searxng",
                    })
            if results:
                return results
        except Exception as e:
            last_err = e
    raise RuntimeError(f"All SearXNG instances unavailable: {last_err}")


def _run_single_engine(engine: str, query: str, region: str, max_results: int, timelimit: str | None):
    try:
        if engine in DDGS_ENGINES:
            return engine, _search_ddgs_engine(engine, query, region, max_results, timelimit), None
        if engine == "ecosia":
            return engine, _search_ecosia(query, max_results), None
        if engine == "searxng":
            return engine, _search_searxng(query, max_results), None
        return engine, [], f"Unknown engine: {engine}"
    except Exception as e:
        log(f"Engine '{engine}' error: {e}")
        return engine, [], str(e)[:160]


def search_10_engines(
    query: str,
    countries: list[str] | None = None,
    max_results_per_engine: int = 8,
    timelimit: str | None = "y",
    engines: list[str] | None = None,
) -> dict[str, Any]:
    selected = [e.lower() for e in (engines or ALL_ENGINES) if e.lower() in ALL_ENGINES] or ALL_ENGINES
    region = get_region(countries)
    max_results_per_engine = max(1, min(20, max_results_per_engine))

    dedup: dict[str, dict[str, Any]] = {}
    engine_status: dict[str, dict[str, Any]] = {}

    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {
            pool.submit(_run_single_engine, eng, query, region, max_results_per_engine, timelimit): eng
            for eng in selected
        }
        for fut in as_completed(futures):
            eng, res, err = fut.result()
            engine_status[eng] = {"count": len(res), "ok": err is None and len(res) > 0, "error": err}
            for item in res:
                u = item["url"]
                if u in dedup:
                    if eng not in dedup[u]["engines"]:
                        dedup[u]["engines"].append(eng)
                    if len(item["snippet"]) > len(dedup[u]["snippet"]):
                        dedup[u]["snippet"] = item["snippet"]
                else:
                    dedup[u] = {
                        "title": item["title"], "url": u,
                        "snippet": item["snippet"], "engines": [eng],
                    }

    ranked = sorted(dedup.values(), key=lambda x: len(x["engines"]), reverse=True)
    return {
        "query": query,
        "engines_queried": len(selected),
        "engines_succeeded": sum(1 for s in engine_status.values() if s["ok"]),
        "engine_status": engine_status,
        "total_unique_results": len(ranked),
        "results": ranked,
    }


def _fetch_page(client: httpx.Client, url: str):
    try:
        resp = client.get(url)
        ctype = resp.headers.get("content-type", "").lower()
        if resp.status_code >= 400 or ("html" not in ctype and "text" not in ctype):
            return None
        html = resp.text[:400_000]
        return html, BeautifulSoup(html, "html.parser")
    except Exception:
        return None


def scrape_single_url(
    url: str,
    hint_title: str = "",
    hint_snippet: str = "",
    topic_keywords: list[str] | None = None,
    target_countries: list[str] | None = None,
    payment_method: str = "",
    min_budget_usd: float = 0,
) -> dict[str, Any]:
    url = normalize_url(url)
    host = urlparse(url).netloc.lower()
    base: dict[str, Any] = {
        "url": url, "domain": host, "title": hint_title, "snippet": hint_snippet[:420],
        "page_excerpt": "", "emails": [], "phones": [], "contact_links": [],
        "social_links": [], "budget_mentions": [], "estimated_budget_usd": None,
        "countries": detect_countries(f"{hint_title} {hint_snippet}", url, target_countries),
        "payment_status": "unknown_confirm", "explicit_payment_match": False,
        "rule_score": 0, "score_reasons": [], "scrape_status": "skipped",
    }

    if not url or any(skip in host for skip in SKIP_SCRAPE_DOMAINS):
        base["scrape_status"] = "skipped_blocked_domain"
        return base

    collected_emails: set[str] = set()
    collected_phones: set[str] = set()
    contact_links: list[str] = []
    social_links: set[str] = set()
    text_parts = [hint_title, hint_snippet]
    visible_text = ""

    with httpx.Client(headers=DEFAULT_HEADERS, follow_redirects=True, timeout=12.0) as client:
        fetched = _fetch_page(client, url)
        if not fetched:
            combined = " ".join(text_parts)
            budget_mentions = list(dict.fromkeys(BUDGET_RE.findall(combined)))[:8]
            emails = sorted(set(c for e in EMAIL_RE.findall(combined) if (c := clean_email(e))))
            countries = detect_countries(combined, url, target_countries)
            pay = detect_payment_signal(combined, payment_method)
            score, reasons = rule_score_lead(combined, url, emails, budget_mentions, countries, pay, topic_keywords, target_countries, min_budget_usd)
            base.update({
                "emails": emails, "budget_mentions": budget_mentions,
                "estimated_budget_usd": extract_numeric_budget_usd(budget_mentions),
                "countries": countries, "payment_status": pay["payment_status"],
                "explicit_payment_match": pay["explicit_payment_match"],
                "rule_score": score, "score_reasons": reasons,
                "scrape_status": "fetch_failed_used_snippet",
            })
            return base

        _, soup = fetched
        if soup.title and soup.title.string:
            base["title"] = soup.title.get_text(" ", strip=True)[:180]
        meta = soup.find("meta", attrs={"name": "description"})
        if meta and meta.get("content"):
            text_parts.append(meta["content"])

        same_domain_candidates: list[str] = []
        for a in soup.find_all("a", href=True):
            abs_url = urljoin(url, a["href"].strip())
            parsed_abs = urlparse(abs_url)
            if parsed_abs.scheme not in ("http", "https"):
                continue
            link_text = a.get_text(" ", strip=True).lower()
            if any(s in parsed_abs.netloc.lower() for s in ("linkedin.com/", "x.com/", "twitter.com/", "github.com/", "upwork.com/", "reddit.com/u/")):
                if len(social_links) < 6:
                    social_links.add(abs_url)
            if parsed_abs.netloc.lower() == host and abs_url.rstrip("/") != url.rstrip("/"):
                if any(h in parsed_abs.path.lower() or h in link_text for h in CONTACT_PATH_HINTS):
                    if abs_url not in same_domain_candidates:
                        same_domain_candidates.append(abs_url)

        collected_emails.update(extract_emails(soup, soup.get_text(" ", strip=True)))
        for tag in soup(["script", "style", "noscript", "svg"]):
            tag.decompose()
        visible_text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))[:10_000]
        text_parts.append(visible_text)

        for ph in PHONE_RE.findall(visible_text)[:3]:
            if len(re.sub(r"\D", "", ph)) >= 10:
                collected_phones.add(ph.strip())

        if not collected_emails and same_domain_candidates:
            for c_url in same_domain_candidates[:2]:
                time.sleep(0.35)
                c_fetched = _fetch_page(client, c_url)
                if not c_fetched:
                    continue
                _, c_soup = c_fetched
                contact_links.append(c_url)
                collected_emails.update(extract_emails(c_soup, c_soup.get_text(" ", strip=True)))
                for tag in c_soup(["script", "style", "noscript", "svg"]):
                    tag.decompose()
                c_text = re.sub(r"\s+", " ", c_soup.get_text(" ", strip=True))[:5_000]
                text_parts.append(c_text)
                for ph in PHONE_RE.findall(c_text)[:2]:
                    if len(re.sub(r"\D", "", ph)) >= 10:
                        collected_phones.add(ph.strip())
                if collected_emails:
                    break
        else:
            contact_links = same_domain_candidates[:3]

    combined = " ".join(text_parts)
    budget_mentions = list(dict.fromkeys(BUDGET_RE.findall(combined)))[:10]
    countries = detect_countries(combined, url, target_countries)
    pay = detect_payment_signal(combined, payment_method)
    emails_list = sorted(collected_emails)
    score, reasons = rule_score_lead(combined, url, emails_list, budget_mentions, countries, pay, topic_keywords, target_countries, min_budget_usd)

    base.update({
        "snippet": (hint_snippet or visible_text)[:420],
        "page_excerpt": visible_text[:1800],
        "emails": emails_list, "phones": sorted(collected_phones)[:4],
        "contact_links": contact_links[:4], "social_links": sorted(social_links)[:6],
        "budget_mentions": budget_mentions,
        "estimated_budget_usd": extract_numeric_budget_usd(budget_mentions),
        "countries": countries, "payment_status": pay["payment_status"],
        "explicit_payment_match": pay["explicit_payment_match"],
        "rule_score": score, "score_reasons": reasons, "scrape_status": "ok",
    })
    return base


def scrape_batch(
    items: list[dict[str, str]],
    topic_keywords: list[str] | None = None,
    target_countries: list[str] | None = None,
    payment_method: str = "",
    min_budget_usd: float = 0,
    require_email: bool = False,
    min_score: int = 0,
) -> list[dict[str, Any]]:
    scraped: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = [
            pool.submit(
                scrape_single_url,
                it.get("url", ""), it.get("title", ""), it.get("snippet", ""),
                topic_keywords, target_countries, payment_method, min_budget_usd,
            )
            for it in items if it.get("url")
        ]
        for fut in as_completed(futures):
            try:
                scraped.append(fut.result())
            except Exception as e:
                log(f"Scrape error: {e}")

    filtered = [x for x in scraped if (not require_email or x["emails"]) and x["rule_score"] >= min_score]
    filtered.sort(key=lambda x: (x["rule_score"], len(x["emails"])), reverse=True)
    return filtered


def save_leads(leads: list[dict[str, Any]], csv_path: str = "", json_path: str = "") -> dict[str, Any]:
    desktop = Path.home() / "Desktop"
    base_dir = desktop if desktop.exists() else Path.home()
    target_csv = Path(csv_path).expanduser() if csv_path else (base_dir / "client_leads.csv")
    target_csv.parent.mkdir(parents=True, exist_ok=True)

    columns = [
        "final_score", "is_buyer", "rule_score", "ai_score", "title", "url", "domain",
        "emails", "phones", "countries", "estimated_budget_usd", "budget_mentions",
        "payment_status", "contact_links", "social_links", "why_fit",
        "outreach_email", "snippet", "score_reasons",
    ]

    existing_urls: set[str] = set()
    exists = target_csv.exists() and target_csv.stat().st_size > 0
    if exists:
        with target_csv.open("r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                if row.get("url"):
                    existing_urls.add(row["url"].strip())

    added = 0
    skipped = 0
    with target_csv.open("a", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        if not exists:
            writer.writeheader()
        for lead in leads:
            u = (lead.get("url") or "").strip()
            if not u or u in existing_urls:
                skipped += 1
                continue
            existing_urls.add(u)
            writer.writerow({
                "final_score": lead.get("ai_score") if lead.get("ai_score") is not None else lead.get("rule_score", ""),
                "is_buyer": lead.get("is_buyer", ""),
                "rule_score": lead.get("rule_score", ""),
                "ai_score": lead.get("ai_score", ""),
                "title": (lead.get("title") or "")[:200],
                "url": u, "domain": lead.get("domain", ""),
                "emails": "; ".join(lead.get("emails") or []),
                "phones": "; ".join(lead.get("phones") or []),
                "countries": ", ".join(lead.get("countries") or []),
                "estimated_budget_usd": lead.get("estimated_budget_usd", ""),
                "budget_mentions": "; ".join(lead.get("budget_mentions") or []),
                "payment_status": lead.get("payment_status", ""),
                "contact_links": "; ".join(lead.get("contact_links") or []),
                "social_links": "; ".join(lead.get("social_links") or []),
                "why_fit": (lead.get("why_fit") or "").replace("\n", " "),
                "outreach_email": (lead.get("outreach_email") or "").replace("\n", "\\n"),
                "snippet": (lead.get("snippet") or "").replace("\n", " ")[:400],
                "score_reasons": "; ".join(lead.get("score_reasons") or []),
            })
            added += 1

    saved_json = None
    if json_path:
        target_json = Path(json_path).expanduser()
        target_json.parent.mkdir(parents=True, exist_ok=True)
        target_json.write_text(json.dumps(leads, indent=2, ensure_ascii=False), encoding="utf-8")
        saved_json = str(target_json)

    return {"csv_path": str(target_csv), "json_path": saved_json, "added_rows": added, "skipped_duplicates": skipped}
