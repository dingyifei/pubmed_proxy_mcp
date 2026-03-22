"""
BibTeX file manager using bibtexparser v2.

Manages per-iModulon .bib files: add entries (deduped), search across files,
list entries, and look up by citekey.

Requires: bibtexparser>=2.0.0 (optional dependency, install with pip install pubmed-proxy-mcp[bib])
"""

import os


class BibManager:
    """Manages .bib files in a directory using bibtexparser v2."""

    def __init__(self, citations_dir):
        self.citations_dir = citations_dir
        os.makedirs(citations_dir, exist_ok=True)

    def _resolve_path(self, bib_name):
        """Resolve bib file path. Bare name -> citations_dir/name."""
        if "/" in bib_name or os.sep in bib_name:
            return os.path.abspath(bib_name)
        return os.path.join(self.citations_dir, bib_name)

    def load(self, bib_name):
        """Parse .bib file. Returns empty Library if missing."""
        import bibtexparser

        path = self._resolve_path(bib_name)
        if not os.path.exists(path):
            return bibtexparser.Library()
        with open(path) as f:
            return bibtexparser.parse_string(f.read())

    def save(self, bib_name, library):
        """Write .bib file."""
        import bibtexparser

        path = self._resolve_path(bib_name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(bibtexparser.write_string(library))

    def add_entry(self, bib_name, bibtex_str):
        """Add a BibTeX entry to a .bib file. Skip duplicates. Returns True if added."""
        import bibtexparser

        library = self.load(bib_name)
        new_lib = bibtexparser.parse_string(bibtex_str)
        added = False
        existing_keys = {e.key for e in library.entries}
        for entry in new_lib.entries:
            if entry.key not in existing_keys:
                library.add(entry)
                existing_keys.add(entry.key)
                added = True
        if added:
            self.save(bib_name, library)
        return added

    def search_all(self, keyword):
        """Search all .bib files for keyword in any field. Returns [(bib_name, entry)]."""
        results = []
        keyword_lower = keyword.lower()
        for fname in os.listdir(self.citations_dir):
            if not fname.endswith(".bib"):
                continue
            library = self.load(fname)
            for entry in library.entries:
                entry_text = entry.key.lower()
                for field in entry.fields:
                    entry_text += " " + str(field.value).lower()
                if keyword_lower in entry_text:
                    results.append((fname, entry))
        return results

    def get_entry(self, citekey):
        """Find entry by citekey across all .bib files. Returns (bib_name, entry) or None."""
        for fname in os.listdir(self.citations_dir):
            if not fname.endswith(".bib"):
                continue
            library = self.load(fname)
            for entry in library.entries:
                if entry.key == citekey:
                    return (fname, entry)
        return None

    def list_bib_files(self):
        """Return sorted list of .bib filenames."""
        if not os.path.exists(self.citations_dir):
            return []
        return sorted(f for f in os.listdir(self.citations_dir) if f.endswith(".bib"))
