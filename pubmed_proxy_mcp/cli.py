#!/usr/bin/env python3
"""
CLI for PubMed proxy — lookup articles, fetch BibTeX citations, manage .bib files.

Usage:
    pubmed-proxy lookup 23381990
    pubmed-proxy lookup 23381990 16855256 25157846
    pubmed-proxy lookup --full-text 23381990
    pubmed-proxy citation 23381990
    pubmed-proxy citation 23381990 16855256 >> refs.bib
    pubmed-proxy citation --doi 10.1128/JB.01411-12
    pubmed-proxy doi2pmid 10.1038/s41467-019-13483-w
    pubmed-proxy bib fetch 23381990 --bib Fur.bib
    pubmed-proxy bib fetch --doi 10.1128/JB.01411-12 --bib Fur.bib
    pubmed-proxy bib search "Fur" [--dir .]
    pubmed-proxy bib list [--bib Fur.bib] [--dir .]
    pubmed-proxy bib show pmid_23381990 [--dir .]

Requires: NCBI_API_KEY environment variable (or --api-key flag).
"""

import argparse
import os
import re
import sys

from .ncbi_client import NCBIClient, ProxiedNCBIClient, TokenBucket


def _make_client(args):
    """Create NCBIClient from args or environment."""
    api_key = getattr(args, "api_key", None) or os.environ.get("NCBI_API_KEY", "")
    server_url = getattr(args, "server", None)

    if server_url:
        return ProxiedNCBIClient(api_key, server_url)

    if not api_key:
        print(
            "Warning: NCBI_API_KEY not set — using lower rate limit (3 req/s).\n"
            "  For 10 req/s, get a key at https://www.ncbi.nlm.nih.gov/account/settings/\n"
            "  Then: export NCBI_API_KEY=<key>  or pass --api-key <key>",
            file=sys.stderr,
        )
    rate = 10.0 if api_key else 3.0
    bucket = TokenBucket(rate=rate, capacity=int(rate))
    return NCBIClient(api_key, bucket)


def _make_crossref_bucket():
    return TokenBucket(rate=1.0, capacity=1)


# ── Formatters ───────────────────────────────────────────────────────────────


def format_metadata(result):
    """Format a single PMID result for human-readable output."""
    lines = []
    pmid = result.get("pmid", "?")

    if not result.get("valid", False):
        lines.append(f"PMID: {pmid}")
        lines.append("Valid: No")
        lines.append(f"Error: {result.get('error', 'Unknown error')}")
        return "\n".join(lines)

    lines.append(f"PMID: {pmid}")
    lines.append("Valid: Yes")
    lines.append(f"Title: {result.get('title', 'N/A')}")

    authors = result.get("authors", [])
    if authors:
        if len(authors) <= 5:
            lines.append(f"Authors: {', '.join(authors)}")
        else:
            lines.append(f"Authors: {', '.join(authors[:5])}, ... (+{len(authors) - 5} more)")

    journal = result.get("journal", "")
    year = result.get("year", "")
    if journal and year:
        lines.append(f"Journal: {journal} ({year})")
    elif journal:
        lines.append(f"Journal: {journal}")

    doi = result.get("doi", "")
    if doi:
        lines.append(f"DOI: {doi}")

    abstract = result.get("abstract", "")
    if abstract:
        lines.append(f"Abstract: {abstract}")

    return "\n".join(lines)


def format_fulltext(result):
    """Format a full-text result."""
    lines = []
    pmid = result.get("pmid", "?")

    if not result.get("valid", False):
        lines.append(f"PMID: {pmid}")
        lines.append("Valid: No")
        lines.append(f"Error: {result.get('error', 'Unknown error')}")
        return "\n".join(lines)

    error = result.get("error")
    if error:
        lines.append(f"PMID: {pmid}")
        lines.append("Valid: Yes")
        lines.append(f"Error: {error}")
        return "\n".join(lines)

    pmcid = result.get("pmcid", "?")
    lines.append(f"PMID: {pmid} (Full Text)")
    lines.append(f"PMCID: {pmcid}")
    lines.append("")
    lines.append(result.get("full_text", ""))
    return "\n".join(lines)


# ── Subcommands ──────────────────────────────────────────────────────────────


def cmd_lookup(args):
    """Look up PMID metadata (human-readable output)."""
    client = _make_client(args)

    if args.full_text:
        if len(args.pmids) > 1:
            print("Warning: --full-text only fetches the first PMID", file=sys.stderr)
        try:
            result = client.get_fulltext(args.pmids[0])
            print(format_fulltext(result))
        except RuntimeError as e:
            print(f"Error: {e}", file=sys.stderr)
            sys.exit(1)
    elif len(args.pmids) == 1:
        try:
            result = client.get_pmid_metadata(args.pmids[0])
            print(format_metadata(result))
        except RuntimeError as e:
            print(f"Error: {e}", file=sys.stderr)
            sys.exit(1)
    else:
        try:
            results = client.get_pmids_metadata(args.pmids[:20])
            for i, result in enumerate(results):
                print(format_metadata(result))
                if i < len(results) - 1:
                    print()
        except RuntimeError as e:
            print(f"Error: {e}", file=sys.stderr)
            sys.exit(1)


def cmd_citation(args):
    """Fetch BibTeX citation(s) to stdout (pipeable)."""
    client = _make_client(args)
    crossref_bucket = _make_crossref_bucket()

    if args.doi:
        try:
            pmid = client.esearch_doi_to_pmid(args.doi)
            if pmid:
                xml = client.efetch_citation_xml(pmid)
                print(client._xml_to_bibtex(xml, pmid))
            else:
                print(client.fetch_crossref_bibtex(args.doi, crossref_bucket))
        except RuntimeError as e:
            print(f"Error: {e}", file=sys.stderr)
            sys.exit(1)
        return

    if not args.pmids:
        print("Error: provide at least one PMID or --doi", file=sys.stderr)
        sys.exit(1)

    entries = []
    for pmid in args.pmids:
        if not pmid.isdigit():
            print(f"Warning: skipping non-numeric '{pmid}'", file=sys.stderr)
            continue
        try:
            xml = client.efetch_citation_xml(pmid)
            entries.append(client._xml_to_bibtex(xml, pmid))
        except RuntimeError as e:
            print(f"Error fetching PMID {pmid}: {e}", file=sys.stderr)

    if entries:
        print("\n\n".join(entries))


def cmd_doi2pmid(args):
    """Convert DOI to PMID."""
    client = _make_client(args)
    try:
        pmid = client.esearch_doi_to_pmid(args.doi)
        if pmid:
            print(f"DOI: {args.doi}")
            print(f"PMID: {pmid}")
        else:
            print(f"DOI: {args.doi}")
            print("PMID: not found")
    except RuntimeError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


def cmd_search(args):
    """Search PubMed with full query syntax."""
    client = _make_client(args)

    retstart = args.page * args.max if args.page else 0

    try:
        result = client.esearch(
            args.query,
            retstart=retstart,
            retmax=args.max,
            sort=args.sort,
            datetype=args.date_type,
            mindate=args.min_date,
            maxdate=args.max_date,
        )
    except RuntimeError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    count = result["count"]
    pmids = result["pmids"]
    start = result["retstart"]
    end = start + len(pmids)

    if count == 0:
        print("No results found.")
        return

    print(f"Found {count} results (showing {start + 1}-{end}):\n")

    if args.summaries and pmids:
        try:
            summaries = client.get_pmids_metadata(pmids)
            for i, s in enumerate(summaries):
                print(f"  PMID: {s.get('pmid', '?')}")
                print(f"  Title: {s.get('title', 'N/A')}")
                authors = s.get("authors", [])
                if authors:
                    if len(authors) <= 3:
                        print(f"  Authors: {'; '.join(authors)}")
                    else:
                        print(f"  Authors: {'; '.join(authors[:3])} (+{len(authors) - 3} more)")
                journal = s.get("journal", "")
                year = s.get("year", "")
                if journal:
                    jline = f"  Journal: {journal}"
                    if year:
                        jline += f" ({year})"
                    print(jline)
                if i < len(summaries) - 1:
                    print()
        except RuntimeError as e:
            print(f"Error fetching summaries: {e}", file=sys.stderr)
            for pmid in pmids:
                print(f"  {pmid}")
    else:
        for pmid in pmids:
            print(f"  {pmid}")


def cmd_server(args):
    """Start the rate-limiting proxy server."""
    from .proxy_server import run_server

    api_key = getattr(args, "api_key", None) or os.environ.get("NCBI_API_KEY", "")
    run_server(port=args.port, api_key=api_key)


def cmd_correct(args):
    """Correct a .bib file using authoritative NCBI/CrossRef metadata."""
    from .bib_correct import correct_bib_file

    client = _make_client(args)
    crossref_bucket = _make_crossref_bucket()

    input_path = args.input
    if not os.path.exists(input_path):
        print(f"Error: file not found: {input_path}", file=sys.stderr)
        sys.exit(1)

    output_path = args.output if args.output else input_path

    print(f"Correcting {input_path}...", file=sys.stderr)
    result = correct_bib_file(input_path, output_path, client, crossref_bucket)

    # Print log
    for line in result["log"]:
        print(line)

    # Summary
    print(f"\nSummary: {result['total']} entries processed")
    print(f"  Verified OK:  {result['ok']}")
    print(f"  Corrected:    {result['corrected']}")
    print(f"  Failed:       {result['failed']}")
    print(f"  Skipped:      {result['skipped']}")
    if result["entries_corrected"]:
        print(
            f"\nTotal corrections: {result['total_field_corrections']} "
            f"across {result['entries_corrected']} entries"
        )
    print(f"Output: {output_path}")


def cmd_bib(args):
    """Bib file management subcommands."""
    try:
        from .bib_manager import BibManager
    except ImportError:
        print(
            "Error: bibtexparser is required for bib commands.\n"
            "  Install with: pip install pubmed-proxy-mcp[bib]",
            file=sys.stderr,
        )
        sys.exit(1)

    bib_dir = os.path.abspath(args.dir)

    if args.bib_command == "fetch":
        client = _make_client(args)
        crossref_bucket = _make_crossref_bucket()
        bib = BibManager(bib_dir)

        if not args.bib:
            print("Error: --bib is required for fetch", file=sys.stderr)
            sys.exit(1)

        if args.doi:
            print(f"Fetching DOI: {args.doi}...", file=sys.stderr)
            try:
                pmid = client.esearch_doi_to_pmid(args.doi)
                if pmid:
                    xml = client.efetch_citation_xml(pmid)
                    bibtex = client._xml_to_bibtex(xml, pmid)
                else:
                    bibtex = client.fetch_crossref_bibtex(args.doi, crossref_bucket)
                added = bib.add_entry(args.bib, bibtex)
                print(f"{'Added' if added else 'Already exists'}: DOI {args.doi}")
            except RuntimeError as e:
                print(f"Error: {e}", file=sys.stderr)
                sys.exit(1)
            return

        if not args.identifiers:
            print("Error: provide at least one PMID or --doi", file=sys.stderr)
            sys.exit(1)

        for pmid in args.identifiers:
            if not pmid.isdigit():
                print(f"Warning: skipping non-numeric '{pmid}'", file=sys.stderr)
                continue
            print(f"Fetching PMID: {pmid}...", file=sys.stderr)
            try:
                xml = client.efetch_citation_xml(pmid)
                bibtex = client._xml_to_bibtex(xml, pmid)
                added = bib.add_entry(args.bib, bibtex)
                print(f"  {'Added' if added else 'Already exists'}: pmid_{pmid}")
            except RuntimeError as e:
                print(f"  Error: {e}", file=sys.stderr)

    elif args.bib_command == "search":
        bib = BibManager(bib_dir)
        results = bib.search_all(args.keyword)
        if not results:
            print(f"No entries matching '{args.keyword}'")
            return
        print(f"Found {len(results)} entries matching '{args.keyword}':\n")
        for bib_name, entry in results:
            title = ""
            for field in entry.fields:
                if field.key == "title":
                    title = field.value.strip("{}")
                    break
            print(f"  [{bib_name}] @{entry.key}: {title[:80]}")

    elif args.bib_command == "list":
        bib = BibManager(bib_dir)
        if args.bib:
            files = [args.bib]
        else:
            files = bib.list_bib_files()

        if not files:
            print("No .bib files found")
            return

        for fname in files:
            library = bib.load(fname)
            if not library.entries:
                continue
            print(f"\n{fname} ({len(library.entries)} entries):")
            for entry in library.entries:
                title = ""
                year = ""
                for field in entry.fields:
                    if field.key == "title":
                        title = field.value.strip("{}")
                    elif field.key == "year":
                        year = field.value
                print(f"  @{entry.key}: {title[:70]} ({year})")

    elif args.bib_command == "show":
        import bibtexparser

        bib = BibManager(bib_dir)
        result = bib.get_entry(args.citekey)
        if result is None:
            print(f"Citekey '{args.citekey}' not found in any .bib file in {bib_dir}")
            sys.exit(1)
        bib_name, entry = result
        lib = bibtexparser.Library()
        lib.add(entry)
        print(f"# From {bib_name}")
        print(bibtexparser.write_string(lib))

    elif args.bib_command == "validate":
        bib = BibManager(bib_dir)
        md_path = args.file
        if not os.path.exists(md_path):
            print(f"Error: file not found: {md_path}", file=sys.stderr)
            sys.exit(1)

        if not args.bib:
            print("Error: --bib is required for validate", file=sys.stderr)
            sys.exit(1)

        with open(md_path) as f:
            content = f.read()

        library = bib.load(args.bib)
        existing_keys = {e.key for e in library.entries}

        citekeys = set(re.findall(r"@(pmid_\d+|doi_\S+)", content))
        raw_pmids = set(re.findall(r"PMID:(\d+)", content))

        missing = citekeys - existing_keys
        unconverted = raw_pmids - {k.replace("pmid_", "") for k in existing_keys}

        if not missing and not unconverted:
            print(f"OK: {len(citekeys)} citekeys validated, {len(raw_pmids)} raw PMIDs all in bib")
            return

        if missing:
            print(f"MISSING citekeys (not in {args.bib}):")
            for k in sorted(missing):
                print(f"  @{k}")
        if unconverted:
            print("UNCONVERTED PMIDs (still using PMID:XXXXX format):")
            for p in sorted(unconverted):
                print(f"  PMID:{p}")
        sys.exit(1)

    elif args.bib_command == "validate-all":
        bib = BibManager(bib_dir)
        scan_dir = os.path.abspath(args.scan_dir)

        if not os.path.isdir(scan_dir):
            print(f"Error: directory not found: {scan_dir}", file=sys.stderr)
            sys.exit(1)

        bib_files = bib.list_bib_files()
        bib_keys_by_file = {}
        for fname in bib_files:
            library = bib.load(fname)
            bib_keys_by_file[fname] = {e.key for e in library.entries}

        issues = []
        for fname in sorted(os.listdir(scan_dir)):
            if not fname.endswith(".md"):
                continue
            md_path = os.path.join(scan_dir, fname)
            if not os.path.isfile(md_path):
                continue

            with open(md_path) as f:
                content = f.read()

            citekeys = set(re.findall(r"@(pmid_\d+|doi_\S+)", content))
            raw_pmids = set(re.findall(r"PMID:(\d+)", content))

            if not citekeys and not raw_pmids:
                continue

            bib_name = fname[:-3] + ".bib"
            bib_keys = bib_keys_by_file.get(bib_name, set())

            missing = citekeys - bib_keys
            if missing:
                issues.append((fname, "missing_citekeys", missing))
            if raw_pmids:
                issues.append((fname, "unconverted", raw_pmids))

        if not issues:
            print(f"All evidence files validated ({len(bib_files)} bib files)")
            return

        for fname, issue_type, items in issues:
            if issue_type == "missing_citekeys":
                print(f"{fname}: {len(items)} missing citekey(s) — {', '.join(sorted(items)[:3])}")
            else:
                print(f"{fname}: {len(items)} unconverted PMID(s)")

        print(f"\nTotal: {len(issues)} issues across {len(set(i[0] for i in issues))} files")
        sys.exit(1)

    elif args.bib_command == "init":
        client = _make_client(args)
        bib = BibManager(bib_dir)
        scan_dir = os.path.abspath(args.scan_dir)

        if not os.path.isdir(scan_dir):
            print(f"Error: directory not found: {scan_dir}", file=sys.stderr)
            sys.exit(1)

        # Collect PMIDs per markdown file
        file_pmids = {}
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

        all_pmids = set()
        for pmids in file_pmids.values():
            all_pmids |= pmids

        print(f"Found {len(all_pmids)} unique PMIDs across {len(file_pmids)} files")

        if not all_pmids:
            return

        # Fetch all unique PMIDs
        pmid_bibtex = {}
        pmid_list = sorted(all_pmids)
        for pmid in pmid_list:
            print(f"  Fetching PMID: {pmid}...", file=sys.stderr)
            try:
                xml = client.efetch_citation_xml(pmid)
                pmid_bibtex[pmid] = client._xml_to_bibtex(xml, pmid)
            except RuntimeError as e:
                print(f"    Failed: PMID {pmid}: {e}", file=sys.stderr)

        print(f"Fetched {len(pmid_bibtex)}/{len(all_pmids)} PMIDs")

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

        print(f"Created/updated {created} .bib files in {bib_dir}")

    elif args.bib_command == "stats":
        bib = BibManager(bib_dir)
        bib_files = bib.list_bib_files()

        total_entries = 0
        unique_keys = set()

        for fname in bib_files:
            library = bib.load(fname)
            total_entries += len(library.entries)
            for entry in library.entries:
                unique_keys.add(entry.key)

        print("Citation Database Statistics:")
        print(f"  .bib files:       {len(bib_files)}")
        print(f"  Total entries:    {total_entries}")
        print(f"  Unique citekeys:  {len(unique_keys)}")

    else:
        print(f"Unknown bib command: {args.bib_command}", file=sys.stderr)
        sys.exit(1)


# ── Main ─────────────────────────────────────────────────────────────────────


def main():
    parser = argparse.ArgumentParser(
        prog="pubmed-proxy",
        description="PubMed proxy — lookup articles, fetch BibTeX, manage .bib files",
    )
    parser.add_argument(
        "--api-key",
        default=None,
        help="NCBI API key (default: NCBI_API_KEY env var)",
    )
    parser.add_argument(
        "--server",
        default=None,
        help="Proxy server URL for shared rate limiting (e.g. http://localhost:8765)",
    )

    subparsers = parser.add_subparsers(dest="command", help="Subcommand")

    # lookup
    p_lookup = subparsers.add_parser("lookup", help="Look up PMID metadata")
    p_lookup.add_argument("pmids", nargs="+", help="One or more PubMed IDs")
    p_lookup.add_argument(
        "--full-text",
        action="store_true",
        help="Fetch full article text (PMC only, first PMID)",
    )

    # citation
    p_citation = subparsers.add_parser(
        "citation",
        help="Fetch BibTeX citation(s) to stdout",
    )
    p_citation.add_argument("pmids", nargs="*", help="PubMed ID(s)")
    p_citation.add_argument("--doi", help="Fetch BibTeX by DOI instead")

    # doi2pmid
    p_doi = subparsers.add_parser("doi2pmid", help="Convert DOI to PMID")
    p_doi.add_argument("doi", help="Digital Object Identifier")

    # bib
    p_bib = subparsers.add_parser("bib", help="Manage .bib files")
    p_bib.add_argument(
        "--dir",
        default=".",
        help="Directory containing .bib files (default: current directory)",
    )
    bib_sub = p_bib.add_subparsers(dest="bib_command", help="Bib subcommand")

    # bib fetch
    p_bib_fetch = bib_sub.add_parser("fetch", help="Fetch citation and add to .bib file")
    p_bib_fetch.add_argument("identifiers", nargs="*", help="PMID(s)")
    p_bib_fetch.add_argument("--doi", help="Fetch by DOI instead")
    p_bib_fetch.add_argument("--bib", required=True, help="Target .bib file")

    # bib search
    p_bib_search = bib_sub.add_parser("search", help="Search across .bib files")
    p_bib_search.add_argument("keyword", help="Search keyword")

    # bib list
    p_bib_list = bib_sub.add_parser("list", help="List entries in .bib files")
    p_bib_list.add_argument("--bib", help="Specific .bib file (default: all)")

    # bib show
    p_bib_show = bib_sub.add_parser("show", help="Show full BibTeX for a citekey")
    p_bib_show.add_argument("citekey", help="Citekey (e.g., pmid_23381990)")

    # bib validate
    p_bib_validate = bib_sub.add_parser("validate", help="Validate citekeys in markdown")
    p_bib_validate.add_argument("file", help="Markdown file to validate")
    p_bib_validate.add_argument("--bib", required=True, help=".bib file to validate against")

    # bib validate-all
    p_bib_validate_all = bib_sub.add_parser("validate-all", help="Validate all evidence files")
    p_bib_validate_all.add_argument(
        "--scan-dir",
        default=".",
        help="Directory with markdown files to scan (default: current directory)",
    )

    # bib init
    p_bib_init = bib_sub.add_parser("init", help="Scan markdown for PMIDs and create .bib files")
    p_bib_init.add_argument(
        "--scan-dir",
        default=".",
        help="Directory with markdown files to scan (default: current directory)",
    )

    # bib stats
    bib_sub.add_parser("stats", help="Citation database statistics")

    # search
    p_search = subparsers.add_parser("search", help="Search PubMed articles")
    p_search.add_argument("query", help="PubMed search query")
    p_search.add_argument(
        "--max",
        type=int,
        default=20,
        help="Max results (default: 20)",
    )
    p_search.add_argument(
        "--page",
        type=int,
        default=0,
        help="Page number, 0-indexed (default: 0)",
    )
    p_search.add_argument(
        "--sort",
        default="relevance",
        choices=["relevance", "pub_date", "author", "journal"],
        help="Sort order (default: relevance)",
    )
    p_search.add_argument("--date-type", default="", help="Date field: pdat or edat")
    p_search.add_argument("--min-date", default="", help="Start date (YYYY/MM/DD or YYYY)")
    p_search.add_argument("--max-date", default="", help="End date (YYYY/MM/DD or YYYY)")
    p_search.add_argument(
        "--summaries",
        action="store_true",
        help="Include title/authors/journal for each result",
    )

    # correct
    p_correct = subparsers.add_parser(
        "correct",
        help="Correct a .bib file using NCBI/CrossRef metadata",
    )
    p_correct.add_argument("-i", "--input", required=True, help="Input .bib file")
    p_correct.add_argument(
        "-o",
        "--output",
        help="Output .bib file (default: in-place with .bak backup)",
    )

    # server
    p_server = subparsers.add_parser(
        "server",
        help="Start rate-limiting proxy server for shared rate limiting",
    )
    p_server.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Server port (default: 8765)",
    )

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(1)

    if args.command == "server":
        cmd_server(args)
    elif args.command == "lookup":
        cmd_lookup(args)
    elif args.command == "citation":
        cmd_citation(args)
    elif args.command == "doi2pmid":
        cmd_doi2pmid(args)
    elif args.command == "search":
        cmd_search(args)
    elif args.command == "correct":
        cmd_correct(args)
    elif args.command == "bib":
        if not args.bib_command:
            p_bib.print_help()
            sys.exit(1)
        cmd_bib(args)


if __name__ == "__main__":
    main()
