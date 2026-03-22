"""
Correct BibTeX files using authoritative NCBI/CrossRef metadata.

For each entry in a .bib file, fetches correct metadata (by DOI, PMID,
or title search), compares fields intelligently, and produces corrected output.

Requires: bibtexparser>=2.0.0b7
"""

import re
import shutil
import unicodedata

# Fields that we check and correct from authoritative source
COMPARE_FIELDS = ["author", "journal", "year", "volume", "number", "pages", "doi"]


# ── LaTeX and text normalization ─────────────────────────────────────────────


def strip_latex(s):
    """Remove LaTeX markup for comparison purposes."""
    s = re.sub(r"\\textit\{([^}]*)\}", r"\1", s)
    s = re.sub(r"\\textbf\{([^}]*)\}", r"\1", s)
    s = re.sub(r"\\['`\"~^]\{([a-zA-Z])\}", r"\1", s)
    s = re.sub(r"\\['`\"~^]([a-zA-Z])", r"\1", s)
    s = re.sub(r"[{}]", "", s)
    s = s.replace("~", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return s


# ── Author helpers ───────────────────────────────────────────────────────────

_NAME_SUFFIXES = re.compile(r"\s+(Jr|Sr|III|II|IV)\b\.?", re.IGNORECASE)


def _normalize_last_name(name):
    """Normalize a last name: strip suffixes, accents, lowercase."""
    name = _NAME_SUFFIXES.sub("", name)
    name = strip_latex(name)
    name = unicodedata.normalize("NFD", name)
    name = "".join(c for c in name if unicodedata.category(c) != "Mn")
    return name.strip().lower()


def author_last_names(author_str):
    """Extract list of normalized last names, ignoring 'others'."""
    cleaned = strip_latex(author_str).replace(" AND ", " and ")
    authors = re.split(r"\s+and\s+", cleaned, flags=re.IGNORECASE)
    last_names = []
    for a in authors:
        a = a.strip()
        if not a or a.lower() == "others":
            continue
        if "," in a:
            raw_last = a.split(",")[0].strip()
        else:
            parts = a.split()
            raw_last = parts[-1].strip() if parts else ""
        if raw_last:
            last_names.append(_normalize_last_name(raw_last))
    return last_names


def has_others(author_str):
    """Check if author string ends with 'and others'."""
    return bool(re.search(r"\band\s+others\s*$", author_str, re.IGNORECASE))


def authors_have_full_names(author_str):
    """Check if author string uses full first names (not just initials)."""
    cleaned = strip_latex(author_str)
    authors = re.split(r"\s+and\s+", cleaned, flags=re.IGNORECASE)
    for a in authors[:3]:
        a = a.strip()
        if not a or a.lower() == "others":
            continue
        if "," in a:
            given = a.split(",", 1)[1].strip()
        else:
            parts = a.split()
            given = " ".join(parts[:-1]) if len(parts) > 1 else ""
        if len(given) > 3:
            return True
    return False


# ── Page helpers ─────────────────────────────────────────────────────────────


def is_elocator(pages):
    """Check if a page value is an eLocator (e.g., e01639-23)."""
    return bool(re.match(r"^e\d+", pages.strip(), re.IGNORECASE))


def expand_pages(pages):
    """Expand PubMed-abbreviated pages like '735-47' to '735-747'.

    Does NOT touch eLocator article IDs.
    """
    if not pages:
        return ""
    p = pages.replace("--", "-").replace("\u2013", "-").strip()
    if is_elocator(p):
        return p
    m = re.match(r"^(\d+)-(\d+)$", p)
    if m:
        start, end = m.group(1), m.group(2)
        if len(end) < len(start):
            end = start[: len(start) - len(end)] + end
        return f"{start}-{end}"
    return p


def normalize_pages(pages):
    """Normalize page numbers for comparison."""
    p = expand_pages(pages)
    if is_elocator(p):
        return re.sub(r"[-]", "", p).lower()
    return p


# ── Field comparison and merging ─────────────────────────────────────────────


def fields_differ(field, old_val, new_val):
    """Compare a specific field, return True if they meaningfully differ."""
    if not old_val and not new_val:
        return False
    if not old_val or not new_val:
        return True

    if field == "author":
        old_names = author_last_names(old_val)
        new_names = author_last_names(new_val)
        if len(old_names) != len(new_names):
            return True
        return any(o != n for o, n in zip(old_names, new_names))

    if field == "pages":
        return normalize_pages(old_val) != normalize_pages(new_val)

    if field == "journal":
        old_j = strip_latex(old_val).lower()
        new_j = strip_latex(new_val).lower()
        if old_j in new_j or new_j in old_j:
            return False
        return old_j != new_j

    return strip_latex(old_val) != strip_latex(new_val)


def merge_fields(old_fields, auth_fields, citekey):
    """Merge authoritative fields into old fields. Returns (new_fields, changes).

    Rules:
    - Authors: never replace full names with initials; only flag if last names
      differ or author count changes.
    - Pages: keep existing format (LaTeX --) but fix wrong page numbers.
    - Journal: prefer longer (more complete) name.
    - Year/volume/number/doi: trust authoritative source.
    - Title: never touch (may have LaTeX formatting).
    """
    new_fields = dict(old_fields)
    changes = []

    for field in COMPARE_FIELDS:
        old_val = old_fields.get(field, "")
        auth_val = auth_fields.get(field, "")

        if not auth_val:
            continue

        if not old_val:
            if field == "pages":
                auth_val = expand_pages(auth_val)
            new_fields[field] = auth_val
            changes.append((field, "(missing)", auth_val))
            continue

        if not fields_differ(field, old_val, auth_val):
            continue

        if field == "author":
            old_names = author_last_names(old_val)
            new_names = author_last_names(auth_val)
            if old_names == new_names:
                continue

            if has_others(old_val) and len(old_names) < len(new_names):
                if old_names == new_names[: len(old_names)]:
                    new_fields[field] = auth_val
                    changes.append(
                        (
                            field,
                            f"expanded 'others' ({len(old_names)} -> {len(new_names)})",
                            auth_val[:80],
                        )
                    )
                else:
                    changes.append(
                        (
                            field,
                            f"REVIEW ({len(old_names)} named authors)",
                            f"NCBI has {len(new_names)}: {auth_val[:80]}",
                        )
                    )
            elif authors_have_full_names(old_val):
                changes.append(
                    (
                        field,
                        f"REVIEW ({len(old_names)} authors)",
                        f"NCBI has {len(new_names)}: {auth_val[:80]}",
                    )
                )
            else:
                new_fields[field] = auth_val
                changes.append((field, old_val[:60], auth_val[:60]))

        elif field == "pages":
            old_norm = normalize_pages(old_val)
            new_norm = normalize_pages(auth_val)
            if old_norm != new_norm:

                def _pages_digits(p):
                    return re.sub(r"[eE\-]", "", p)

                if _pages_digits(old_norm) == _pages_digits(new_norm):
                    continue
                if new_norm.lower() in old_norm.lower():
                    continue
                expanded = expand_pages(auth_val)
                if "--" in old_val:
                    expanded = expanded.replace("-", "--", 1)
                new_fields[field] = expanded
                changes.append((field, old_val, expanded))

        elif field == "journal":
            if len(auth_val) > len(old_val):
                new_fields[field] = auth_val
                changes.append((field, old_val, auth_val))

        else:
            new_fields[field] = auth_val
            changes.append((field, old_val, auth_val))

    if "pmid" in auth_fields and "pmid" not in old_fields:
        new_fields["pmid"] = auth_fields["pmid"]
        changes.append(("pmid", "(missing)", auth_fields["pmid"]))

    return new_fields, changes


# ── Authoritative fetch helpers ──────────────────────────────────────────────


def _bibtex_to_fields(bibtex_str):
    """Parse a BibTeX string into a fields dict using bibtexparser."""
    import bibtexparser

    lib = bibtexparser.parse_string(bibtex_str)
    if not lib.entries:
        return None
    entry = lib.entries[0]
    fields = {}
    for f in entry.fields:
        fields[f.key.lower()] = f.value
    return fields


def _fetch_auth_by_doi(doi, ncbi_client, crossref_bucket):
    """Fetch authoritative fields by DOI. Returns fields dict or None."""
    try:
        pmid = ncbi_client.esearch_doi_to_pmid(doi)
        if pmid:
            xml = ncbi_client.efetch_citation_xml(pmid)
            bibtex = ncbi_client._xml_to_bibtex(xml, pmid)
            return _bibtex_to_fields(bibtex)
        bibtex = ncbi_client.fetch_crossref_bibtex(doi, crossref_bucket)
        return _bibtex_to_fields(bibtex)
    except RuntimeError:
        return None


def _fetch_auth_by_pmid(pmid, ncbi_client):
    """Fetch authoritative fields by PMID. Returns fields dict or None."""
    try:
        xml = ncbi_client.efetch_citation_xml(pmid)
        bibtex = ncbi_client._xml_to_bibtex(xml, pmid)
        return _bibtex_to_fields(bibtex)
    except RuntimeError:
        return None


def _fetch_auth_by_title(title, ncbi_client):
    """Search PubMed by title, fetch fields. Returns (fields, pmid) or (None, None)."""
    clean = strip_latex(title)
    try:
        pmid = ncbi_client.esearch_title_to_pmid(clean)
    except RuntimeError:
        return None, None
    if not pmid:
        return None, None
    fields = _fetch_auth_by_pmid(pmid, ncbi_client)
    return fields, pmid


# ── Main correction function ─────────────────────────────────────────────────


def correct_bib_file(input_path, output_path, ncbi_client, crossref_bucket):
    """Correct a BibTeX file using authoritative metadata.

    Args:
        input_path: Path to input .bib file
        output_path: Path to output .bib file (can be same as input)
        ncbi_client: NCBIClient instance
        crossref_bucket: TokenBucket for CrossRef rate limiting

    Returns:
        dict with keys: ok, corrected, failed, skipped, total, changes
    """
    import bibtexparser

    with open(input_path, encoding="utf-8") as f:
        bib_text = f.read()

    library = bibtexparser.parse_string(bib_text)

    stats = {"ok": 0, "corrected": 0, "failed": 0, "skipped": 0}
    all_changes = []
    log_lines = []

    for entry in library.entries:
        citekey = entry.key
        entry_type = entry.type.lower()

        # Extract current fields
        old_fields = {}
        for f in entry.fields:
            old_fields[f.key.lower()] = f.value

        doi = old_fields.get("doi", "")
        existing_pmid = old_fields.get("pmid", "")
        title = old_fields.get("title", "")

        # Skip non-article types for title search (unreliable for books)
        skip_title_search = entry_type in ("incollection", "inproceedings", "inbook")

        # Try fetching authoritative data: DOI → PMID → title
        auth_fields = None
        source = ""

        if doi:
            auth_fields = _fetch_auth_by_doi(doi, ncbi_client, crossref_bucket)
            if auth_fields is not None:
                ret_doi = auth_fields.get("doi", "").lower().strip()
                inp_doi = doi.lower().strip()
                if ret_doi and ret_doi != inp_doi:
                    log_lines.append(
                        f"  {citekey}: SKIP DOI mismatch (queried {doi}, got {ret_doi})"
                    )
                    auth_fields = None
                else:
                    source = "DOI"

        if auth_fields is None and existing_pmid:
            auth_fields = _fetch_auth_by_pmid(existing_pmid, ncbi_client)
            if auth_fields is not None:
                source = f"PMID {existing_pmid}"

        if auth_fields is None and title and not skip_title_search:
            auth_fields, found_pmid = _fetch_auth_by_title(title, ncbi_client)
            if auth_fields is not None:
                # Validate author overlap before accepting title match
                old_authors = old_fields.get("author", "")
                auth_authors = auth_fields.get("author", "")
                if old_authors and auth_authors:
                    old_names = author_last_names(old_authors)
                    auth_names = author_last_names(auth_authors)
                    if old_names and not (set(old_names) & set(auth_names)):
                        log_lines.append(
                            f"  {citekey}: SKIP title search PMID {found_pmid} "
                            f"has no author overlap"
                        )
                        auth_fields = None
                if auth_fields is not None:
                    source = f"title search (PMID {found_pmid})"

        if auth_fields is None:
            if skip_title_search:
                stats["skipped"] += 1
                log_lines.append(f"  {citekey}: SKIP {entry_type}")
            else:
                stats["failed"] += 1
                detail = f"DOI {doi}" if doi else "no DOI/PMID"
                log_lines.append(f"  {citekey}: FAIL could not fetch ({detail})")
            continue

        # Global author-overlap gate
        old_authors = old_fields.get("author", "")
        auth_authors = auth_fields.get("author", "")
        if old_authors and auth_authors:
            old_names = author_last_names(old_authors)
            auth_names = author_last_names(auth_authors)
            if old_names and not (set(old_names) & set(auth_names)):
                stats["failed"] += 1
                log_lines.append(f"  {citekey}: SKIP zero author overlap via {source}")
                continue

        # Compare and merge
        new_fields, changes = merge_fields(old_fields, auth_fields, citekey)

        if not changes:
            stats["ok"] += 1
            log_lines.append(f"  {citekey}: OK via {source}")
        else:
            stats["corrected"] += 1
            change_detail = []
            for field, old, new in changes:
                change_detail.append(f"    {field}: {old} -> {new}")
            log_lines.append(f"  {citekey}: FIXED {len(changes)} field(s) via {source}")
            log_lines.extend(change_detail)
            all_changes.append((citekey, changes))

            # Apply corrections to bibtexparser entry
            for field_name, field_val in new_fields.items():
                _set_entry_field(entry, field_name, field_val)

    # Create backup if overwriting
    if str(output_path) == str(input_path):
        backup = str(input_path) + ".bak"
        shutil.copy2(input_path, backup)

    # Write output
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(bibtexparser.write_string(library))

    total = stats["ok"] + stats["corrected"] + stats["failed"] + stats["skipped"]
    return {
        "total": total,
        "ok": stats["ok"],
        "corrected": stats["corrected"],
        "failed": stats["failed"],
        "skipped": stats["skipped"],
        "total_field_corrections": sum(len(c) for _, c in all_changes),
        "entries_corrected": len(all_changes),
        "changes": all_changes,
        "log": log_lines,
    }


def _set_entry_field(entry, field_name, field_val):
    """Set a field on a bibtexparser entry, adding if missing."""
    from bibtexparser.model import Field

    for f in entry.fields:
        if f.key.lower() == field_name:
            f.value = field_val
            return
    entry.set_field(Field(field_name, field_val))
