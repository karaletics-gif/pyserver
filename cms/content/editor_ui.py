"""
cms/content/editor_ui.py – Shared Editorial Notes panel and client-side
autosave timer / restore banner for post and page editors.

Zero external JS dependencies; server-renders existing notes safely (escaped)
and embeds safe JSON payloads (`</` escaped) for client-side restore/updates.
"""

from __future__ import annotations

import html as html_lib
import json
from typing import Any

from blocks.notes import list_notes


def _safe_json(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":")).replace("</", "<\\/")


def autosave_differs(post, snap) -> bool:
    """Return True when autosave snapshot *snap* differs from saved *post*."""
    if post is None or snap is None:
        return False
    return (
        (snap.title or "") != (post.title or "")
        or (snap.body or "") != (post.body or "")
        or (snap.excerpt or "") != (post.excerpt or "")
    )


def render_autosave_ui(post, snap, csrf_token: str, *, interval_ms: int = 30000) -> str:
    """Render optional restore banner, aria-live status line, and periodic autosave JS."""
    if post is None or not getattr(post, "slug", None):
        return ""
    endpoint = f"/posts/{post.slug}/autosave"
    banner = ""
    if autosave_differs(post, snap):
        payload = _safe_json({
            "title": snap.title or "",
            "body": snap.body or "",
            "excerpt": snap.excerpt or "",
            "saved_at": (snap.updated_at or snap.created_at or "")[:19],
        })
        stamp = html_lib.escape((snap.updated_at or snap.created_at or "")[:16])
        banner = (
            '<div id="py-autosave-banner" class="notice notice-info" '
            'style="background:#fff;border:1px solid #c3c4c7;border-left:4px solid #2271b1;'
            'padding:10px 12px;margin:10px 0;display:flex;align-items:center;gap:10px;flex-wrap:wrap">'
            f'<span>There is a newer autosave from <strong>{stamp}</strong>.</span>'
            '<button type="button" class="button" id="py-restore-autosave">Restore autosave</button>'
            '<button type="button" class="button" id="py-dismiss-autosave">Dismiss</button>'
            f'<script type="application/json" id="py-autosave-data">{payload}</script>'
            '</div>'
        )
    return (
        f"{banner}"
        '<div id="py-autosave-status" aria-live="polite" '
        'style="font-size:12px;color:#646970;margin:4px 0 8px"></div>'
        f'<script>(function(){{'
        f'var ep={_safe_json(endpoint)};'
        f'var tok={_safe_json(csrf_token or "")};'
        f'var tEl=document.getElementById("title"),bEl=document.getElementById("body"),eEl=document.getElementById("excerpt");'
        f'var stEl=document.getElementById("py-autosave-status");'
        f'var bn=document.getElementById("py-autosave-banner"),rb=document.getElementById("py-restore-autosave"),db=document.getElementById("py-dismiss-autosave");'
        f'if(rb&&bn){{rb.addEventListener("click",function(){{var dEl=document.getElementById("py-autosave-data");if(!dEl)return;var d=JSON.parse(dEl.textContent||"{{}}");if(tEl)tEl.value=d.title||"";if(bEl)bEl.value=d.body||"";if(eEl)eEl.value=d.excerpt||"";bn.remove();if(stEl)stEl.textContent="Autosave restored into editor (save or publish to apply).";}});}}'
        f'if(db&&bn){{db.addEventListener("click",function(){{bn.remove();}});}}'
        f'function snap(){{return JSON.stringify({{title:tEl?tEl.value:"",body:bEl?bEl.value:"",excerpt:eEl?eEl.value:""}});}}'
        f'var last=snap();'
        f'function run(){{var cur=snap();if(cur===last)return;fetch(ep,{{method:"POST",headers:{{"Content-Type":"application/json","X-CSRF-Token":tok}},body:cur}}).then(function(r){{return r.ok?r.json():null;}}).then(function(d){{if(d&&d.ok){{last=cur;if(stEl)stEl.textContent="Autosaved at "+(d.saved_at||"").slice(11,19)+" UTC";}}}}).catch(function(){{}});}}'
        f'setInterval(run,{max(1000, int(interval_ms))});'
        f'}})();</script>'
    )


def render_notes_panel(post_id: int | None, csrf_token: str, *, author_names: dict[int, str] | None = None) -> str:
    """Render collaborative Editorial Notes panel backed by /api/posts/<id>/notes."""
    if not post_id:
        return ""
    pid = int(post_id)
    notes = list_notes(pid)
    names = author_names or {}
    esc_csrf = html_lib.escape(csrf_token or "", quote=True)
    items_html = []
    for n in notes:
        nid = html_lib.escape(str(n.get("id", "")), quote=True)
        txt = html_lib.escape(str(n.get("text", "")))
        who = html_lib.escape(names.get(int(n.get("author_id") or 0), f"User #{n.get('author_id')}"))
        ts = html_lib.escape(str(n.get("created_at") or "")[:16])
        resolved = bool(n.get("resolved"))
        badge = '<span class="status-pill status-published">Resolved</span>' if resolved else '<span class="status-pill">Open</span>'
        reactions = n.get("reactions") or {}
        react_bits = "".join(
            f'<button type="button" class="button" data-note-react="{html_lib.escape(str(em), quote=True)}" data-note-id="{nid}" '
            f'style="padding:2px 6px;font-size:12px">{html_lib.escape(str(em))} {len(uids)}</button>'
            for em, uids in reactions.items()
        )
        toggle_lbl = "Reopen" if resolved else "Resolve"
        items_html.append(
            f'<div class="py-note-item" data-note-id="{nid}" style="border-bottom:1px solid #f0f0f1;padding:8px 0">'
            f'<div style="display:flex;justify-content:space-between;gap:8px;align-items:center">'
            f'<span><strong>{who}</strong> <span class="muted">{ts}</span> {badge}</span>'
            f'<span style="display:flex;gap:6px">'
            f'<button type="button" class="button" data-note-toggle="{nid}" data-resolved="{"1" if resolved else "0"}" style="padding:2px 8px;font-size:12px">{toggle_lbl}</button>'
            f'<button type="button" class="button-link-delete" data-note-del="{nid}" style="font-size:12px">Delete</button>'
            f'</span></div>'
            f'<p style="margin:6px 0">{txt}</p>'
            f'<div style="display:flex;gap:4px;flex-wrap:wrap;align-items:center">'
            f'{react_bits}'
            f'<button type="button" class="button" data-note-react="👍" data-note-id="{nid}" style="padding:1px 6px;font-size:12px" aria-label="Thumbs up">👍</button>'
            f'<button type="button" class="button" data-note-react="✅" data-note-id="{nid}" style="padding:1px 6px;font-size:12px" aria-label="Checkmark">✅</button>'
            f'</div></div>'
        )
    list_markup = "".join(items_html) if items_html else '<p class="muted" id="py-notes-empty">No editorial notes yet.</p>'
    return (
        f'<section id="py-notes-panel" class="card" data-post-id="{pid}" data-csrf="{esc_csrf}" style="margin-top:20px">'
        '<h2>Editorial Notes</h2>'
        '<div class="inside">'
        f'<div id="py-notes-list">{list_markup}</div>'
        '<div style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap">'
        '<input type="text" id="py-note-input" placeholder="Add a private review note…" style="flex:1;min-width:200px">'
        '<button type="button" class="button button-primary" id="py-note-add">Add Note</button>'
        '</div>'
        '</div></section>'
        '<script>(function(){'
        'var panel=document.getElementById("py-notes-panel");if(!panel)return;'
        'var pid=panel.dataset.postId,tok=panel.dataset.csrf,list=document.getElementById("py-notes-list");'
        'var inp=document.getElementById("py-note-input"),addBtn=document.getElementById("py-note-add");'
        'var base="/api/posts/"+pid+"/notes";'
        'var hdrs={"Content-Type":"application/json","X-CSRF-Token":tok};'
        'function draw(notes){list.innerHTML="";if(!notes.length){var p=document.createElement("p");p.className="muted";p.textContent="No editorial notes yet.";list.appendChild(p);return;}'
        'notes.forEach(function(n){var row=document.createElement("div");row.className="py-note-item";row.dataset.noteId=n.id;row.style.cssText="border-bottom:1px solid #f0f0f1;padding:8px 0";'
        'var top=document.createElement("div");top.style.cssText="display:flex;justify-content:space-between;gap:8px;align-items:center";'
        'var meta=document.createElement("span");var st=document.createElement("strong");st.textContent="User #"+n.author_id;meta.appendChild(st);'
        'var ts=document.createElement("span");ts.className="muted";ts.textContent=" "+(n.created_at||"").slice(0,16)+" ";meta.appendChild(ts);'
        'var bd=document.createElement("span");bd.className=n.resolved?"status-pill status-published":"status-pill";bd.textContent=n.resolved?"Resolved":"Open";meta.appendChild(bd);'
        'var acts=document.createElement("span");acts.style.cssText="display:flex;gap:6px";'
        'var tg=document.createElement("button");tg.type="button";tg.className="button";tg.style.cssText="padding:2px 8px;font-size:12px";tg.dataset.noteToggle=n.id;tg.dataset.resolved=n.resolved?"1":"0";tg.textContent=n.resolved?"Reopen":"Resolve";'
        'var dl=document.createElement("button");dl.type="button";dl.className="button-link-delete";dl.style.fontSize="12px";dl.dataset.noteDel=n.id;dl.textContent="Delete";'
        'acts.appendChild(tg);acts.appendChild(dl);top.appendChild(meta);top.appendChild(acts);'
        'var p=document.createElement("p");p.style.margin="6px 0";p.textContent=n.text;'
        'var rx=document.createElement("div");rx.style.cssText="display:flex;gap:4px;flex-wrap:wrap;align-items:center";'
        'var rmap=n.reactions||{};Object.keys(rmap).forEach(function(em){var b=document.createElement("button");b.type="button";b.className="button";b.style.cssText="padding:2px 6px;font-size:12px";b.dataset.noteReact=em;b.dataset.noteId=n.id;b.textContent=em+" "+rmap[em].length;rx.appendChild(b);});'
        '["👍","✅"].forEach(function(em){var b=document.createElement("button");b.type="button";b.className="button";b.style.cssText="padding:1px 6px;font-size:12px";b.dataset.noteReact=em;b.dataset.noteId=n.id;b.textContent=em;rx.appendChild(b);});'
        'row.appendChild(top);row.appendChild(p);row.appendChild(rx);list.appendChild(row);});}'
        'function reload(){fetch(base).then(function(r){return r.json();}).then(function(d){draw(d.data||[]);});}'
        'if(addBtn){addBtn.addEventListener("click",function(){var txt=(inp.value||"").trim();if(!txt)return;fetch(base,{method:"POST",headers:hdrs,body:JSON.stringify({text:txt})}).then(function(r){if(r.ok){inp.value="";reload();}});});}'
        'list.addEventListener("click",function(e){var t=e.target;if(t.dataset.noteToggle){var res=t.dataset.resolved!=="1";fetch(base+"/"+t.dataset.noteToggle,{method:"PATCH",headers:hdrs,body:JSON.stringify({resolved:res})}).then(reload);}'
        'else if(t.dataset.noteDel){fetch(base+"/"+t.dataset.noteDel,{method:"DELETE",headers:hdrs}).then(reload);}'
        'else if(t.dataset.noteReact){fetch(base+"/"+t.dataset.noteId+"/react",{method:"POST",headers:hdrs,body:JSON.stringify({emoji:t.dataset.noteReact})}).then(reload);}});'
        '})();</script>'
    )
