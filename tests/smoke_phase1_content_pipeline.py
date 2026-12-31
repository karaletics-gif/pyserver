"""
tests/smoke_phase1_content_pipeline.py – End-to-end smoke tests for Phase 1.4:
Rich Content & Sanitization Pipeline (KSES HTML allowlist sanitizer, Shortcode
API, wpautop/shortcode_unautop/the_content pipeline, display_excerpt stripping,
unfiltered_html enforcement, editor toolbar, /content/preview, REST body_rendered,
and default/minimal theme rendering).

Run: python tests/smoke_phase1_content_pipeline.py
"""

from __future__ import annotations

import json
import os
import sys
from urllib.parse import urlencode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks.csrf import csrf_token_for
from cms.content.models import Post
from cms.content.service import create_page, create_post, get_post_by_slug
from cms.users.model import User
from cookie.formatting import render_content, render_excerpt, shortcode_unautop, wpautop
from cookie.hooks import hooks
from cookie.sanitizer import sanitize_for_user, sanitize_html, strip_all_tags
from cookie.shortcodes import add_shortcode, do_shortcode, has_shortcode, remove_shortcode, strip_shortcodes
from core.request import Request
from modules.auth.service import register
from modules.auth.sessions import sessions

PASS = "\033[92m✔\033[0m"
FAIL = "\033[91m✘\033[0m"
_failures: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    print(f"  {PASS if cond else FAIL}  {label}" + (f"  [{detail}]" if detail else ""))
    if not cond:
        _failures.append(label)


def section(title: str) -> None:
    print(f"\n── {title} {'─' * max(0, 60 - len(title))}")


def req(method: str, path: str, form_pairs=None, headers=None, cookie: str = "", raw_body: bytes | None = None):
    h = dict(headers or {})
    body = b""
    if raw_body is not None:
        body = raw_body
    elif form_pairs is not None:
        body = urlencode(form_pairs, doseq=True).encode()
        h.setdefault("Content-Type", "application/x-www-form-urlencoded")
    if cookie:
        h["Cookie"] = f"pysess={cookie}"
    return _app.logged.dispatch(Request(method, path, h, body))


admin = User.objects.get(email="alice@example.com")
editor = User.objects.get(email="bob@example.com")
author = register("Author CP", "author.cp@example.com", "AuthorCP-Strong-2026!", role="author", username="authorcp")
subscriber = register("Sub CP", "sub.cp@example.com", "SubCP-Strong-2026!", role="subscriber", username="subcp")

a_tok = sessions.create(user_id=admin.id, email=admin.email, role=admin.role, name=admin.name)
e_tok = sessions.create(user_id=editor.id, email=editor.email, role=editor.role, name=editor.name)
au_tok = sessions.create(user_id=author.id, email=author.email, role=author.role, name=author.name)
sub_tok = sessions.create(user_id=subscriber.id, email=subscriber.email, role=subscriber.role, name=subscriber.name)

au_csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={au_tok}"}))
e_csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={e_tok}"}))

# ── 1. KSES HTML Sanitizer ────────────────────────────────────────────────────
section("1. KSES HTML sanitizer")
dirty = (
    '<p>Hello <b>world</b></p>'
    '<script>alert("xss")</script>'
    '<style>body{display:none}</style>'
    '<iframe src="https://evil.test">frame text</iframe>'
    '<svg onload="alert(1)"><script>bad()</script></svg>'
    '<img src="https://example.com/a.png" onerror="alert(2)" alt="pic">'
    '<a href="java&#x09;script:alert(3)" onclick="bad()">badlink</a>'
    '<a href="https://example.com" target="_blank">ext</a>'
    '<a href="//evil.example/x">proto-rel</a>'
    '<font color="red">kept text</font>'
    '<!-- secret comment -->'
)
clean = sanitize_html(dirty)
check("keeps safe tags & attributes", "<p>Hello <b>world</b></p>" in clean and 'alt="pic"' in clean, clean)
check("drops script/style/iframe/svg & inner contents",
      all(x not in clean for x in ("<script", "alert(", "<style", "display:none", "<iframe", "frame text", "<svg")))
check("strips event handlers onerror/onclick", "onerror" not in clean and "onclick" not in clean)
check("blocks obfuscated javascript: & protocol-relative URLs",
      "javascript" not in clean.lower() and "//evil.example" not in clean)
check("adds rel=noopener noreferrer on target=_blank",
      'rel="noopener noreferrer"' in clean and 'target="_blank"' in clean)
check("unwraps harmless disallowed tag keeping text", "<font" not in clean and "kept text" in clean)
check("strips HTML comments", "secret comment" not in clean)

c_clean = sanitize_html('<h2>Title</h2><img src="/x.png"><p><strong>ok</strong> <code>x</code></p>', profile="comment")
check("comment profile blocks h2/img, keeps strong/code",
      "<h2" not in c_clean and "<img" not in c_clean and "<strong>ok</strong>" in c_clean and "<code>x</code>" in c_clean)

check("strip_all_tags drops markup & script body",
      strip_all_tags("<p>Hi <b>there</b><script>boom()</script></p>") == "Hi there")

check("sanitize_for_user keeps raw HTML for admin/editor",
      '<script>' in sanitize_for_user('<script>x()</script>', admin)
      and '<iframe' in sanitize_for_user('<iframe src="https://ok"></iframe>', editor))
check("sanitize_for_user strips script/iframe for author",
      '<script' not in sanitize_for_user('<script>x()</script><p>ok</p>', author)
      and '<iframe' not in sanitize_for_user('<iframe src="https://ok"></iframe><p>ok</p>', author))

def _allow_mark_data(tags, profile):
    tags.setdefault("mark", set()).add("data-hl")
    return tags
hooks.add_filter("kses.allowed_tags", _allow_mark_data)
try:
    check("kses.allowed_tags filter extends allowlist",
          'data-hl="1"' in sanitize_html('<mark data-hl="1">hi</mark>'))
finally:
    hooks.remove_filter("kses.allowed_tags", _allow_mark_data)

# ── 2. Shortcode API ──────────────────────────────────────────────────────────
section("2. Shortcode API & built-in shortcodes")
att = Post.objects.create(
    title="Gallery Pic", slug="gallery-pic", body="", content_type="attachment",
    author_id=admin.id, status="inherit", guid="/py-content/uploads/pic.png",
)
sc_in = (
    '[note type="tip"]Remember [button url="/docs" style="secondary"]Docs[/button][/note] '
    '[quote author="Ada" cite="https://example.com"]Math is poetry.[/quote] '
    '[button url="javascript:alert(1)"]Bad[/button] '
    '[caption align="center" width="320" text="Nice"]<img src="/a.png" alt="a">[/caption] '
    f'[gallery ids="{att.id}" columns="2"] '
    '[[note]] '
    '<pre>[note type="danger"]stay literal[/note]</pre>'
)
sc_out = do_shortcode(sc_in)
check("nested [button] inside [note] rendered",
      '<div class="py-note py-note-tip">' in sc_out and 'class="py-btn py-btn-secondary"' in sc_out, sc_out)
check("[quote] renders author & cite",
      '<blockquote class="py-quote" cite="https://example.com">' in sc_out and "— Ada" in sc_out)
check("[button] rejects javascript: URL", 'href="#"' in sc_out and "javascript:" not in sc_out.lower())
check("[caption] renders figure & figcaption",
      '<figure class="wp-caption aligncenter" data-width="320">' in sc_out and "<figcaption>Nice</figcaption>" in sc_out)
check("[gallery] resolves attachment URL",
      'py-gallery-cols-2' in sc_out and '/py-content/uploads/pic.png' in sc_out)
check("escaped [[note]] becomes literal [note]", "[note]" in sc_out)
check("<pre> protects shortcode from expansion", '<pre>[note type="danger"]stay literal[/note]</pre>' in sc_out)
check("has_shortcode detects registered tag & ignores escaped",
      has_shortcode("hi [note]x[/note]", "note") and not has_shortcode("hi [[note]]", "note"))
check("strip_shortcodes keeps inner text",
      strip_shortcodes('[note]Hello[/note] world') == "Hello world")

p_pub = create_post("SC Published", "Body", admin.id, status="published")
p_drf = create_post("SC Draft", "Secret", admin.id, status="draft")
pl_out = do_shortcode('[posts_list limit="10"]')
check("[posts_list] lists published posts only",
      "SC Published" in pl_out and "SC Draft" not in pl_out)

add_shortcode("badge", lambda atts, content, _tag: f'<span class="b-{atts.get("c", "x")}">{content}</span>')
try:
    check("custom add_shortcode works",
          do_shortcode('[badge c=red]HOT[/badge]') == '<span class="b-red">HOT</span>')
finally:
    remove_shortcode("badge")

# ── 3. wpautop, shortcode_unautop & the_content pipeline ──────────────────────
section("3. wpautop, shortcode_unautop & the_content pipeline")
wp_in = "Para one\nline two\n\nPara two\n\n<div>Keep block</div>\n\n<pre>a\n\nb</pre>"
wp_out = wpautop(wp_in)
check("wpautop wraps paragraphs & inserts <br>", "<p>Para one<br>\nline two</p>" in wp_out and "<p>Para two</p>" in wp_out)
check("wpautop leaves <div> and <pre> intact", "\n<div>Keep block</div>\n" in wp_out and "<pre>a\n\nb</pre>" in wp_out)
check("shortcode_unautop unwraps standalone shortcode only",
      shortcode_unautop("<p>[note]hi[/note]</p>\n<p>[note]a[/note] text [button]b[/button]</p>")
      == "[note]hi[/note]\n<p>[note]a[/note] text [button]b[/button]</p>")

def _tc_filter(html, post):
    return html + "<!--filtered-->"
hooks.add_filter("the_content", _tc_filter)
try:
    check("the_content filter executes", "<!--filtered-->" in render_content("Hello", post=p_pub))
finally:
    hooks.remove_filter("the_content", _tc_filter)

check("render_excerpt strips HTML & shortcodes",
      render_excerpt("", '<p>Intro <strong>bold</strong> [note]callout[/note]</p>') == "Intro bold callout")

# ── 4. Web, Admin & API Integration ───────────────────────────────────────────
section("4. Web, admin, API & theme integration")
r_au_new = req("POST", "/posts/new", form_pairs=[
    ("title", "Author Rich Post"),
    ("body", 'Intro line\n\n<script>alert(9)</script><p>Safe <em>text</em></p><img src="/x.png" onerror="bad()">\n\n[note type="tip"]Tip body[/note]'),
    ("status", "published"), ("action", "publish"), ("_csrf", au_csrf),
], cookie=au_tok)
# Authors can publish their own posts
au_slug = r_au_new.headers.get("Location", "").split("/posts/")[1].split("/edit")[0]
au_post = get_post_by_slug(au_slug)
check("author POST /posts/new sanitizes script/onerror on save",
      "<script" not in au_post.body and "onerror" not in au_post.body and "<em>text</em>" in au_post.body)

r_au_view = req("GET", f"/posts/{au_slug}")
check("single post renders real HTML & shortcode output (not escaped)",
      r_au_view.status == 200
      and '<p>Intro line</p>' in r_au_view.body
      and '<em>text</em>' in r_au_view.body
      and '<div class="py-note py-note-tip">Tip body</div>' in r_au_view.body
      and "&lt;p&gt;Safe" not in r_au_view.body)

# Direct DB bypass by author still gets sanitized at render time
p_bypass = create_post("Bypass XSS", '<p>Visible</p><script>steal()</script>', author.id, status="published")
r_bypass = req("GET", f"/posts/{p_bypass.slug}")
check("render-time KSES blocks author <script> even if DB bypassed",
      r_bypass.status == 200 and "<script" not in r_bypass.body and "steal()" not in r_bypass.body and "<p>Visible</p>" in r_bypass.body)

# Editor/admin keeps iframe via unfiltered_html
r_ed_new = req("POST", "/posts/new", form_pairs=[
    ("title", "Editor Embed"),
    ("body", '<iframe src="https://example.com/embed"></iframe><p>OK</p>'),
    ("action", "publish"), ("_csrf", e_csrf),
], cookie=e_tok)
ed_slug = r_ed_new.headers.get("Location", "").split("/posts/")[1].split("/edit")[0]
check("editor preserves iframe via unfiltered_html",
      '<iframe src="https://example.com/embed"></iframe>' in get_post_by_slug(ed_slug).body
      and '<iframe src="https://example.com/embed"></iframe>' in req("GET", f"/posts/{ed_slug}").body)

# Page rendering through pipeline
pg_sc = create_page("Rich Page", 'Line one\n\n[button url="/posts"]All Posts[/button]', admin.id, status="published")
r_pg = req("GET", f"/pages/{pg_sc.slug}")
check("CMS page renders wpautop & shortcode",
      r_pg.status == 200 and '<p>Line one</p>' in r_pg.body and 'class="py-btn py-btn-primary"' in r_pg.body)

# REST API sanitizes on save & exposes body_rendered
r_api_c = req("POST", "/api/posts",
              headers={"X-Session-Token": au_tok, "Content-Type": "application/json"},
              raw_body=json.dumps({
                  "title": "API Rich",
                  "body": '<script>evil()</script>Hello\n\n[note]API note[/note]',
                  "status": "published",
              }).encode())
api_d = json.loads(r_api_c.body)["data"]
check("API sanitizes author body & returns body_rendered",
      r_api_c.status == 201
      and "<script" not in api_d["body"]
      and '<div class="py-note py-note-info">API note</div>' in api_d["body_rendered"])

# Preview endpoint auth & sanitization
check("anon POST /content/preview -> 302", req("POST", "/content/preview", raw_body=b'{}', headers={"Content-Type": "application/json"}).status == 302)
check("subscriber POST /content/preview -> 403", req("POST", "/content/preview", headers={"X-Session-Token": sub_tok, "Content-Type": "application/json"}, raw_body=b'{"body":"hi"}').status == 403)
r_pv_au = req("POST", "/content/preview",
              headers={"X-Session-Token": au_tok, "Content-Type": "application/json"},
              raw_body=json.dumps({"body": '<script>x()</script>[note]Hi[/note]'}).encode())
pv_au_html = json.loads(r_pv_au.body)["html"]
check("author /content/preview sanitizes & expands shortcode",
      r_pv_au.status == 200 and "<script" not in pv_au_html and "py-note-info" in pv_au_html)
r_pv_ad = req("POST", "/content/preview",
              headers={"X-Session-Token": a_tok, "Content-Type": "application/json"},
              raw_body=json.dumps({"body": '<iframe src="https://example.com"></iframe>'}).encode())
check("admin /content/preview honors unfiltered_html",
      r_pv_ad.status == 200 and "<iframe" in json.loads(r_pv_ad.body)["html"])

# Editor toolbar presence across default, minimal & admin editors
check("default editor includes formatting toolbar & preview",
      "py-editor-toolbar" in req("GET", "/posts/new", cookie=e_tok).body
      and "py-preview-toggle" in req("GET", "/posts/new", cookie=e_tok).body)
check("admin page editor includes formatting toolbar & preview",
      "py-editor-toolbar" in req("GET", "/py-admin/post-new.py?post_type=page", cookie=e_tok).body)

_app.loader.switch("minimal")
try:
    r_min_view = req("GET", f"/posts/{au_slug}")
    r_min_edit = req("GET", "/posts/new", cookie=e_tok)
    check("minimal theme renders entry-content & shortcodes",
          r_min_view.status == 200 and 'class="entry-content"' in r_min_view.body
          and '<div class="py-note py-note-tip">Tip body</div>' in r_min_view.body)
    check("minimal theme editor includes formatting toolbar",
          r_min_edit.status == 200 and "py-editor-toolbar" in r_min_edit.body)
finally:
    _app.loader.switch("default")

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 1.4 smoke checks passed.\033[0m\n")
