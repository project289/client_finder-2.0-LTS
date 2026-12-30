# Client finder 2.0 LTS

> **made by project 289**

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Claude Desktop](https://img.shields.io/badge/Claude%20Desktop-Electron-D97757?style=for-the-badge&logo=anthropic&logoColor=white)
![Claude Code](https://img.shields.io/badge/Claude%20Code-MCP%20Compatible-DA7857?style=for-the-badge&logo=anthropic&logoColor=white)
![MCP](https://img.shields.io/badge/MCP-10%20Free%20Engines-0EA5E9?style=for-the-badge)
![License](https://img.shields.io/badge/License-MIT-22C55E?style=for-the-badge)

A universal **AI-powered client finder** with **Think + Multi-Search** across **10 free search engines** (no search API keys required). Runs both as a **standalone terminal chat agent** and as an **MCP server** for **Claude Desktop (Electron)** and **Claude Code**.

## Features
- **Any niche/topic** — just type what clients you want
- **Think + Multi-Search** — plans diverse buyer-intent queries and refines results automatically across up to 2 rounds
- **Multi-AI router with auto-fallback** — OpenRouter, Google AI Studio (Gemini), Bytez, Grok (xAI), Custom OpenAI-compatible endpoint, or local Ollama
- **10 free search engines** — `google`, `bing`, `brave`, `duckduckgo`, `yahoo`, `yandex`, `mojeek`, `startpage`, `ecosia`, `searxng`
- **Deep contact scraper** — extracts emails (`mailto:`, obfuscated `[at]`/`[dot]`, Cloudflare `data-cfemail`), phones, social links, budget hints, country & payment signals
- **Export** — saves deduplicated leads to `~/Desktop/client_leads.csv` and `~/Desktop/client_leads.json`


(Ubuntu/Debian: run sudo apt install -y python3-venv first if needed.)
Optional: Claude Desktop (Electron)

Add to claude_desktop_config.json:

    Linux: ~/.config/Claude/claude_desktop_config.json

    macOS: ~/Library/Application Support/Claude/claude_desktop_config.json

    Windows: %APPDATA%\Claude\claude_desktop_config.json (or %LOCALAPPDATA%\Claude-Data\<id>\claude_desktop_config.json)

JSON

"client-finder-lts": {
  "command": "/path/to/.venv/bin/python",
  "args": ["/path/to/mcp_server.py"]
}

Optional: Claude Code

claude mcp add client-finder-lts -- /path/to/.venv/bin/python /path/to/mcp_server.py

Chat Commands

    Type anything normally — AI thinks & auto-runs multi-search when you ask for leads

    /find <topic> — Run multi-search directly (works even without an AI key)

    /providers — Check configured AI endpoints

    /engines — List the 10 free search engines

    /rounds <1-3> — Set max Think + Multi-Search rounds

    /leads — Show top leads from your last search

    /clear — Clear screen and chat memory

    /quit — Exit

Notes

    Never commit .env or personal lead CSVs.

    Set SEARXNG_URL in .env to use your own self-hosted SearXNG instance.

    Only collect publicly listed contact info and follow applicable email/privacy laws (CAN-SPAM, UK GDPR/PECR, CASL).

How to setup
mkdir ~/client-finder-lts
cd ~/client-finder-lts && python3 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt && ([ -f .env ] || cp .env.example .env) && .venv/bin/python client_finder.py


run command:


~/client-finder-lts/.venv/bin/python ~/client-finder-lts/client_finder.py
bye bye
