"""Tests for BibManager — .bib file operations (filesystem only, no network)."""

import os
import tempfile

from pubmed_proxy_mcp.bib_manager import BibManager

SAMPLE_BIBTEX = """@article{pmid_12345678,
  author = {Smith, JD and Doe, A},
  title = {{The Fur regulon in bacteria}},
  journal = {J Bacteriol},
  year = {2013},
  volume = {195},
  pmid = {12345678}
}"""

SAMPLE_BIBTEX_2 = """@article{pmid_99999999,
  author = {Jones, B},
  title = {{Another paper about iron}},
  journal = {Nature},
  year = {2020},
  pmid = {99999999}
}"""


def test_add_entry_creates_file():
    with tempfile.TemporaryDirectory() as tmpdir:
        bib = BibManager(tmpdir)
        added = bib.add_entry("test.bib", SAMPLE_BIBTEX)
        assert added is True
        assert os.path.exists(os.path.join(tmpdir, "test.bib"))


def test_add_entry_deduplicates():
    with tempfile.TemporaryDirectory() as tmpdir:
        bib = BibManager(tmpdir)
        assert bib.add_entry("test.bib", SAMPLE_BIBTEX) is True
        assert bib.add_entry("test.bib", SAMPLE_BIBTEX) is False


def test_load_missing_file():
    with tempfile.TemporaryDirectory() as tmpdir:
        bib = BibManager(tmpdir)
        library = bib.load("nonexistent.bib")
        assert len(library.entries) == 0


def test_search_all():
    with tempfile.TemporaryDirectory() as tmpdir:
        bib = BibManager(tmpdir)
        bib.add_entry("a.bib", SAMPLE_BIBTEX)
        bib.add_entry("b.bib", SAMPLE_BIBTEX_2)

        results = bib.search_all("iron")
        assert len(results) == 1
        assert results[0][0] == "b.bib"

        results = bib.search_all("Smith")
        assert len(results) == 1
        assert results[0][0] == "a.bib"


def test_search_all_no_results():
    with tempfile.TemporaryDirectory() as tmpdir:
        bib = BibManager(tmpdir)
        bib.add_entry("a.bib", SAMPLE_BIBTEX)
        results = bib.search_all("nonexistent_keyword_xyz")
        assert len(results) == 0


def test_get_entry():
    with tempfile.TemporaryDirectory() as tmpdir:
        bib = BibManager(tmpdir)
        bib.add_entry("test.bib", SAMPLE_BIBTEX)

        result = bib.get_entry("pmid_12345678")
        assert result is not None
        bib_name, entry = result
        assert bib_name == "test.bib"
        assert entry.key == "pmid_12345678"


def test_get_entry_not_found():
    with tempfile.TemporaryDirectory() as tmpdir:
        bib = BibManager(tmpdir)
        bib.add_entry("test.bib", SAMPLE_BIBTEX)
        assert bib.get_entry("nonexistent_key") is None


def test_list_bib_files():
    with tempfile.TemporaryDirectory() as tmpdir:
        bib = BibManager(tmpdir)
        bib.add_entry("b.bib", SAMPLE_BIBTEX)
        bib.add_entry("a.bib", SAMPLE_BIBTEX_2)

        files = bib.list_bib_files()
        assert files == ["a.bib", "b.bib"]


def test_list_bib_files_empty():
    with tempfile.TemporaryDirectory() as tmpdir:
        bib = BibManager(tmpdir)
        assert bib.list_bib_files() == []


def test_multiple_entries_in_one_file():
    with tempfile.TemporaryDirectory() as tmpdir:
        bib = BibManager(tmpdir)
        bib.add_entry("test.bib", SAMPLE_BIBTEX)
        bib.add_entry("test.bib", SAMPLE_BIBTEX_2)

        library = bib.load("test.bib")
        assert len(library.entries) == 2
        keys = {e.key for e in library.entries}
        assert keys == {"pmid_12345678", "pmid_99999999"}
