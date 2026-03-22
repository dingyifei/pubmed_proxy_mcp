"""Tests for bib_correct — field comparison and merging helpers (no network)."""

from pubmed_proxy_mcp.bib_correct import (
    author_last_names,
    authors_have_full_names,
    expand_pages,
    fields_differ,
    has_others,
    is_elocator,
    merge_fields,
    normalize_pages,
    strip_latex,
)

# ── strip_latex ──────────────────────────────────────────────────────────────


def test_strip_latex_basic():
    assert strip_latex("{Hello World}") == "Hello World"


def test_strip_latex_accents():
    assert strip_latex(r"Gonz\'{a}lez") == "Gonzalez"
    assert strip_latex(r"M\"{u}ller") == "Muller"


def test_strip_latex_commands():
    assert strip_latex(r"\textit{E. coli}") == "E. coli"
    assert strip_latex(r"\textbf{bold}") == "bold"


def test_strip_latex_tilde():
    assert strip_latex("A~B~C") == "A B C"


# ── author_last_names ────────────────────────────────────────────────────────


def test_author_last_names_comma():
    result = author_last_names("Smith, JD and Doe, A")
    assert result == ["smith", "doe"]


def test_author_last_names_space():
    result = author_last_names("John Smith and Anna Doe")
    assert result == ["smith", "doe"]


def test_author_last_names_ignores_others():
    result = author_last_names("Smith, JD and others")
    assert result == ["smith"]


def test_author_last_names_suffix():
    result = author_last_names("Smith Jr, JD")
    assert result == ["smith"]


def test_author_last_names_accents():
    result = author_last_names(r"Gonz\'{a}lez, R")
    assert result == ["gonzalez"]


# ── has_others ───────────────────────────────────────────────────────────────


def test_has_others_true():
    assert has_others("Smith, JD and others") is True


def test_has_others_false():
    assert has_others("Smith, JD and Doe, A") is False


# ── authors_have_full_names ──────────────────────────────────────────────────


def test_full_names_initials():
    assert authors_have_full_names("Smith, JD and Doe, A") is False


def test_full_names_full():
    assert authors_have_full_names("Smith, John David and Doe, Anna") is True


# ── page helpers ─────────────────────────────────────────────────────────────


def test_is_elocator():
    assert is_elocator("e01639-23") is True
    assert is_elocator("e1012546") is True
    assert is_elocator("735-747") is False


def test_expand_pages_abbreviated():
    assert expand_pages("735-47") == "735-747"
    assert expand_pages("1200-10") == "1200-1210"


def test_expand_pages_full():
    assert expand_pages("735-747") == "735-747"


def test_expand_pages_elocator():
    assert expand_pages("e01639-23") == "e01639-23"


def test_expand_pages_endash():
    assert expand_pages("735--747") == "735-747"


def test_expand_pages_empty():
    assert expand_pages("") == ""


def test_normalize_pages_elocator():
    assert normalize_pages("e01639-23") == "e0163923"


# ── fields_differ ────────────────────────────────────────────────────────────


def test_fields_differ_same():
    assert fields_differ("year", "2013", "2013") is False


def test_fields_differ_different():
    assert fields_differ("year", "2013", "2014") is True


def test_fields_differ_empty():
    assert fields_differ("year", "", "") is False
    assert fields_differ("year", "2013", "") is True
    assert fields_differ("year", "", "2013") is True


def test_fields_differ_author_same_lastnames():
    assert (
        fields_differ(
            "author",
            "Smith, JD and Doe, A",
            "Smith, John David and Doe, Anna",
        )
        is False
    )


def test_fields_differ_author_different():
    assert (
        fields_differ(
            "author",
            "Smith, JD and Doe, A",
            "Jones, B and Lee, C",
        )
        is True
    )


def test_fields_differ_pages_abbreviated():
    assert fields_differ("pages", "735--747", "735-47") is False


def test_fields_differ_journal_substring():
    # "J. Biol. Chem." contains "J. Biol. Chem." as substring of full name
    assert fields_differ("journal", "Nat Commun", "Nat Commun") is False
    # Full name contains abbreviated as substring
    assert fields_differ("journal", "Nature", "Nature Communications") is False


def test_fields_differ_journal_different():
    assert fields_differ("journal", "Nature", "Science") is True


# ── merge_fields ─────────────────────────────────────────────────────────────


def test_merge_adds_missing_field():
    old = {"title": "Test", "author": "Smith, JD"}
    auth = {"author": "Smith, JD", "doi": "10.1234/test"}
    new_fields, changes = merge_fields(old, auth, "test_key")
    assert new_fields["doi"] == "10.1234/test"
    assert len(changes) == 1
    assert changes[0][0] == "doi"


def test_merge_no_changes_when_same():
    old = {"author": "Smith, JD", "year": "2013", "journal": "Nature"}
    auth = {"author": "Smith, John David", "year": "2013", "journal": "Nature"}
    _, changes = merge_fields(old, auth, "test_key")
    assert len(changes) == 0


def test_merge_corrects_year():
    old = {"author": "Smith, JD", "year": "2012"}
    auth = {"author": "Smith, JD", "year": "2013"}
    new_fields, changes = merge_fields(old, auth, "test_key")
    assert new_fields["year"] == "2013"
    assert any(c[0] == "year" for c in changes)


def test_merge_prefers_longer_journal():
    old = {"journal": "J Biol Chem"}
    auth = {"journal": "The Journal of Biological Chemistry"}
    new_fields, changes = merge_fields(old, auth, "test_key")
    assert new_fields["journal"] == "The Journal of Biological Chemistry"


def test_merge_keeps_shorter_journal():
    old = {"journal": "The Journal of Biological Chemistry"}
    auth = {"journal": "J Biol Chem"}
    _, changes = merge_fields(old, auth, "test_key")
    assert not any(c[0] == "journal" for c in changes)


def test_merge_adds_pmid():
    old = {"title": "Test"}
    auth = {"pmid": "12345678"}
    new_fields, changes = merge_fields(old, auth, "test_key")
    assert new_fields["pmid"] == "12345678"


def test_merge_preserves_full_author_names():
    old = {"author": "Smith, John David and Doe, Anna"}
    auth = {"author": "Jones, B and Lee, C"}
    _, changes = merge_fields(old, auth, "test_key")
    # Should flag for review, not auto-replace
    assert any("REVIEW" in str(c[1]) for c in changes)


def test_merge_expands_others():
    old = {"author": "Smith, JD and others"}
    auth = {"author": "Smith, JD and Doe, A and Lee, C"}
    new_fields, changes = merge_fields(old, auth, "test_key")
    assert new_fields["author"] == "Smith, JD and Doe, A and Lee, C"
