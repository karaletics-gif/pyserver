"""
cms/taxonomy/service.py – WordPress-style taxonomy registry, term CRUD,
object-term relationships, term meta helpers, and category/tag converter.

Uses existing tables:
  py_terms, py_term_taxonomy, py_term_relationships, py_termmeta
"""

from __future__ import annotations

from typing import Any

from cms.content.models import Post
from cms.content.slugs import slugify
from cms.settings.model import Setting
from cookie.hooks import hooks
from database import meta as db_meta
from database.orm import QuerySet, transaction
from database.py_schema import Term, TermRelationship, TermTaxonomy

FILTER = "taxonomies.register"

_BUILTIN: dict[str, dict[str, Any]] = {
    "category": {
        "label": "Categories",
        "singular": "Category",
        "hierarchical": True,
        "object_types": ["post"],
        "public": True,
        "rewrite_base": "category",
        "manage_cap": "manage_categories",
    },
    "post_tag": {
        "label": "Tags",
        "singular": "Tag",
        "hierarchical": False,
        "object_types": ["post"],
        "public": True,
        "rewrite_base": "tag",
        "manage_cap": "manage_categories",
    },
}


class TaxonomyError(Exception):
    pass


class TermNotFoundError(TaxonomyError):
    pass


def _normalise(slug: str, cfg: dict[str, Any]) -> dict[str, Any]:
    out = {
        "slug": slug,
        "label": slug.replace("_", " ").title(),
        "singular": "",
        "hierarchical": False,
        "object_types": ["post"],
        "public": True,
        "rewrite_base": slug,
        "manage_cap": "manage_categories",
        "builtin": slug in _BUILTIN,
    }
    out.update(cfg)
    out["singular"] = out["singular"] or out["label"]
    out["object_types"] = list(out["object_types"])
    return out


def get_taxonomies() -> dict[str, dict[str, Any]]:
    raw = hooks.apply_filters(FILTER, {k: dict(v) for k, v in _BUILTIN.items()})
    return {slug: _normalise(slug, cfg) for slug, cfg in raw.items()}


def get_taxonomy(slug: str) -> dict[str, Any] | None:
    return get_taxonomies().get(slug)


def get_taxonomies_for_type(post_type: str) -> dict[str, dict[str, Any]]:
    return {
        slug: cfg for slug, cfg in get_taxonomies().items()
        if post_type in cfg["object_types"]
    }


def register_taxonomy(slug: str, **config: Any) -> None:
    """Register or override a taxonomy via the taxonomies.register filter."""
    def _add(taxonomies: dict) -> dict:
        taxonomies[slug] = config
        return taxonomies
    hooks.add_filter(FILTER, _add)


def _require_taxonomy(taxonomy: str) -> dict[str, Any]:
    cfg = get_taxonomy(taxonomy)
    if cfg is None:
        raise TaxonomyError(f"Unknown taxonomy: {taxonomy!r}.")
    return cfg


def _unique_term_slug(taxonomy: str, source: str, exclude_term_id: int | None = None) -> str:
    base = slugify(source)[:191]
    existing_tt = QuerySet(TermTaxonomy).filter(taxonomy=taxonomy).all()
    existing_term_ids = {tt.term_id for tt in existing_tt if tt.term_id != exclude_term_id}
    taken: set[str] = set()
    if existing_term_ids:
        for t in QuerySet(Term).filter(id__in=list(existing_term_ids)).all():
            taken.add(t.slug)
    slug = base
    n = 1
    while slug in taken:
        n += 1
        suffix = f"-{n}"
        slug = f"{base[:191 - len(suffix)]}{suffix}"
    return slug


def _pack(term: Term, tt: TermTaxonomy, depth: int = 0) -> dict[str, Any]:
    cfg = get_taxonomy(tt.taxonomy)
    base = cfg["rewrite_base"] if cfg else tt.taxonomy
    url = f"/{base}/{term.slug}" if tt.taxonomy in ("category", "post_tag") else f"/taxonomy/{tt.taxonomy}/{term.slug}"
    return {
        "term_id": term.id,
        "id": term.id,
        "term_taxonomy_id": tt.id,
        "name": term.name,
        "slug": term.slug,
        "taxonomy": tt.taxonomy,
        "description": tt.description or "",
        "parent": tt.parent or 0,
        "count": tt.count or 0,
        "depth": depth,
        "url": url,
    }


def _check_parent_cycle(taxonomy: str, term_id: int, new_parent: int) -> None:
    if new_parent == 0:
        return
    if new_parent == term_id:
        raise TaxonomyError("A term cannot be its own parent.")
    parent_map = {
        tt.term_id: tt.parent or 0
        for tt in QuerySet(TermTaxonomy).filter(taxonomy=taxonomy).all()
    }
    if new_parent not in parent_map:
        raise TaxonomyError("Selected parent term does not exist in this taxonomy.")
    seen = {term_id}
    cur = new_parent
    while cur:
        if cur in seen:
            raise TaxonomyError("Parent assignment would create a circular hierarchy.")
        seen.add(cur)
        cur = parent_map.get(cur, 0)


# ── Default category ──────────────────────────────────────────────────────────

def ensure_default_category() -> dict[str, Any]:
    """Guarantee an Uncategorized default category exists and return it."""
    raw_id = Setting.get_value("default_category", "")
    if raw_id and str(raw_id).isdigit():
        existing = get_term("category", term_id=int(raw_id))
        if existing:
            return existing
    existing_slug = get_term("category", slug="uncategorized")
    if existing_slug:
        Setting.set_value("default_category", str(existing_slug["term_id"]), group="writing")
        return existing_slug
    created = create_term("category", "Uncategorized", slug="uncategorized",
                          description="Default category for posts.")
    Setting.set_value("default_category", str(created["term_id"]), group="writing")
    return created


# ── Term CRUD ─────────────────────────────────────────────────────────────────

def create_term(
    taxonomy: str,
    name: str,
    *,
    slug: str | None = None,
    description: str = "",
    parent: int = 0,
) -> dict[str, Any]:
    cfg = _require_taxonomy(taxonomy)
    name = (name or "").strip()
    if not name:
        raise TaxonomyError("Term name is required.")
    parent_id = int(parent or 0) if cfg["hierarchical"] else 0
    if parent_id:
        if not QuerySet(TermTaxonomy).filter(taxonomy=taxonomy, term_id=parent_id).exists():
            raise TaxonomyError("Parent term does not exist in this taxonomy.")
    final_slug = _unique_term_slug(taxonomy, slug or name)
    with transaction():
        term = Term.objects.create(name=name, slug=final_slug, term_group=0)
        tt = TermTaxonomy.objects.create(
            term_id=term.id,
            taxonomy=taxonomy,
            description=(description or "").strip(),
            parent=parent_id,
            count=0,
        )
    return _pack(term, tt)


def get_term(taxonomy: str, *, term_id: int | None = None, slug: str | None = None) -> dict[str, Any] | None:
    if term_id is not None:
        tt = QuerySet(TermTaxonomy).filter(taxonomy=taxonomy, term_id=int(term_id)).first()
        if not tt:
            return None
        term = QuerySet(Term).filter(id=tt.term_id).first()
        return _pack(term, tt) if term else None
    if slug is not None:
        candidates = QuerySet(Term).filter(slug=slug).all()
        for term in candidates:
            tt = QuerySet(TermTaxonomy).filter(taxonomy=taxonomy, term_id=term.id).first()
            if tt:
                return _pack(term, tt)
    return None


def update_term(
    taxonomy: str,
    term_id: int,
    *,
    name: str | None = None,
    slug: str | None = None,
    description: str | None = None,
    parent: int | None = None,
) -> dict[str, Any]:
    cfg = _require_taxonomy(taxonomy)
    tt = QuerySet(TermTaxonomy).filter(taxonomy=taxonomy, term_id=int(term_id)).first()
    term = QuerySet(Term).filter(id=int(term_id)).first() if tt else None
    if not tt or not term:
        raise TermNotFoundError(f"Term id={term_id} not found in {taxonomy!r}.")

    if name is not None:
        clean_name = name.strip()
        if not clean_name:
            raise TaxonomyError("Term name cannot be blank.")
        term.name = clean_name
    if slug is not None and slug.strip():
        term.slug = _unique_term_slug(taxonomy, slug.strip(), exclude_term_id=term.id)
    if description is not None:
        tt.description = description.strip()
    if parent is not None and cfg["hierarchical"]:
        new_parent = int(parent or 0)
        _check_parent_cycle(taxonomy, term.id, new_parent)
        tt.parent = new_parent
    with transaction():
        term.save()
        tt.save()
    return _pack(term, tt)


def delete_term(taxonomy: str, term_id: int, *, default_term_id: int | None = None) -> bool:
    _require_taxonomy(taxonomy)
    tt = QuerySet(TermTaxonomy).filter(taxonomy=taxonomy, term_id=int(term_id)).first()
    term = QuerySet(Term).filter(id=int(term_id)).first() if tt else None
    if not tt or not term:
        return False

    if taxonomy == "category":
        configured_default = Setting.get_value("default_category", "")
        if configured_default and str(configured_default).isdigit() and int(configured_default) == term.id:
            raise TaxonomyError("Cannot delete the default category.")
        if default_term_id is None and configured_default and str(configured_default).isdigit():
            default_term_id = int(configured_default)

    with transaction():
        # Reparent children up one level
        for child in QuerySet(TermTaxonomy).filter(taxonomy=taxonomy, parent=term.id).all():
            child.parent = tt.parent or 0
            child.save()

        # Reassign orphaned objects for categories if a fallback exists
        rels = QuerySet(TermRelationship).filter(term_taxonomy_id=tt.id).all()
        if rels and default_term_id and default_term_id != term.id:
            fallback_tt = QuerySet(TermTaxonomy).filter(
                taxonomy=taxonomy, term_id=int(default_term_id)
            ).first()
            if fallback_tt:
                for rel in rels:
                    has_other = QuerySet(TermRelationship).filter(
                        object_id=rel.object_id, term_taxonomy_id=fallback_tt.id
                    ).exists()
                    if not has_other:
                        TermRelationship.objects.create(
                            object_id=rel.object_id,
                            term_taxonomy_id=fallback_tt.id,
                            term_order=0,
                        )
        QuerySet(TermRelationship).filter(term_taxonomy_id=tt.id).delete()
        db_meta.delete_meta("term", term.id)
        tt.delete()
        # Only remove term row if no other taxonomy shares it
        if not QuerySet(TermTaxonomy).filter(term_id=term.id).exists():
            term.delete()
    recount_taxonomy(taxonomy)
    return True


def list_terms(
    taxonomy: str,
    *,
    search: str = "",
    hide_empty: bool = False,
    parent: int | None = None,
    sort: str = "name",
) -> list[dict[str, Any]]:
    cfg = _require_taxonomy(taxonomy)
    tts = QuerySet(TermTaxonomy).filter(taxonomy=taxonomy).all()
    if not tts:
        return []
    terms_by_id = {
        t.id: t for t in QuerySet(Term).filter(id__in=[tt.term_id for tt in tts]).all()
    }
    items = []
    for tt in tts:
        term = terms_by_id.get(tt.term_id)
        if not term:
            continue
        if hide_empty and (tt.count or 0) <= 0:
            continue
        if parent is not None and (tt.parent or 0) != int(parent):
            continue
        items.append(_pack(term, tt))

    needle = (search or "").strip().lower()
    if needle:
        items = [
            it for it in items
            if needle in it["name"].lower()
            or needle in it["slug"].lower()
            or needle in it["description"].lower()
        ]
        return sorted(items, key=lambda it: it["name"].lower())

    if sort == "-count":
        items.sort(key=lambda it: (-it["count"], it["name"].lower()))
        return items
    if sort == "slug":
        items.sort(key=lambda it: it["slug"])
        return items

    if not cfg["hierarchical"] or parent is not None:
        items.sort(key=lambda it: it["name"].lower())
        return items

    # Flatten hierarchical tree depth-first
    by_parent: dict[int, list[dict[str, Any]]] = {}
    for it in items:
        by_parent.setdefault(it["parent"], []).append(it)
    for group in by_parent.values():
        group.sort(key=lambda it: it["name"].lower())

    ordered: list[dict[str, Any]] = []
    visited: set[int] = set()

    def _walk(pid: int, depth: int) -> None:
        for node in by_parent.get(pid, []):
            if node["term_id"] in visited:
                continue
            visited.add(node["term_id"])
            node["depth"] = depth
            ordered.append(node)
            _walk(node["term_id"], depth + 1)

    _walk(0, 0)
    # Include any disconnected nodes safely
    for it in items:
        if it["term_id"] not in visited:
            ordered.append(it)
    return ordered


# ── Relationships & Counts ────────────────────────────────────────────────────

def _table_present(table: str) -> bool:
    from database.orm import get_connection
    conn = get_connection()
    if getattr(conn, "dialect", "sqlite") == "mysql":
        return conn.execute(
            "SELECT 1 FROM information_schema.tables "
            "WHERE table_schema = DATABASE() AND table_name = ?",
            (table,),
        ).fetchone() is not None
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?",
        (table,),
    ).fetchone() is not None


def recount_taxonomy(taxonomy: str) -> None:
    """Recompute py_term_taxonomy.count from published posts."""
    if not _table_present(TermTaxonomy._table) or not _table_present(TermRelationship._table):
        return
    tts = QuerySet(TermTaxonomy).filter(taxonomy=taxonomy).all()
    if not tts:
        return
    published_ids = {
        p.id for p in QuerySet(Post).filter(status="published").all()
    }
    for tt in tts:
        rels = QuerySet(TermRelationship).filter(term_taxonomy_id=tt.id).all()
        new_count = sum(1 for r in rels if r.object_id in published_ids)
        if tt.count != new_count:
            tt.count = new_count
            tt.save()


def set_object_terms(
    object_id: int,
    taxonomy: str,
    terms: list[int | str],
    *,
    create_missing: bool = False,
) -> list[dict[str, Any]]:
    """Replace an object's terms in *taxonomy* and update counts."""
    _require_taxonomy(taxonomy)
    target_tts: list[TermTaxonomy] = []
    seen_tt_ids: set[int] = set()

    for raw in terms:
        if isinstance(raw, int) or (isinstance(raw, str) and raw.strip().isdigit()):
            tt = QuerySet(TermTaxonomy).filter(taxonomy=taxonomy, term_id=int(raw)).first()
            if tt and tt.id not in seen_tt_ids:
                seen_tt_ids.add(tt.id)
                target_tts.append(tt)
        elif isinstance(raw, str):
            label = raw.strip()
            if not label:
                continue
            found = get_term(taxonomy, slug=slugify(label))
            if not found:
                # Match by exact name case-insensitively
                for item in list_terms(taxonomy):
                    if item["name"].lower() == label.lower():
                        found = item
                        break
            if not found and create_missing:
                found = create_term(taxonomy, label)
            if found and found["term_taxonomy_id"] not in seen_tt_ids:
                tt = QuerySet(TermTaxonomy).filter(id=found["term_taxonomy_id"]).first()
                if tt:
                    seen_tt_ids.add(tt.id)
                    target_tts.append(tt)

    all_tax_tt_ids = [tt.id for tt in QuerySet(TermTaxonomy).filter(taxonomy=taxonomy).all()]
    with transaction():
        if all_tax_tt_ids:
            QuerySet(TermRelationship).filter(
                object_id=int(object_id),
                term_taxonomy_id__in=all_tax_tt_ids,
            ).delete()
        for order, tt in enumerate(target_tts):
            TermRelationship.objects.create(
                object_id=int(object_id),
                term_taxonomy_id=tt.id,
                term_order=order,
            )
    recount_taxonomy(taxonomy)
    return get_object_terms(object_id, taxonomy=taxonomy)


def get_object_terms(object_id: int, taxonomy: str | None = None) -> list[dict[str, Any]]:
    rels = QuerySet(TermRelationship).filter(object_id=int(object_id)).order_by("term_order").all()
    if not rels:
        return []
    tt_ids = [r.term_taxonomy_id for r in rels]
    tts = {
        tt.id: tt for tt in QuerySet(TermTaxonomy).filter(id__in=tt_ids).all()
        if taxonomy is None or tt.taxonomy == taxonomy
    }
    if not tts:
        return []
    terms_by_id = {
        t.id: t for t in QuerySet(Term).filter(id__in=[tt.term_id for tt in tts.values()]).all()
    }
    out = []
    for r in rels:
        tt = tts.get(r.term_taxonomy_id)
        if not tt:
            continue
        term = terms_by_id.get(tt.term_id)
        if term:
            out.append(_pack(term, tt))
    return out


def get_objects_in_term(
    taxonomy: str,
    slug_or_id: str | int,
    *,
    post_type: str | None = None,
    status: str | None = "published",
    page: int = 1,
    per_page: int = 10,
) -> tuple[list[Post], int, dict[str, Any] | None]:
    if isinstance(slug_or_id, int) or (isinstance(slug_or_id, str) and slug_or_id.isdigit()):
        term = get_term(taxonomy, term_id=int(slug_or_id))
    else:
        term = get_term(taxonomy, slug=str(slug_or_id))
    if not term:
        return [], 0, None
    rels = QuerySet(TermRelationship).filter(term_taxonomy_id=term["term_taxonomy_id"]).all()
    obj_ids = [r.object_id for r in rels]
    if not obj_ids:
        return [], 0, term
    qs = QuerySet(Post).filter(id__in=obj_ids)
    if post_type:
        qs = qs.filter(content_type=post_type)
    if status:
        qs = qs.filter(status=status)
    page = max(1, int(page))
    per_page = max(1, int(per_page))
    total = qs.count()
    posts = qs.order_by("-created_at").limit(per_page).offset((page - 1) * per_page).all()
    return posts, total, term


# ── Categories ↔ Tags Converter ───────────────────────────────────────────────

def convert_term_taxonomy(term_id: int, from_taxonomy: str, to_taxonomy: str) -> dict[str, Any]:
    """Convert an existing term between two taxonomies (e.g. category ↔ post_tag)."""
    _require_taxonomy(from_taxonomy)
    to_cfg = _require_taxonomy(to_taxonomy)
    if from_taxonomy == to_taxonomy:
        existing = get_term(from_taxonomy, term_id=term_id)
        if not existing:
            raise TermNotFoundError(f"Term id={term_id} not found.")
        return existing
    if from_taxonomy == "category":
        default_id = Setting.get_value("default_category", "")
        if default_id and str(default_id).isdigit() and int(default_id) == int(term_id):
            raise TaxonomyError("Cannot convert the default category.")
    tt = QuerySet(TermTaxonomy).filter(taxonomy=from_taxonomy, term_id=int(term_id)).first()
    term = QuerySet(Term).filter(id=int(term_id)).first() if tt else None
    if not tt or not term:
        raise TermNotFoundError(f"Term id={term_id} not found in {from_taxonomy!r}.")

    with transaction():
        if not to_cfg["hierarchical"]:
            # Detach any child terms that referenced this term
            for child in QuerySet(TermTaxonomy).filter(taxonomy=from_taxonomy, parent=term.id).all():
                child.parent = tt.parent or 0
                child.save()
            tt.parent = 0
        tt.taxonomy = to_taxonomy
        term.slug = _unique_term_slug(to_taxonomy, term.slug, exclude_term_id=term.id)
        term.save()
        tt.save()
    recount_taxonomy(from_taxonomy)
    recount_taxonomy(to_taxonomy)
    return _pack(term, tt)


# ── Term Meta helpers (delegates to database/meta.py) ─────────────────────────

def get_term_meta(term_id: int, key: str | None = None, single: bool = True, default: Any = None):
    return db_meta.get_meta("term", term_id, key=key, single=single, default=default)


def add_term_meta(term_id: int, key: str, value: Any, unique: bool = False):
    return db_meta.add_meta("term", term_id, key, value, unique=unique)


def update_term_meta(term_id: int, key: str, value: Any):
    return db_meta.update_meta("term", term_id, key, value)


def delete_term_meta(term_id: int, key: str | None = None) -> int:
    return db_meta.delete_meta("term", term_id, key=key)
