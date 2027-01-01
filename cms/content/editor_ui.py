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


def render_block_canvas() -> str:
    """
    Render a toggleable zero-dep visual Block Editor canvas wired to `#body`,
    `/api/block-types`, `/api/block-patterns/patterns`, and `/api/blocks`.
    Serializes cleanly to WordPress-compatible `<!-- wp:... -->` markup.
    """
    return (
        '<div id="py-block-canvas-wrap" style="margin:6px 0 10px">'
        '<button type="button" class="button" id="py-block-mode-toggle" aria-expanded="false">Visual Block Editor</button>'
        '<div id="py-block-canvas" hidden style="border:1px solid #8c8f94;background:#fff;padding:12px;margin-top:8px;border-radius:4px">'
        '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:10px;padding-bottom:10px;border-bottom:1px solid #dcdcde">'
        '<label for="py-block-insert-kind" class="screen-reader-text">Block type</label>'
        '<select id="py-block-insert-kind" style="min-width:150px">'
        '<option value="core/paragraph">Paragraph</option>'
        '<option value="core/heading">Heading</option>'
        '<option value="core/quote">Quote</option>'
        '<option value="core/list">List</option>'
        '<option value="core/code">Code</option>'
        '<option value="core/image">Image</option>'
        '<option value="core/separator">Separator</option>'
        '<option value="core/spacer">Spacer</option>'
        '<option value="core/latest-posts">Latest Posts</option>'
        '<option value="core/block">Synced Pattern (ref)</option>'
        '</select>'
        '<button type="button" class="button button-primary" id="py-block-insert-btn">+ Add Block</button>'
        '<select id="py-pattern-insert" style="min-width:170px"><option value="">Insert pattern…</option></select>'
        '<button type="button" class="button" id="py-pattern-insert-btn">Insert Pattern</button>'
        '</div>'
        '<div id="py-block-list" style="display:flex;flex-direction:column;gap:8px"></div>'
        '</div></div>'
        '<script>(function(){'
        'var toggle=document.getElementById("py-block-mode-toggle");'
        'var canvas=document.getElementById("py-block-canvas");'
        'var listEl=document.getElementById("py-block-list");'
        'var ta=document.getElementById("body");'
        'var kindSel=document.getElementById("py-block-insert-kind");'
        'var addBtn=document.getElementById("py-block-insert-btn");'
        'var patSel=document.getElementById("py-pattern-insert");'
        'var patBtn=document.getElementById("py-pattern-insert-btn");'
        'if(!toggle||!canvas||!ta||!listEl)return;'
        'var blocks=[];var loadedPats=false;var patMap={};'
        'function esc(s){return String(s||"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");}'
        'function escAttr(s){return esc(s).replace(/"/g,"&quot;");}'
        'function stripTags(s){var d=document.createElement("div");d.innerHTML=String(s||"");return d.textContent||"";}'
        'function safeUrl(u){u=String(u||"").trim();return (/^(https?:\\/\\/|\\/)/i.test(u))?u:"";}'
        'function parseContent(raw){'
        'raw=String(raw||"").trim();if(!raw)return[];'
        'var re=/<!--\\s*wp:([a-z][a-z0-9_-]*(?:\\/[a-z][a-z0-9_-]*)?)(?:\\s+(\\{[\\s\\S]*?\\}))?\\s*(\\/)?-->/g;'
        'var out=[],pos=0,m;'
        'while((m=re.exec(raw))!==null){'
        'var nm=m[1].indexOf("/")===-1?"core/"+m[1]:m[1];'
        'var attrs={};if(m[2]){try{attrs=JSON.parse(m[2]);}catch(_){attrs={};}}'
        'if(m[3]){out.push({name:nm,attrs:attrs,html:"",self:true});pos=re.lastIndex;}'
        'else{var closeTag="<!-- /wp:"+m[1]+" -->";var ci=raw.indexOf(closeTag,re.lastIndex);'
        'if(ci===-1){out.push({name:nm,attrs:attrs,html:raw.slice(re.lastIndex),self:false});break;}'
        'var inner=raw.slice(re.lastIndex,ci).trim();'
        'out.push({name:nm,attrs:attrs,html:inner,self:false});'
        'pos=ci+closeTag.length;re.lastIndex=pos;}}'
        'if(!out.length&&raw){out.push({name:"core/paragraph",attrs:{},html:"<p>"+esc(stripTags(raw))+"</p>",self:false});}'
        'return out;}'
        'function serializeOne(b){'
        'var a=b.attrs&&Object.keys(b.attrs).length?" "+JSON.stringify(b.attrs):"";'
        'var short=b.name.indexOf("core/")===0?b.name.slice(5):b.name;'
        'if(b.self)return "<!-- wp:"+short+a+" /-->";'
        'return "<!-- wp:"+short+a+" -->\\n"+(b.html||"")+"\\n<!-- /wp:"+short+" -->";}'
        'function sync(){ta.value=blocks.map(serializeOne).join("\\n\\n");ta.dispatchEvent(new Event("input",{bubbles:true}));}'
        'function defaultBlock(kind){'
        'if(kind==="core/heading")return{name:kind,attrs:{level:2},html:"<h2>New heading</h2>",self:false};'
        'if(kind==="core/quote")return{name:kind,attrs:{},html:"<blockquote><p>Quote text</p></blockquote>",self:false};'
        'if(kind==="core/code")return{name:kind,attrs:{},html:"<pre><code>// code</code></pre>",self:false};'
        'if(kind==="core/list")return{name:kind,attrs:{},html:"<ul><li>Item 1</li><li>Item 2</li></ul>",self:false};'
        'if(kind==="core/image")return{name:kind,attrs:{url:"",alt:""},html:"<figure class=\\"wp-block-image\\"><img src=\\"\\" alt=\\"\\"></figure>",self:false};'
        'if(kind==="core/separator")return{name:kind,attrs:{},html:"",self:true};'
        'if(kind==="core/spacer")return{name:kind,attrs:{height:"32px"},html:"",self:true};'
        'if(kind==="core/latest-posts")return{name:kind,attrs:{postsToShow:5},html:"",self:true};'
        'if(kind==="core/block")return{name:kind,attrs:{ref:1},html:"",self:true};'
        'return{name:"core/paragraph",attrs:{},html:"<p></p>",self:false};}'
        'function render(){'
        'listEl.innerHTML="";'
        'if(!blocks.length){var emp=document.createElement("p");emp.style.color="#646970";emp.textContent="No blocks yet. Click + Add Block to start.";listEl.appendChild(emp);return;}'
        'blocks.forEach(function(b,idx){'
        'var card=document.createElement("div");card.className="py-block-card";card.dataset.blockName=b.name;'
        'card.style.cssText="border:1px solid #dcdcde;border-radius:4px;padding:8px;background:#f6f7f7";'
        'var hdr=document.createElement("div");hdr.style.cssText="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px";'
        'var lbl=document.createElement("strong");lbl.style.fontSize="12px";lbl.textContent=b.name;'
        'var ctrls=document.createElement("span");ctrls.style.cssText="display:flex;gap:4px";'
        'function mkBtn(txt,aria,fn,dis){var bt=document.createElement("button");bt.type="button";bt.className="button";bt.style.cssText="padding:1px 7px;font-size:12px";bt.textContent=txt;bt.setAttribute("aria-label",aria);if(dis)bt.disabled=true;bt.addEventListener("click",fn);return bt;}'
        'ctrls.appendChild(mkBtn("↑","Move block up",function(){if(idx>0){var tmp=blocks[idx-1];blocks[idx-1]=blocks[idx];blocks[idx]=tmp;sync();render();}},idx===0));'
        'ctrls.appendChild(mkBtn("↓","Move block down",function(){if(idx<blocks.length-1){var tmp=blocks[idx+1];blocks[idx+1]=blocks[idx];blocks[idx]=tmp;sync();render();}},idx===blocks.length-1));'
        'ctrls.appendChild(mkBtn("Dup","Duplicate block",function(){blocks.splice(idx+1,0,JSON.parse(JSON.stringify(b)));sync();render();},false));'
        'ctrls.appendChild(mkBtn("✕","Remove block",function(){blocks.splice(idx,1);sync();render();},false));'
        'hdr.appendChild(lbl);hdr.appendChild(ctrls);card.appendChild(hdr);'
        'if(b.name==="core/paragraph"||b.name==="core/quote"||b.name==="core/code"){'
        'var tx=document.createElement("textarea");tx.rows=b.name==="core/code"?3:2;tx.style.cssText="width:100%;min-height:54px;box-sizing:border-box";tx.value=stripTags(b.html);'
        'tx.addEventListener("input",function(){var v=esc(tx.value);b.html=b.name==="core/paragraph"?"<p>"+v+"</p>":(b.name==="core/quote"?"<blockquote><p>"+v+"</p></blockquote>":"<pre><code>"+v+"</code></pre>");sync();});'
        'card.appendChild(tx);}'
        'else if(b.name==="core/heading"){'
        'var row=document.createElement("div");row.style.cssText="display:flex;gap:6px";'
        'var lv=document.createElement("select");[2,3,4].forEach(function(n){var o=document.createElement("option");o.value=String(n);o.textContent="H"+n;if(Number(b.attrs.level||2)===n)o.selected=true;lv.appendChild(o);});'
        'var hi=document.createElement("input");hi.type="text";hi.style.flex="1";hi.value=stripTags(b.html);'
        'function updH(){var n=Number(lv.value)||2;b.attrs.level=n;b.html="<h"+n+">"+esc(hi.value)+"</h"+n+">";sync();}'
        'lv.addEventListener("change",updH);hi.addEventListener("input",updH);row.appendChild(lv);row.appendChild(hi);card.appendChild(row);}'
        'else if(b.name==="core/list"){'
        'var lx=document.createElement("textarea");lx.rows=3;lx.style.cssText="width:100%;min-height:60px;box-sizing:border-box";lx.placeholder="One item per line";'
        'var tmp=document.createElement("div");tmp.innerHTML=b.html;var lis=tmp.querySelectorAll("li");lx.value=lis.length?Array.prototype.map.call(lis,function(x){return x.textContent;}).join("\\n"):stripTags(b.html);'
        'lx.addEventListener("input",function(){var items=lx.value.split("\\n").filter(Boolean).map(function(s){return "<li>"+esc(s)+"</li>";}).join("");b.html="<ul>"+items+"</ul>";sync();});'
        'card.appendChild(lx);}'
        'else if(b.name==="core/image"){'
        'var ir=document.createElement("div");ir.style.cssText="display:flex;gap:6px;flex-wrap:wrap";'
        'var iu=document.createElement("input");iu.type="text";iu.placeholder="/py-content/uploads/... or https://";iu.style.flex="2";iu.value=b.attrs.url||"";'
        'var ia=document.createElement("input");ia.type="text";ia.placeholder="Alt text";ia.style.flex="1";ia.value=b.attrs.alt||"";'
        'function updI(){var su=safeUrl(iu.value);b.attrs.url=su;b.attrs.alt=ia.value;b.html="<figure class=\\"wp-block-image\\"><img src=\\""+escAttr(su)+"\\" alt=\\""+escAttr(ia.value)+"\\"></figure>";sync();}'
        'iu.addEventListener("input",updI);ia.addEventListener("input",updI);ir.appendChild(iu);ir.appendChild(ia);card.appendChild(ir);}'
        'else if(b.name==="core/spacer"){'
        'var sp=document.createElement("input");sp.type="text";sp.placeholder="32px";sp.value=b.attrs.height||"32px";'
        'sp.addEventListener("input",function(){b.attrs.height=sp.value||"32px";sync();});card.appendChild(sp);}'
        'else if(b.name==="core/latest-posts"){'
        'var lp=document.createElement("input");lp.type="number";lp.min="1";lp.max="20";lp.value=String(b.attrs.postsToShow||5);'
        'lp.addEventListener("input",function(){b.attrs.postsToShow=Math.max(1,Math.min(20,parseInt(lp.value,10)||5));sync();});card.appendChild(lp);}'
        'else if(b.name==="core/block"){'
        'var rf=document.createElement("input");rf.type="number";rf.min="1";rf.value=String(b.attrs.ref||1);'
        'rf.addEventListener("input",function(){b.attrs.ref=Math.max(1,parseInt(rf.value,10)||1);sync();});card.appendChild(rf);}'
        'else if(b.name==="core/separator"){'
        'var hr=document.createElement("hr");hr.style.margin="6px 0";card.appendChild(hr);}'
        'else{var raw=document.createElement("textarea");raw.rows=2;raw.style.cssText="width:100%;min-height:48px;font-family:monospace";raw.value=b.html;'
        'raw.addEventListener("input",function(){b.html=raw.value;sync();});card.appendChild(raw);}'
        'listEl.appendChild(card);});}'
        'function loadPatterns(){if(loadedPats)return;loadedPats=true;'
        'fetch("/api/block-patterns/patterns").then(function(r){return r.ok?r.json():{data:[]};}).then(function(d){'
        '(d.data||[]).forEach(function(p){patMap[p.name]=p.content||"";var o=document.createElement("option");o.value=p.name;o.textContent=p.title||p.name;patSel.appendChild(o);});}).catch(function(){});}'
        'toggle.addEventListener("click",function(){'
        'var open=canvas.hidden;'
        'canvas.hidden=!open;ta.hidden=open;'
        'toggle.setAttribute("aria-expanded",open?"true":"false");'
        'toggle.textContent=open?"Switch to Source Editor":"Visual Block Editor";'
        'if(open){blocks=parseContent(ta.value);render();loadPatterns();}'
        'else{sync();}});'
        'addBtn.addEventListener("click",function(){blocks.push(defaultBlock(kindSel.value));sync();render();});'
        'patBtn.addEventListener("click",function(){var c=patMap[patSel.value];if(!c)return;blocks=blocks.concat(parseContent(c));sync();render();});'
        '})();</script>'
    )
