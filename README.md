# pubmed-proxy-mcp

MCP server and CLI for NCBI PubMed E-utilities with built-in rate limiting.

## Features

- **Article metadata** — Fetch title, authors, journal, year, DOI, and abstract for any PMID
- **Batch lookup** — Fetch metadata for up to 20 PMIDs at once
- **Full-text retrieval** — Get full article text from PubMed Central (when available)
- **BibTeX citations** — Generate BibTeX entries from PMID or DOI (with CrossRef fallback)
- **Bibliography management** — Add citations to .bib files, search, list, validate, and batch-initialize
- **Rate limiting** — Built-in token bucket (10 req/s NCBI, 1 req/s CrossRef)

## Installation

```bash
pip install -e .            # Core (MCP server + basic CLI)
pip install -e ".[bib]"     # With bibliography management (bibtexparser)
```

Requires Python 3.10+ and an NCBI API key:

```bash
export NCBI_API_KEY="your-api-key"
# Get one at https://www.ncbi.nlm.nih.gov/account/settings/
```

## MCP Server

Run as an MCP server (stdio transport):

```bash
python -m pubmed_proxy_mcp
```

### MCP Tools

| Tool | Description |
|------|-------------|
| `get_article_metadata` | Get metadata + abstract for a single PMID |
| `batch_get_metadata` | Batch fetch metadata for up to 20 PMIDs |
| `get_full_text` | Get full-text article content via PMC |
| `get_citation_bibtex` | Get BibTeX entry for a PMID |
| `get_citation_by_doi` | Get BibTeX entry for a DOI |
| `search_doi_to_pmid` | Convert DOI to PMID |
| `bib_add_citation` | Fetch BibTeX and add to a .bib file |
| `bib_search` | Search across all .bib files |
| `bib_list` | List entries in .bib files |
| `bib_show` | Show full BibTeX for a citekey |
| `bib_validate` | Validate citekeys in markdown against .bib |
| `bib_init` | Scan markdown for PMIDs and create .bib files |
| `bib_stats` | Summary statistics for .bib files |

## CLI

The `pubmed-proxy` command provides direct access to all features:

### Article Lookup

```bash
# Single PMID
pubmed-proxy lookup 23381990

# Multiple PMIDs
pubmed-proxy lookup 23381990 16855256 25157846

# Full-text (PMC only)
pubmed-proxy lookup --full-text 23381990
```

### BibTeX Citations

```bash
# By PMID (to stdout, pipeable)
pubmed-proxy citation 23381990
pubmed-proxy citation 23381990 16855256 >> refs.bib

# By DOI
pubmed-proxy citation --doi 10.1128/JB.01411-12
```

### DOI to PMID

```bash
pubmed-proxy doi2pmid 10.1038/s41467-019-13483-w
```

### Bibliography Management

Requires `pip install -e ".[bib]"` (bibtexparser).

```bash
# Add citation to a .bib file
pubmed-proxy bib fetch 23381990 --bib Fur.bib
pubmed-proxy bib fetch --doi 10.1128/JB.01411-12 --bib Fur.bib

# Search across all .bib files
pubmed-proxy bib search "Fur" --dir ./citations

# List entries
pubmed-proxy bib list --dir ./citations
pubmed-proxy bib list --bib Fur.bib --dir ./citations

# Show full BibTeX for a citekey
pubmed-proxy bib show pmid_23381990 --dir ./citations

# Validate citekeys in markdown against .bib
pubmed-proxy bib validate evidence.md --bib evidence.bib --dir ./citations

# Validate all markdown files against their .bib files
pubmed-proxy bib validate-all --scan-dir ./evidence --dir ./citations

# Scan markdown files for PMIDs and create .bib files
pubmed-proxy bib init --scan-dir ./evidence --dir ./citations

# Statistics
pubmed-proxy bib stats --dir ./citations
```

## Claude Desktop Configuration

Add to your Claude Desktop config (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "pubmed": {
      "command": "python",
      "args": ["-m", "pubmed_proxy_mcp"],
      "env": {
        "NCBI_API_KEY": "your-api-key"
      }
    }
  }
}
```
