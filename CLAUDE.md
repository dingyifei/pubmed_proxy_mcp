# PubMed Proxy MCP

## Project Overview

MCP server and CLI for accessing NCBI PubMed E-utilities with built-in rate limiting.
Provides article metadata lookup, full-text retrieval, BibTeX citation generation,
and bibliography (.bib) file management.

## Architecture

- `pubmed_proxy_mcp/ncbi_client.py` — Core NCBI E-utilities client with TokenBucket rate limiter.
  All API calls go through this client. Also handles CrossRef fallback for DOI-only citations.
- `pubmed_proxy_mcp/bib_manager.py` — BibTeX file manager using bibtexparser v2.
  Handles .bib file I/O, deduplication, search, and citekey lookup.
- `pubmed_proxy_mcp/bib_correct.py` — BibTeX correction engine. Compares .bib entries against
  authoritative NCBI/CrossRef metadata with smart field comparison (authors, pages, journals).
- `pubmed_proxy_mcp/server.py` — MCP server (FastMCP). Exposes all functionality as 14 MCP tools.
- `pubmed_proxy_mcp/cli.py` — Standalone CLI (`pubmed-proxy` command). Subcommands: lookup, citation, doi2pmid, correct, bib.
- `pubmed_proxy_mcp/__main__.py` — Entry point for `python -m pubmed_proxy_mcp` (runs MCP server via stdio).

## Development

```bash
pip install -e ".[bib]"       # Install with bib management support
pip install -e .              # Install without bibtexparser (MCP + basic CLI only)
pip install -e ".[dev]"       # Install dev dependencies (ruff, pytest)
```

## Environment Variables

- `NCBI_API_KEY` — Optional but recommended. Without it, rate limit is 3 req/s instead of 10 req/s.
  Get one at https://www.ncbi.nlm.nih.gov/account/settings/. Can also be passed via `--api-key` on the CLI.

## CI

GitHub Actions workflow (`.github/workflows/ci.yml`) runs ruff lint/format and pytest on push/PR.

## Running

```bash
# MCP server (stdio transport)
python -m pubmed_proxy_mcp

# CLI
pubmed-proxy lookup 23381990
pubmed-proxy bib fetch 23381990 --bib refs.bib
```

## Key Conventions

- BibTeX citekeys: `pmid_XXXXXXXX` for PubMed articles, `doi_<sanitized>` for CrossRef-only
- Rate limiting: 10 req/s to NCBI, 1 req/s to CrossRef
- bibtexparser is an optional dependency — bib commands fail gracefully if not installed
