from cms.routing.rewrites import (
    DEFAULT_PERMALINK,
    PERMALINK_PRESETS,
    add_rewrite_rule,
    clear_rewrite_rules,
    find_post_by_old_slug,
    get_permalink,
    get_permalink_structure,
    match_rewrite_rule,
    record_old_slug,
    resolve_permalink_post,
)

__all__ = [
    "DEFAULT_PERMALINK",
    "PERMALINK_PRESETS",
    "add_rewrite_rule",
    "clear_rewrite_rules",
    "find_post_by_old_slug",
    "get_permalink",
    "get_permalink_structure",
    "match_rewrite_rule",
    "record_old_slug",
    "resolve_permalink_post",
]
