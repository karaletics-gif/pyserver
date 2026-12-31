"""
modules/auth/service.py – authentication service layer.

Public API
----------
  register(name, email, password, role)  → User
  login(email, password, request)        → (User, session_token)
  logout(request)                        → None
  change_password(user_id, old_pw, new_pw) → User
  get_current_user(request)              → User | None
  require_auth(request)                  → User  (raises AuthError if not)
"""

from __future__ import annotations

from database.orm             import QuerySet, transaction
from cms.users.model      import User
from modules.auth.passwords   import hash_password, verify_password, needs_rehash, validate_password
from modules.auth.permissions import is_valid_role, normalize_role, ROLE_HIERARCHY
from modules.auth.sessions    import sessions


# ── Exceptions ────────────────────────────────────────────────────────────────

class AuthError(Exception):
    """Raised for all auth failures (wrong password, inactive account, etc.)."""

class RegistrationError(Exception):
    """Raised when user registration cannot proceed."""


# ── Registration ──────────────────────────────────────────────────────────────

def register(
    name:     str,
    email:    str,
    password: str,
    *,
    role:     str = "member",
    bio:      str = "",
    username: str = "",
    allow_weak_password: bool = False,
) -> User:
    """
    Create and return a new User.

    Raises RegistrationError on validation failures.
    """
    # ── Validate ──────────────────────────────────────────────────────
    name  = name.strip()
    email = email.strip().lower()
    role  = normalize_role(role)
    username = (username or "").strip().lower()

    if not name:
        raise RegistrationError("Name is required.")
    if not email or "@" not in email:
        raise RegistrationError("A valid email address is required.")
    try:
        validate_password(password, allow_weak=allow_weak_password)
    except ValueError as exc:
        raise RegistrationError(str(exc)) from exc
    if not is_valid_role(role):
        raise RegistrationError(f"Unknown role {role!r}.")

    # ── Uniqueness check ──────────────────────────────────────────────
    if QuerySet(User).filter(email=email).exists():
        raise RegistrationError(f"An account with email {email!r} already exists.")
    if username and QuerySet(User).filter(user_login=username).exists():
        raise RegistrationError(f"Username {username!r} is already taken.")

    # ── Persist ───────────────────────────────────────────────────────
    user = User.objects.create(
        name       = name,
        email      = email,
        user_login = username or email,
        password   = hash_password(password),
        role       = role,
        bio        = bio,
        active     = 1,
    )
    return user


# ── Login / logout ────────────────────────────────────────────────────────────

def login(email: str, password: str, request=None) -> tuple[User, str]:
    """
    Verify credentials (email OR user_login username) and create a session.

    Returns (user, session_token).
    Raises AuthError on any failure (deliberately vague to prevent enumeration).
    """
    identifier = (email or "").strip().lower()

    user = None
    try:
        user = QuerySet(User).get(email=identifier)
    except (User.DoesNotExist, User.MultipleObjectsReturned):
        if identifier and "@" not in identifier:
            try:
                user = QuerySet(User).get(user_login=identifier)
            except (User.DoesNotExist, User.MultipleObjectsReturned):
                user = None

    if user is None:
        # Constant-time: always hash even if no user found
        hash_password("dummy_constant_time_work")
        raise AuthError("Invalid email or password.")

    if not user.active:
        raise AuthError("This account has been deactivated.")

    if not verify_password(password, user.password):
        raise AuthError("Invalid email or password.")

    # Silently upgrade hash if iterations have changed
    if needs_rehash(user.password):
        user.password = hash_password(password)
        user.save()

    # Create session
    token = sessions.create(
        user_id = user.id,
        email   = user.email,
        role    = user.role,
        name    = user.name,
    )
    return user, token


def logout(request) -> None:
    """Destroy the session attached to *request*."""
    token = sessions.extract_token(request)
    if token:
        sessions.delete(token)


# ── Current-user helpers ──────────────────────────────────────────────────────

def get_current_user(request) -> User | None:
    """
    Return the User for the session cookie on *request*, or None.

    Rehydrates the User from DB on every call (no stale cache).
    Attaches the result to request.user for the duration of the request.
    """
    # Already resolved this request?
    if getattr(request, "_auth_user_resolved", False):
        return getattr(request, "user", None)

    token = sessions.extract_token(request)
    data  = sessions.get(token)

    user: User | None = None
    if data and "user_id" in data:
        try:
            user = QuerySet(User).filter(active=1).get(id=data["user_id"])
            # Refresh role from DB (may have changed since session was created)
            if user.role != data.get("role"):
                sessions.update(token, role=user.role)
        except (User.DoesNotExist, User.MultipleObjectsReturned):
            sessions.delete(token)
            user = None

    request.user = user
    request._auth_user_resolved = True
    return user


def require_auth(request) -> User:
    """Return current user or raise AuthError."""
    user = get_current_user(request)
    if user is None:
        raise AuthError("Authentication required.")
    return user


# ── Account management ────────────────────────────────────────────────────────

def change_password(
    user_id:      int,
    old_password: str,
    new_password: str,
    *,
    allow_weak_password: bool = False,
) -> User:
    """
    Change a user's password after verifying the old one.
    Invalidates all existing sessions for the user.
    """
    try:
        user = QuerySet(User).get(id=user_id)
    except User.DoesNotExist:
        raise AuthError("User not found.")

    if not verify_password(old_password, user.password):
        raise AuthError("Current password is incorrect.")
    try:
        validate_password(new_password, allow_weak=allow_weak_password)
    except ValueError as exc:
        raise AuthError(str(exc)) from exc

    user.password = hash_password(new_password)
    user.save()

    # Revoke all sessions for this user
    sessions.delete_for_user(user_id)
    return user


def update_role(
    user_id:    int,
    new_role:   str,
    changed_by: User,
) -> User:
    """
    Change a user's role.  Only admins may do this.
    Refreshes the user's active sessions so the new role takes effect
    without requiring re-login.
    """
    from modules.auth.permissions import can
    new_role = normalize_role(new_role)
    if not can(changed_by, "manage_roles") and not can(changed_by, "promote_users"):
        raise AuthError("You do not have permission to change roles.")
    if not is_valid_role(new_role):
        raise AuthError(f"Unknown role: {new_role!r}")

    try:
        user = QuerySet(User).get(id=user_id)
    except User.DoesNotExist:
        raise AuthError(f"User id={user_id} not found.")

    if user.role == "admin" and new_role != "admin":
        active_admins = QuerySet(User).filter(role="admin", active=1).count()
        if user.active and active_admins <= 1:
            raise AuthError("Cannot demote the last active administrator.")

    user.role = new_role
    user.save()

    # Update any live sessions via public SessionStore method
    sessions.update_for_user(user_id, role=new_role)

    return user


def delete_user(
    user_id: int,
    deleted_by: User,
    reassign_to: int | None = None,
) -> int:
    """
    Delete a user account safely inside a transaction.
    Reassigns posts to *reassign_to* if given, otherwise deletes their posts and revisions.
    Returns number of affected posts.
    """
    from cms.content.models import Post, PostRevision
    from database.py_schema import UserMeta
    from modules.auth.permissions import can

    if not can(deleted_by, "delete_users"):
        raise AuthError("You do not have permission to delete users.")
    if deleted_by.id == user_id:
        raise AuthError("You cannot delete your own account.")

    try:
        target = QuerySet(User).get(id=user_id)
    except User.DoesNotExist:
        raise AuthError(f"User id={user_id} not found.")

    if target.role == "admin" and target.active:
        if QuerySet(User).filter(role="admin", active=1).count() <= 1:
            raise AuthError("Cannot delete the last active administrator.")

    if reassign_to is not None:
        if reassign_to == user_id:
            raise AuthError("Cannot reassign content to the user being deleted.")
        if not QuerySet(User).filter(id=reassign_to).exists():
            raise AuthError("Reassignment target user does not exist.")

    with transaction():
        posts = QuerySet(Post).filter(author_id=user_id).all()
        affected = len(posts)
        if reassign_to is not None:
            QuerySet(Post).filter(author_id=user_id).update(author_id=reassign_to)
        else:
            for post in posts:
                QuerySet(PostRevision).filter(post_id=post.id).delete()
            QuerySet(Post).filter(author_id=user_id).delete()
        QuerySet(UserMeta).filter(user_id=user_id).delete()
        target.delete()

    sessions.delete_for_user(user_id)
    return affected


def list_users(
    *,
    role: str = "",
    search: str = "",
    sort: str = "created_at",
    page: int = 1,
    per_page: int = 20,
) -> tuple[list[User], int, dict[str, int], dict[int, int]]:
    """
    Paginated, searchable, sortable user listing.
    Returns (page_users, total_filtered, counts_by_role, post_counts_by_user_id).
    """
    from cms.content.models import Post

    allowed_sorts = {"name", "-name", "email", "-email", "role", "-role", "created_at", "-created_at"}
    order = sort if sort in allowed_sorts else "created_at"
    everyone = QuerySet(User).order_by(order).all()

    counts: dict[str, int] = {"": len(everyone)}
    for r in ROLE_HIERARCHY:
        counts[r] = sum(1 for u in everyone if u.role == r)

    filtered = [u for u in everyone if not role or u.role == role]
    needle = search.strip().lower()
    if needle:
        filtered = [
            u for u in filtered
            if needle in (u.name or "").lower()
            or needle in (u.email or "").lower()
            or needle in (u.user_login or "").lower()
        ]

    total = len(filtered)
    page = max(1, page)
    per_page = max(1, min(100, per_page))
    sliced = filtered[(page - 1) * per_page: page * per_page]

    post_counts: dict[int, int] = {}
    for p in QuerySet(Post).filter(content_type="post").all():
        post_counts[p.author_id] = post_counts.get(p.author_id, 0) + 1

    return sliced, total, counts, post_counts


# ── Password reset & email change verification ────────────────────────────────

def _find_user_by_identifier(identifier: str) -> User | None:
    ident = (identifier or "").strip().lower()
    if not ident:
        return None
    u = QuerySet(User).filter(email=ident).first()
    if u:
        return u
    return QuerySet(User).filter(user_login=ident).first()


def _hash_token(raw_token: str) -> str:
    import hashlib
    return hashlib.sha256((raw_token or "").encode("utf-8")).hexdigest()


def request_password_reset(
    identifier: str,
    *,
    base_url: str = "",
    expires_seconds: int = 3600,
) -> str | None:
    """
    Create a single-use expiring password reset token (stored hashed in
    user_activation_key) and email the reset link. Returns raw token if sent,
    or None if no active user matches (anti-enumeration).
    """
    import secrets
    import time
    from urllib.parse import quote
    from blocks.mail import send_mail

    user = _find_user_by_identifier(identifier)
    if user is None or not user.active:
        return None

    raw_token = secrets.token_urlsafe(32)
    expires_ts = int(time.time()) + max(60, int(expires_seconds))
    user.user_activation_key = f"{expires_ts}:{_hash_token(raw_token)}"
    user.save()

    prefix = base_url.rstrip("/")
    login_q = quote(user.user_login or user.email, safe="")
    reset_url = f"{prefix}/reset-password?key={quote(raw_token, safe='')}&login={login_q}"
    send_mail(
        user.email,
        "Password Reset Request",
        (
            f"Hello {user.display_name or user.name},\n\n"
            f"A password reset was requested for your account.\n"
            f"Reset your password here (valid for {max(1, expires_seconds // 60)} minutes):\n\n"
            f"{reset_url}\n\n"
            f"If you did not request this, you can safely ignore this email."
        ),
    )
    return raw_token


def verify_reset_token(identifier: str, raw_token: str) -> User | None:
    """Verify a password reset token using constant-time digest comparison."""
    import hmac
    import time

    if not raw_token:
        return None
    user = _find_user_by_identifier(identifier)
    if user is None or not user.active:
        return None
    stored = user.user_activation_key or ""
    if ":" not in stored:
        return None
    exp_str, _, expected_hash = stored.partition(":")
    try:
        expires_ts = int(exp_str)
    except ValueError:
        return None
    if int(time.time()) > expires_ts:
        return None
    if not hmac.compare_digest(_hash_token(raw_token), expected_hash):
        return None
    return user


def reset_password(
    identifier: str,
    raw_token: str,
    new_password: str,
    *,
    allow_weak_password: bool = False,
) -> User:
    """Validate token & new password, persist new hash, clear token, revoke sessions."""
    user = verify_reset_token(identifier, raw_token)
    if user is None:
        raise AuthError("This password reset link is invalid or has expired.")
    try:
        validate_password(new_password, allow_weak=allow_weak_password)
    except ValueError as exc:
        raise AuthError(str(exc)) from exc
    user.password = hash_password(new_password)
    user.user_activation_key = ""
    user.save()
    sessions.delete_for_user(user.id)
    from cookie.hooks import hooks
    hooks.run_hook("auth.password_reset", user=user)
    return user


def get_pending_email_change(user_id: int) -> dict | None:
    import json
    import time
    from database.meta import delete_meta, get_meta

    raw = get_meta("user", user_id, "_pending_email_change")
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict) or int(time.time()) > int(data.get("expires", 0)):
        delete_meta("user", user_id, "_pending_email_change")
        return None
    return data


def cancel_email_change(user_id: int) -> None:
    from database.meta import delete_meta
    delete_meta("user", user_id, "_pending_email_change")


def request_email_change(
    user: User,
    new_email: str,
    *,
    base_url: str = "",
    expires_seconds: int = 86400,
) -> str:
    """Store a pending email change token in usermeta and email the confirmation link."""
    import json
    import secrets
    import time
    from urllib.parse import quote
    from blocks.mail import send_mail
    from database.meta import update_meta

    cleaned = (new_email or "").strip().lower()
    if not cleaned or "@" not in cleaned:
        raise AuthError("Enter a valid email address.")
    dup = QuerySet(User).filter(email=cleaned).first()
    if dup and dup.id != user.id:
        raise AuthError("That email address is already in use.")

    raw_token = secrets.token_urlsafe(32)
    payload = {
        "new_email": cleaned,
        "token_hash": _hash_token(raw_token),
        "expires": int(time.time()) + max(60, int(expires_seconds)),
    }
    update_meta("user", user.id, "_pending_email_change", json.dumps(payload))

    verify_url = f"{base_url.rstrip('/')}/account/verify-email?token={quote(raw_token, safe='')}"
    send_mail(
        cleaned,
        "Confirm Your New Email Address",
        (
            f"Hello {user.display_name or user.name},\n\n"
            f"Please confirm changing your account email to {cleaned} by visiting:\n\n"
            f"{verify_url}\n\n"
            f"If you did not request this change, ignore this message."
        ),
    )
    return raw_token


def confirm_email_change(user_id: int, raw_token: str) -> User:
    """Verify pending email token and apply the new email atomically."""
    import hmac
    from database.meta import delete_meta

    pending = get_pending_email_change(user_id)
    if not pending or not raw_token:
        raise AuthError("Email verification link is invalid or has expired.")
    if not hmac.compare_digest(_hash_token(raw_token), pending.get("token_hash", "")):
        raise AuthError("Email verification link is invalid or has expired.")
    new_email = pending["new_email"]
    dup = QuerySet(User).filter(email=new_email).first()
    if dup and dup.id != user_id:
        delete_meta("user", user_id, "_pending_email_change")
        raise AuthError("That email address is now in use by another account.")
    user = QuerySet(User).get(id=user_id)
    user.email = new_email
    user.save()
    delete_meta("user", user_id, "_pending_email_change")
    sessions.update_for_user(user_id, email=new_email)
    return user
