"""Tests for ncbi_client — XML parsing and helpers (no network calls)."""

from pubmed_proxy_mcp.ncbi_client import NCBIClient, TokenBucket


def _make_client():
    bucket = TokenBucket(rate=10.0, capacity=10)
    return NCBIClient("fake-key", bucket)


# ── TokenBucket ──────────────────────────────────────────────────────────────


def test_token_bucket_acquire():
    bucket = TokenBucket(rate=100.0, capacity=5)
    # Should be able to acquire 5 tokens immediately (full capacity)
    for _ in range(5):
        bucket.acquire()
    assert bucket.tokens < 1.0


# ── Abstract parsing ─────────────────────────────────────────────────────────


def test_parse_abstract_basic():
    client = _make_client()
    xml = """<?xml version="1.0"?>
    <PubmedArticleSet>
      <PubmedArticle>
        <MedlineCitation>
          <Article>
            <Abstract>
              <AbstractText>This is the abstract text.</AbstractText>
            </Abstract>
          </Article>
        </MedlineCitation>
      </PubmedArticle>
    </PubmedArticleSet>"""
    assert client._parse_abstract(xml) == "This is the abstract text."


def test_parse_abstract_with_labels():
    client = _make_client()
    xml = """<?xml version="1.0"?>
    <PubmedArticleSet>
      <PubmedArticle>
        <MedlineCitation>
          <Article>
            <Abstract>
              <AbstractText Label="BACKGROUND">Some background.</AbstractText>
              <AbstractText Label="RESULTS">Some results.</AbstractText>
            </Abstract>
          </Article>
        </MedlineCitation>
      </PubmedArticle>
    </PubmedArticleSet>"""
    result = client._parse_abstract(xml)
    assert "BACKGROUND: Some background." in result
    assert "RESULTS: Some results." in result


def test_parse_abstract_missing():
    client = _make_client()
    xml = """<?xml version="1.0"?>
    <PubmedArticleSet>
      <PubmedArticle>
        <MedlineCitation>
          <Article></Article>
        </MedlineCitation>
      </PubmedArticle>
    </PubmedArticleSet>"""
    assert client._parse_abstract(xml) == ""


def test_parse_abstract_invalid_xml():
    client = _make_client()
    assert client._parse_abstract("not xml at all") == ""


# ── BibTeX generation ────────────────────────────────────────────────────────


SAMPLE_PUBMED_XML = """<?xml version="1.0"?>
<PubmedArticleSet>
  <PubmedArticle>
    <MedlineCitation>
      <Article>
        <Journal>
          <ISOAbbreviation>J Bacteriol</ISOAbbreviation>
          <JournalIssue>
            <Volume>195</Volume>
            <Issue>14</Issue>
            <PubDate><Year>2013</Year></PubDate>
          </JournalIssue>
        </Journal>
        <ArticleTitle>The Fur regulon in bacteria.</ArticleTitle>
        <Pagination><MedlinePgn>3159-3170</MedlinePgn></Pagination>
        <AuthorList>
          <Author><LastName>Smith</LastName><Initials>JD</Initials></Author>
          <Author><LastName>Doe</LastName><Initials>A</Initials></Author>
        </AuthorList>
      </Article>
    </MedlineCitation>
    <PubmedData>
      <ArticleIdList>
        <ArticleId IdType="doi">10.1128/JB.00001-13</ArticleId>
      </ArticleIdList>
    </PubmedData>
  </PubmedArticle>
</PubmedArticleSet>"""


def test_xml_to_bibtex():
    client = _make_client()
    bibtex = client._xml_to_bibtex(SAMPLE_PUBMED_XML, "12345678")
    assert "@article{pmid_12345678," in bibtex
    assert "Smith, JD and Doe, A" in bibtex
    assert "The Fur regulon in bacteria." in bibtex
    assert "J Bacteriol" in bibtex
    assert "2013" in bibtex
    assert "195" in bibtex
    assert "14" in bibtex
    assert "3159-3170" in bibtex
    assert "10.1128/JB.00001-13" in bibtex
    assert "pmid = {12345678}" in bibtex


def test_xml_to_bibtex_no_article():
    client = _make_client()
    xml = """<?xml version="1.0"?>
    <PubmedArticleSet><PubmedArticle><MedlineCitation></MedlineCitation></PubmedArticle></PubmedArticleSet>"""
    try:
        client._xml_to_bibtex(xml, "99999")
        assert False, "Expected RuntimeError"
    except RuntimeError as e:
        assert "No article data" in str(e)


def test_xml_to_bibtex_invalid_xml():
    client = _make_client()
    try:
        client._xml_to_bibtex("not xml", "99999")
        assert False, "Expected RuntimeError"
    except RuntimeError as e:
        assert "Failed to parse" in str(e)


# ── Fulltext parsing ─────────────────────────────────────────────────────────


def test_parse_fulltext():
    client = _make_client()
    xml = """<?xml version="1.0"?>
    <article>
      <body>
        <sec><title>Introduction</title><p>First paragraph.</p></sec>
        <sec><title>Results</title><p>Some results here.</p></sec>
      </body>
    </article>"""
    result = client._parse_fulltext(xml)
    assert "Introduction" in result
    assert "First paragraph." in result
    assert "Results" in result


def test_parse_fulltext_invalid_xml():
    client = _make_client()
    result = client._parse_fulltext("not xml <")
    assert result == "not xml <"
