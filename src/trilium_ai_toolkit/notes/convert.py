"""Markdown -> the HTML Trilium's text notes use. [[Note Title]] becomes a link to that note."""
import re
from html import escape

from markdown_it import MarkdownIt

UNSUPPORTED = [(r"!\[\[", "embed"), (r"^> \[!", "callout"),
               (r"\[\^[^\]]+\]", "footnote"), (r"(?<!!)\[\[[^\]]*[|#][^\]]*\]\]", "link with an alias or heading")]


def _note_link(state, silent):
    m = re.compile(r"\[\[([^\]\n]+)\]\]").match(state.src, state.pos)
    if not m:
        return False
    if not silent:
        state.push("note_link", "", 0).content = m[1]
    state.pos = m.end()
    return True


def _parser():
    md = MarkdownIt("commonmark", {"breaks": True, "linkify": True, "html": False}).enable(["table", "strikethrough", "linkify"])
    md.inline.ruler.before("link", "note_link", _note_link)

    def link(self, tokens, i, options, env):
        note_id, title = env["resolve"](tokens[i].content)
        env["links"].append(note_id)
        return f'<a class="reference-link" href="#root/{note_id}">{escape(title)}</a>'

    md.add_render_rule("note_link", link)
    md.add_render_rule("fence", lambda self, t, i, o, e: f'<pre><code class="language-text-plain">{escape(t[i].content, quote=False).rstrip()}</code></pre>\n')
    md.add_render_rule("table_open", lambda self, t, i, o, e: '<figure class="table"><table>')
    md.add_render_rule("table_close", lambda self, t, i, o, e: "</table></figure>\n")
    return md


MD = _parser()
TASKS = re.compile(r"<ul>\n(?:<li>\[[ xX]\] [^\n]*</li>\n)+</ul>")


def _task_list(m):
    items = re.findall(r"<li>\[([ xX])\] ([^\n]*)</li>", m[0])
    return '<ul class="todo-list">' + "".join(
        f'<li><label class="todo-list__label"><input type="checkbox"{" checked=" + chr(34) + "checked" + chr(34) if x != " " else ""} disabled="disabled">'
        f'<span class="todo-list__label__description">{text}</span></label></li>' for x, text in items) + "</ul>"


def to_html(markdown, resolve):
    """resolve(name) -> (noteId, title). Returns the HTML and the note IDs it links to."""
    prose = re.sub(r"^(```|~~~).*?^\1", "", markdown, flags=re.S | re.M)
    for pattern, what in UNSUPPORTED:
        if re.search(pattern, prose, re.M):
            raise ValueError(f"unsupported Markdown: {what}")
    env = {"resolve": resolve, "links": []}
    html = TASKS.sub(_task_list, MD.render(markdown, env)).strip()
    if re.search(r"<li>(<p>)?\[[ xX]\] ", html):
        raise ValueError("unsupported Markdown: a task list that is nested, spaced out or mixed with other items")
    return html, env["links"]
