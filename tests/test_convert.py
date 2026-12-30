"""Markdown to the HTML Trilium stores."""
import pytest

pytest.importorskip("markdown_it")
pytest.importorskip("linkify_it")
from trilium_ai_toolkit.notes import convert  # noqa: E402

NOTES = {"Soup": ("abc", "Soup & Bread")}


def html(text):
    return convert.to_html(text, NOTES.__getitem__)


def test_links():
    out, links = html("See [[Soup]].")
    assert out == '<p>See <a class="reference-link" href="#root/abc">Soup &amp; Bread</a>.</p>' and links == ["abc"]
    assert html("`[[Soup]]`")[1] == [] and html("```\n[[Soup]]\n```")[1] == []


def test_blocks():
    assert '<figure class="table"><table>' in html("| a |\n|---|\n| 1 |")[0]
    assert html("```\na < b & c\n```")[0] == '<pre><code class="language-text-plain">a &lt; b & c</code></pre>'.replace("& c", "&amp; c")
    assert html("one\ntwo")[0].count("<br") == 1
    assert "&lt;b&gt;" in html("<b>raw</b>")[0]
    assert html("- [ ] a\n- [x] b")[0].count("todo-list__label__description") == 2


@pytest.mark.parametrize("text", ["![[pic]]", "> [!note]", "a[^1]", "[[Soup|x]]", "[[Soup#x]]", "- [ ] outer\n  - [ ] inner", "- [ ] a\n- b"])
def test_unsupported_markdown_is_refused(text):
    with pytest.raises(ValueError):
        html(text)
