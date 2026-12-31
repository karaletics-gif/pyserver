"""
cookie/formatting.py – WordPress-compatible wpautop, shortcode_unautop,
and the_content / the_excerpt formatting pipeline.

Pipeline order for render_content():
  1. Filter:  the_content.pre
  2. wpautop() (unless disabled or content is empty)
  3. shortcode_unautop() (unwraps <p>[block_shortcode]</p>)
  4. KSES sanitize_html() when author lacks `unfiltered_html` (defense in depth)
  5. do_shortcode() (built-in & plugin shortcodes escape their own attributes)
  6. Filter:  the_content
"""

from __future__ import annotations

import re

from cookie.hooks import hooks
from cookie.sanitizer import sanitize_html, strip_all_tags
from cookie.shortcodes import do_shortcode, shortcodes, strip_shortcodes

_BLOCK_TAGS = (
    "address|article|aside|blockquote|caption|details|dialog|dd|div|dl|dt|"
    "fieldset|figcaption|figure|footer|form|h[1-6]|header|hgroup|hr|li|main|"
    "nav|ol|output|p|pre|section|summary|table|tbody|td|tfoot|th|thead|tr|ul|"
    "video|audio|iframe"
)
_BLOCK_START_RE = re.compile(rf"^\s*</?(?:{_BLOCK_TAGS})\b", re.IGNORECASE)
_PRE_RE = re.compile(r"(<pre\b[^>]*>.*?</pre>)", re.IGNORECASE | re.DOTALL)


def wpautop(text: str, br: bool = True) -> str:
    """
    Convert double newlines into <p>...</p> and single newlines into <br>.
    Preserves <pre> blocks and leaves existing block-level HTML unwrapped.
    """
    if not text or not text.strip():
        return ""
    norm = text.replace("\r\n", "\n").replace("\r", "\n")

    # Stash <pre>...</pre> blocks verbatim so newlines inside code stay intact.
    stash: list[str] = []

    def _stash_pre(m: re.Match[str]) -> str:
        idx = len(stash)
        stash.append(m.group(1))
        return f"\x00PRE{idx}\x00"

    norm = _PRE_RE.sub(_stash_pre, norm)

    chunks = re.split(r"\n{2,}", norm.strip())
    rendered: list[str] = []
    for chunk in chunks:
        c = chunk.strip()
        if not c:
            continue
        # Leave standalone block elements or stashed <pre> blocks unwrapped.
        if _BLOCK_START_RE.match(c) or re.fullmatch(r"\x00PRE\d+\x00", c):
            rendered.append(c)
        elif "\x00PRE" in c:
            rendered.append(c)
        else:
            if br:
                c = c.replace("\n", "<br>\n")
            rendered.append(f"<p>{c}</p>")

    out = "\n".join(rendered)
    for idx, original in enumerate(stash):
        out = out.replace(f"\x00PRE{idx}\x00", original)
    return out


def shortcode_unautop(text: str) -> str:
    """Unwrap <p>...</p> tags that enclose only a registered shortcode."""
    names = shortcodes.registered()
    if not text or not names or "[" not in text:
        return text or ""
    joined = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    pat = re.compile(
        rf"<p>\s*(\[({joined})(?=[\s\]/])[^\]]*\](?:.*?\[/\2\])?)\s*</p>",
        re.IGNORECASE | re.DOTALL,
    )
    return pat.sub(r"\1", text)


def author_allows_unfiltered(post) -> bool:
    """Return True if *post*'s author currently holds `unfiltered_html`."""
    author_id = getattr(post, "author_id", None)
    if not author_id:
        return False
    try:
        from cms.users.model import User
        from database.orm import QuerySet
        from modules.auth.permissions import can
        author = QuerySet(User).filter(id=author_id).first()
        return bool(author and can(author, "unfiltered_html"))
    except Exception:
        return False


def render_content(
    raw_content: str,
    *,
    post=None,
    autop: bool = True,
    run_shortcodes: bool = True,
    sanitize: bool = True,
    allow_unfiltered: bool | None = None,
) -> str:
    """Run the full WordPress-style content rendering pipeline and return safe HTML."""
    content = raw_content or ""
    content = hooks.apply_filters("the_content.pre", content, post)
    unfiltered = author_allows_unfiltered(post) if (allow_unfiltered is None and post is not None) else bool(allow_unfiltered)
    from blocks.registry import do_blocks, has_blocks
    if has_blocks(content):
        content = do_blocks(content, context={"allow_unfiltered": (not sanitize) or unfiltered, "post": post})
    else:
        if autop:
            content = wpautop(content)
        if run_shortcodes:
            content = shortcode_unautop(content)
        if sanitize and not unfiltered:
            content = sanitize_html(content, profile="post")
    if run_shortcodes:
        content = do_shortcode(content)
    content = hooks.apply_filters("the_content", content, post)
    return content


def render_excerpt(raw_excerpt: str, raw_body: str = "", length: int = 200) -> str:
    """Return plain-text excerpt stripped of HTML tags and registered shortcodes."""
    source = raw_excerpt if (raw_excerpt and raw_excerpt.strip()) else raw_body
    if not source:
        return ""
    plain = strip_all_tags(strip_shortcodes(source))
    plain = re.sub(r"\s+", " ", plain).strip()
    if not raw_excerpt and len(plain) > length:
        return plain[:length].rsplit(" ", 1)[0] + "…"
    return plain
