"""
PubMed Proxy MCP Server.

Exposes NCBI E-utilities as MCP tools with built-in rate limiting.
Run via: python -m pubmed_proxy_mcp
"""

import json
import os
import re
from contextlib import asynccontextmanager

from mcp.server.fastmcp import FastMCP

from .ncbi_client import NCBIClient, ProxiedNCBIClient, TokenBucket, check_proxy_running


@asynccontextmanager
async def app_lifespan(server: FastMCP):
    """Initialize the NCBI client and rate limiters on server startup."""
    api_key = os.environ.get("NCBI_API_KEY", "")
    proxy_url = os.environ.get("PUBMED_PROXY_URL", "http://127.0.0.1:8765")
    crossref_bucket = TokenBucket(rate=1.0, capacity=1)

    if check_proxy_running(proxy_url):
        ncbi = ProxiedNCBIClient(api_key, proxy_url)
    else:
        rate = 10.0 if api_key else 3.0
        bucket = TokenBucket(rate=rate, capacity=int(rate))
        ncbi = NCBIClient(api_key, bucket)

    yield {"ncbi": ncbi, "crossref_bucket": crossref_bucket}


mcp = FastMCP("PubMed Proxy", lifespan=app_lifespan)


# ── Tools ────────────────────────────────────────────────────────────────────


@mcp.tool()
def get_article_metadata(pmid: str, ctx=None) -> str:
    """Get metadata and abstract for a single PubMed article.

    Returns title, authors, journal, year, DOI, and abstract text
    for the given PMID (PubMed ID).

    Args:
        pmid: PubMed ID (numeric string, e.g. "23381990")
    """
    if not pmid.strip().isdigit():
        return json.dumps({"error": "Invalid PMID — must be numeric"})
    ncbi = ctx.request_context.lifespan_context["ncbi"]
    try:
        result = ncbi.get_pmid_metadata(pmid.strip())
        return json.dumps(result, indent=2)
    except RuntimeError as e:
        return json.dumps({"pmid": pmid, "error": str(e)})


@mcp.tool()
def batch_get_metadata(pmids: str, ctx=None) -> str:
    """Batch fetch metadata for multiple PubMed articles (up to 20).

    Returns title, authors, journal, year, DOI, and abstract for each PMID.

    Args:
        pmids: Comma-separated PubMed IDs (e.g. "23381990,16855256,25157846")
    """
    pmid_list = [p.strip() for p in pmids.split(",") if p.strip()]
    if not pmid_list:
        return json.dumps({"error": "No PMIDs provided"})
    if len(pmid_list) > 20:
        return json.dumps({"error": "Maximum 20 PMIDs per batch"})
    if not all(p.isdigit() for p in pmid_list):
        return json.dumps({"error": "All PMIDs must be numeric"})
    ncbi = ctx.request_context.lifespan_context["ncbi"]
    try:
        results = ncbi.get_pmids_metadata(pmid_list)
        return json.dumps(results, indent=2)
    except RuntimeError as e:
        return json.dumps({"error": str(e)})


@mcp.tool()
def get_full_text(pmid: str, ctx=None) -> str:
    """Get full-text article content via PubMed Central (PMC).

    Not all articles have free full text. Returns the parsed text content
    if available, or an error message if the article is not in PMC.

    Args:
        pmid: PubMed ID (numeric string)
    """
    if not pmid.strip().isdigit():
        return json.dumps({"error": "Invalid PMID — must be numeric"})
    ncbi = ctx.request_context.lifespan_context["ncbi"]
    try:
        result = ncbi.get_fulltext(pmid.strip())
        return json.dumps(result, indent=2)
    except RuntimeError as e:
        return json.dumps({"pmid": pmid, "error": str(e)})


@mcp.tool()
def get_citation_bibtex(pmid: str, ctx=None) -> str:
    """Get a BibTeX citation entry for a PubMed article.

    Returns a BibTeX @article entry with author, title, journal, year,
    volume, number, pages, doi, and pmid fields. Citekey: pmid_XXXXXXXX.

    Args:
        pmid: PubMed ID (numeric string)
    """
    if not pmid.strip().isdigit():
        return f"Error: Invalid PMID '{pmid}' — must be numeric"
    ncbi = ctx.request_context.lifespan_context["ncbi"]
    try:
        xml = ncbi.efetch_citation_xml(pmid.strip())
        return ncbi._xml_to_bibtex(xml, pmid.strip())
    except RuntimeError as e:
        return f"Error: {e}"


@mcp.tool()
def get_citation_by_doi(doi: str, ctx=None) -> str:
    """Get a BibTeX citation for an article identified by DOI.

    Tries to find the PMID via NCBI first (better metadata). If no PMID
    is found, falls back to CrossRef metadata.

    Args:
        doi: Digital Object Identifier (e.g. "10.1128/JB.01411-12")
    """
    if not doi.strip():
        return "Error: No DOI provided"
    ncbi = ctx.request_context.lifespan_context["ncbi"]
    crossref_bucket = ctx.request_context.lifespan_context["crossref_bucket"]
    try:
        pmid = ncbi.esearch_doi_to_pmid(doi.strip())
        if pmid:
            xml = ncbi.efetch_citation_xml(pmid)
            return ncbi._xml_to_bibtex(xml, pmid)
        else:
            return ncbi.fetch_crossref_bibtex(doi.strip(), crossref_bucket)
    except RuntimeError as e:
        return f"Error: {e}"


@mcp.tool()
def search_doi_to_pmid(doi: str, ctx=None) -> str:
    """Convert a DOI to a PubMed ID (PMID).

    Searches NCBI for the given DOI and returns the corresponding PMID,
    or indicates that no PMID was found.

    Args:
        doi: Digital Object Identifier (e.g. "10.1038/s41467-019-13483-w")
    """
    if not doi.strip():
        return json.dumps({"error": "No DOI provided"})
    ncbi = ctx.request_context.lifespan_context["ncbi"]
    try:
        pmid = ncbi.esearch_doi_to_pmid(doi.strip())
        return json.dumps({"doi": doi.strip(), "pmid": pmid, "found": pmid is not None})
    except RuntimeError as e:
        return json.dumps({"doi": doi, "error": str(e)})


@mcp.tool()
def search_articles(
    query: str,
    max_results: str = "20",
    page_start: str = "0",
    sort: str = "relevance",
    date_type: str = "",
    min_date: str = "",
    max_date: str = "",
    include_summaries: str = "false",
    ctx=None,
) -> str:
    """Search PubMed with full query syntax.

    Supports field-specific filters (e.g. "Smith[Author] AND cancer[Title]"),
    boolean operators (AND, OR, NOT), date ranges, pagination, and sorting.

    Args:
        query: PubMed search query (e.g. "CRISPR AND 2024[PDAT]")
        max_results: Maximum results to return (default "20", max "10000")
        page_start: Result offset for pagination (default "0")
        sort: Sort order — "relevance", "pub_date", "author", "journal"
        date_type: Date field to filter — "pdat" (publication), "edat" (Entrez)
        min_date: Start date filter (YYYY/MM/DD or YYYY)
        max_date: End date filter (YYYY/MM/DD or YYYY)
        include_summaries: "true" to include title/authors/journal for each result
    """
    if not query.strip():
        return json.dumps({"error": "No query provided"})

    ncbi = ctx.request_context.lifespan_context["ncbi"]

    try:
        retmax = int(max_results)
        retstart = int(page_start)
    except ValueError:
        return json.dumps({"error": "max_results and page_start must be integers"})

    try:
        result = ncbi.esearch(
            query.strip(),
            retstart=retstart,
            retmax=retmax,
            sort=sort,
            datetype=date_type,
            mindate=min_date,
            maxdate=max_date,
        )
    except RuntimeError as e:
        return json.dumps({"error": str(e)})

    output = {
        "count": result["count"],
        "page_start": result["retstart"],
        "max_results": result["retmax"],
        "pmids": result["pmids"],
    }

    if include_summaries.lower() == "true" and result["pmids"]:
        try:
            summaries = ncbi.get_pmids_metadata(result["pmids"])
            output["results"] = summaries
        except RuntimeError as e:
            output["summary_error"] = str(e)

    return json.dumps(output, indent=2)


# ── Bibliography Management Tools ────────────────────────────────────────────


def _get_bib_manager(bib_dir: str):
    """Create a BibManager, importing bibtexparser lazily."""
    from .bib_manager import BibManager

    return BibManager(bib_dir)


@mcp.tool()
def bib_add_citation(
    bib_file: str,
    bib_dir: str = ".",
    pmid: str = "",
    doi: str = "",
    ctx=None,
) -> str:
    """Fetch a BibTeX citation and add it to a .bib file (deduplicates).

    Fetches citation by PMID or DOI, then adds to the specified .bib file.
    Skips if the citekey already exists.

    Args:
        bib_file: Target .bib filename (e.g. "Fur.bib")
        bib_dir: Directory containing .bib files (default: current directory)
        pmid: PubMed ID to fetch (provide pmid or doi, not both)
        doi: DOI to fetch (provide pmid or doi, not both)
    """
    if not pmid and not doi:
        return json.dumps({"error": "Provide either pmid or doi"})

    ncbi = ctx.request_context.lifespan_context["ncbi"]
    crossref_bucket = ctx.request_context.lifespan_context["crossref_bucket"]
    bib = _get_bib_manager(bib_dir)

    try:
        if doi:
            found_pmid = ncbi.esearch_doi_to_pmid(doi.strip())
            if found_pmid:
                xml = ncbi.efetch_citation_xml(found_pmid)
                bibtex = ncbi._xml_to_bibtex(xml, found_pmid)
            else:
                bibtex = ncbi.fetch_crossref_bibtex(doi.strip(), crossref_bucket)
        else:
            if not pmid.strip().isdigit():
                return json.dumps({"error": "Invalid PMID — must be numeric"})
            xml = ncbi.efetch_citation_xml(pmid.strip())
            bibtex = ncbi._xml_to_bibtex(xml, pmid.strip())

        added = bib.add_entry(bib_file, bibtex)
        identifier = doi if doi else f"pmid_{pmid.strip()}"
        return json.dumps(
            {
                "added": added,
                "identifier": identifier,
                "bib_file": bib_file,
                "message": f"{'Added' if added else 'Already exists'}: {identifier}",
            }
        )
    except RuntimeError as e:
        return json.dumps({"error": str(e)})


@mcp.tool()
def bib_search(keyword: str, bib_dir: str = ".") -> str:
    """Search across all .bib files for a keyword.

    Searches citekeys and all fields (title, author, journal, etc.) for
    the given keyword. Returns matching entries with their source .bib file.

    Args:
        keyword: Search term (case-insensitive)
        bib_dir: Directory containing .bib files (default: current directory)
    """
    bib = _get_bib_manager(bib_dir)
    results = bib.search_all(keyword)
    if not results:
        msg = f"No entries matching '{keyword}'"
        return json.dumps({"count": 0, "results": [], "message": msg})

    entries = []
    for bib_name, entry in results:
        title = ""
        for field in entry.fields:
            if field.key == "title":
                title = field.value.strip("{}")
                break
        entries.append({"bib_file": bib_name, "citekey": entry.key, "title": title})

    return json.dumps({"count": len(entries), "results": entries})


@mcp.tool()
def bib_list(bib_dir: str = ".", bib_file: str = "") -> str:
    """List entries in .bib files.

    Lists all entries in all .bib files, or entries in a specific file.

    Args:
        bib_dir: Directory containing .bib files (default: current directory)
        bib_file: Specific .bib file to list (default: all files)
    """
    bib = _get_bib_manager(bib_dir)

    if bib_file:
        files = [bib_file]
    else:
        files = bib.list_bib_files()

    if not files:
        return json.dumps({"files": [], "message": "No .bib files found"})

    result = []
    for fname in files:
        library = bib.load(fname)
        if not library.entries:
            continue
        entries = []
        for entry in library.entries:
            title = ""
            year = ""
            for field in entry.fields:
                if field.key == "title":
                    title = field.value.strip("{}")
                elif field.key == "year":
                    year = field.value
            entries.append({"citekey": entry.key, "title": title, "year": year})
        result.append({"bib_file": fname, "count": len(entries), "entries": entries})

    return json.dumps(result, indent=2)


@mcp.tool()
def bib_show(citekey: str, bib_dir: str = ".") -> str:
    """Show full BibTeX entry for a citekey.

    Searches all .bib files in the directory for the given citekey and
    returns the complete BibTeX entry.

    Args:
        citekey: Citation key (e.g. "pmid_23381990")
        bib_dir: Directory containing .bib files (default: current directory)
    """
    import bibtexparser

    bib = _get_bib_manager(bib_dir)
    result = bib.get_entry(citekey)
    if result is None:
        return json.dumps({"error": f"Citekey '{citekey}' not found in any .bib file"})

    bib_name, entry = result
    lib = bibtexparser.Library()
    lib.add(entry)
    bibtex_str = bibtexparser.write_string(lib)
    return json.dumps({"bib_file": bib_name, "citekey": citekey, "bibtex": bibtex_str})


@mcp.tool()
def bib_validate(
    markdown_file: str,
    bib_file: str,
    bib_dir: str = ".",
) -> str:
    """Validate citekeys in a markdown file against a .bib file.

    Finds @citekey references and PMID:XXXXX patterns in the markdown file
    and checks if they exist in the specified .bib file.

    Args:
        markdown_file: Path to the markdown file to validate
        bib_file: .bib file to validate against
        bib_dir: Directory containing .bib files (default: current directory)
    """
    if not os.path.exists(markdown_file):
        return json.dumps({"error": f"File not found: {markdown_file}"})

    bib = _get_bib_manager(bib_dir)
    library = bib.load(bib_file)
    existing_keys = {e.key for e in library.entries}

    with open(markdown_file) as f:
        content = f.read()

    citekeys = set(re.findall(r"@(pmid_\d+|doi_\S+)", content))
    raw_pmids = set(re.findall(r"PMID:(\d+)", content))

    missing = sorted(citekeys - existing_keys)
    unconverted = sorted(raw_pmids - {k.replace("pmid_", "") for k in existing_keys})

    return json.dumps(
        {
            "valid": not missing and not unconverted,
            "total_citekeys": len(citekeys),
            "total_raw_pmids": len(raw_pmids),
            "missing_citekeys": missing,
            "unconverted_pmids": unconverted,
        }
    )


@mcp.tool()
def bib_init(
    scan_dir: str,
    bib_dir: str = ".",
    include_subdirs: bool = False,
    ctx=None,
) -> str:
    """Scan markdown files for PMIDs, batch-fetch BibTeX, and create .bib files.

    For each markdown file containing PMID:XXXXX references, fetches BibTeX
    entries from PubMed and creates a corresponding .bib file.

    Args:
        scan_dir: Directory containing markdown files to scan
        bib_dir: Directory to write .bib files (default: current directory)
        include_subdirs: Also scan subdirectories for markdown files
    """
    if not os.path.isdir(scan_dir):
        return json.dumps({"error": f"Directory not found: {scan_dir}"})

    ncbi = ctx.request_context.lifespan_context["ncbi"]
    bib = _get_bib_manager(bib_dir)

    # Collect PMIDs per markdown file
    file_pmids = {}
    if include_subdirs:
        for root, _, files in os.walk(scan_dir):
            for fname in sorted(files):
                if not fname.endswith(".md"):
                    continue
                md_path = os.path.join(root, fname)
                with open(md_path) as f:
                    content = f.read()
                pmids = set(re.findall(r"PMID:(\d+)", content))
                if pmids:
                    file_pmids[fname] = pmids
    else:
        for fname in sorted(os.listdir(scan_dir)):
            if not fname.endswith(".md"):
                continue
            md_path = os.path.join(scan_dir, fname)
            if not os.path.isfile(md_path):
                continue
            with open(md_path) as f:
                content = f.read()
            pmids = set(re.findall(r"PMID:(\d+)", content))
            if pmids:
                file_pmids[fname] = pmids

    # Collect all unique PMIDs
    all_pmids = set()
    for pmids in file_pmids.values():
        all_pmids |= pmids

    if not all_pmids:
        return json.dumps(
            {
                "message": "No PMIDs found in markdown files",
                "files_scanned": len(file_pmids),
            }
        )

    # Fetch all unique PMIDs
    pmid_bibtex = {}
    for pmid in sorted(all_pmids):
        try:
            xml = ncbi.efetch_citation_xml(pmid)
            pmid_bibtex[pmid] = ncbi._xml_to_bibtex(xml, pmid)
        except RuntimeError:
            pass  # skip failures

    # Write per-file .bib files
    created = 0
    for md_fname, pmids in sorted(file_pmids.items()):
        bib_name = md_fname[:-3] + ".bib"
        added_any = False
        for pmid in sorted(pmids):
            if pmid in pmid_bibtex:
                if bib.add_entry(bib_name, pmid_bibtex[pmid]):
                    added_any = True
        if added_any:
            created += 1

    return json.dumps(
        {
            "unique_pmids": len(all_pmids),
            "fetched": len(pmid_bibtex),
            "files_with_pmids": len(file_pmids),
            "bib_files_created": created,
        }
    )


@mcp.tool()
def bib_stats(bib_dir: str = ".") -> str:
    """Get summary statistics for .bib files in a directory.

    Returns counts of .bib files, total entries, and unique citekeys.

    Args:
        bib_dir: Directory containing .bib files (default: current directory)
    """
    bib = _get_bib_manager(bib_dir)
    bib_files = bib.list_bib_files()

    total_entries = 0
    unique_keys = set()

    for fname in bib_files:
        library = bib.load(fname)
        total_entries += len(library.entries)
        for entry in library.entries:
            unique_keys.add(entry.key)

    return json.dumps(
        {
            "bib_files": len(bib_files),
            "total_entries": total_entries,
            "unique_citekeys": len(unique_keys),
        }
    )


@mcp.tool()
def bib_correct(input_file: str, output_file: str = "", ctx=None) -> str:
    """Correct a BibTeX file using authoritative NCBI/CrossRef metadata.

    For each entry, fetches correct metadata by DOI, PMID, or title search,
    compares fields intelligently (author names, page numbers, journals),
    and writes a corrected output file. Creates .bak backup if correcting
    in-place.

    Args:
        input_file: Path to input .bib file
        output_file: Path to output .bib file (default: in-place with .bak backup)
    """
    from .bib_correct import correct_bib_file

    if not os.path.exists(input_file):
        return json.dumps({"error": f"File not found: {input_file}"})

    ncbi = ctx.request_context.lifespan_context["ncbi"]
    crossref_bucket = ctx.request_context.lifespan_context["crossref_bucket"]

    out = output_file if output_file else input_file
    result = correct_bib_file(input_file, out, ncbi, crossref_bucket)

    # Return summary without the full changes list (can be large)
    return json.dumps(
        {
            "total": result["total"],
            "ok": result["ok"],
            "corrected": result["corrected"],
            "failed": result["failed"],
            "skipped": result["skipped"],
            "total_field_corrections": result["total_field_corrections"],
            "output_file": str(out),
            "log": result["log"],
        },
        indent=2,
    )
