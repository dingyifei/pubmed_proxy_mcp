"""Tests for CLI argument parsing and formatters (no network calls)."""

from pubmed_proxy_mcp.cli import format_fulltext, format_metadata


def test_format_metadata_valid():
    result = {
        "pmid": "12345",
        "valid": True,
        "title": "A Great Paper",
        "authors": ["Smith, JD", "Doe, A"],
        "journal": "Nature",
        "year": "2023",
        "doi": "10.1234/test",
        "abstract": "This is the abstract.",
    }
    output = format_metadata(result)
    assert "PMID: 12345" in output
    assert "Valid: Yes" in output
    assert "A Great Paper" in output
    assert "Smith, JD" in output
    assert "Nature (2023)" in output
    assert "10.1234/test" in output
    assert "This is the abstract." in output


def test_format_metadata_invalid():
    result = {"pmid": "99999", "valid": False, "error": "PMID not found"}
    output = format_metadata(result)
    assert "Valid: No" in output
    assert "PMID not found" in output


def test_format_metadata_many_authors():
    result = {
        "pmid": "12345",
        "valid": True,
        "title": "Test",
        "authors": ["A", "B", "C", "D", "E", "F", "G"],
        "journal": "",
        "year": "",
        "doi": "",
        "abstract": "",
    }
    output = format_metadata(result)
    assert "+2 more" in output


def test_format_fulltext_valid():
    result = {
        "pmid": "12345",
        "valid": True,
        "pmcid": "PMC9999",
        "full_text": "The full text content here.",
        "error": None,
    }
    output = format_fulltext(result)
    assert "PMID: 12345 (Full Text)" in output
    assert "PMC9999" in output
    assert "The full text content here." in output


def test_format_fulltext_not_available():
    result = {
        "pmid": "12345",
        "valid": True,
        "error": "Full text not available in PMC",
    }
    output = format_fulltext(result)
    assert "Full text not available" in output


def test_format_fulltext_invalid():
    result = {"pmid": "99999", "valid": False, "error": "PMID not found"}
    output = format_fulltext(result)
    assert "Valid: No" in output
