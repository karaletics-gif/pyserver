"""
modules/settings/model.py – Setting model (key-value store).
"""

from database.orm import Model, Field


class Setting(Model):
    _table = "options"

    option_name = Field("TEXT", nullable=False, unique=True, default="")
    option_value = Field("TEXT")
    autoload = Field("TEXT", nullable=False, default="yes")
    key        = Field("TEXT",    nullable=False, unique=True, index=True)
    value      = Field("TEXT")
    value_type = Field("TEXT",    nullable=False, default="string")  # string | int | bool | json
    group      = Field("TEXT",    nullable=False, default="general")
    label      = Field("TEXT")

    def save(self) -> None:
        self.option_name = self.key
        self.option_value = self.value
        super().save()

    # ── Typed getters ──────────────────────────────────────────────────

    def as_int(self) -> int:
        return int(self.value or 0)

    def as_bool(self) -> bool:
        return str(self.value).lower() in ("1", "true", "yes")

    def as_json(self):
        import json
        return json.loads(self.value or "null")

    # ── In-memory autoload cache (scoped per DB connection) ───────────

    _cache_conn_id: int | None = None
    _cache: dict[str, str | None] = {}

    @classmethod
    def clear_cache(cls) -> None:
        cls._cache_conn_id = None
        cls._cache = {}

    @classmethod
    def preload_autoload(cls) -> dict[str, str | None]:
        from database.orm import get_connection
        conn = get_connection()
        rows = cls.objects.filter(autoload="yes").all()
        cls._cache = {r.key: r.value for r in rows}
        cls._cache_conn_id = id(conn)
        return dict(cls._cache)

    # ── Class-level helpers ────────────────────────────────────────────

    @classmethod
    def get_value(cls, key: str, default=None):
        """Shorthand with per-connection autoload cache."""
        from database.orm import get_connection
        conn = get_connection()
        if cls._cache_conn_id == id(conn) and key in cls._cache:
            val = cls._cache[key]
            return default if val is None else val
        try:
            val = cls.objects.get(key=key).value
        except cls.DoesNotExist:
            return default
        if cls._cache_conn_id == id(conn):
            cls._cache[key] = val
        return val

    @classmethod
    def set_value(cls, key: str, value, group: str = "general", autoload: str = "yes") -> "Setting":
        """Upsert by key and refresh autoload cache."""
        from database.orm import get_connection
        sval = str(value)
        try:
            setting = cls.objects.get(key=key)
            setting.value = sval
            if group:
                setting.group = group
            setting.save()
        except cls.DoesNotExist:
            setting = cls.objects.create(key=key, value=sval, group=group, autoload=autoload)
        if cls._cache_conn_id == id(get_connection()):
            cls._cache[key] = sval
        return setting

    def __repr__(self) -> str:
        return f"<Setting {self.key!r}={self.value!r}>"
