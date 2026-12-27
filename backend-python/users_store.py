"""Persistencia de cuentas de usuario."""

from datetime import datetime, timedelta, timezone
import time
from typing import Optional

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, PyMongoError

from auth import current_session_version_claim, legacy_subject_reserved, remember_account_session_version
from db import PersistentStorageUnavailable, get_db, persistent_storage_required

COLLECTION = "users"
_memory_users: dict[str, dict] = {}
_last_activity_write_monotonic: dict[str, float] = {}
_ACTIVITY_WRITE_INTERVAL_S = 30.0
_USER_EXISTENCE_CACHE_TTL_S = 30.0
_PRESENCE_SESSION_TTL_S = 150
_PRESENCE_SESSION_RETENTION_S = 15 * 60
_PRESENCE_PRUNE_INTERVAL_S = 10 * 60
# timestamp, exists, session_version. Conservamos el nombre histórico porque
# tests/herramientas limpian esta caché entre escenarios.
_user_existence_cache: dict[str, tuple[float, bool, int]] = {}
_last_presence_prune_monotonic: dict[str, float] = {}


def session_version(user: Optional[dict]) -> int:
    """Versión de sesión saneada; cuentas legacy sin campo son versión 0."""
    try:
        value = int((user or {}).get("session_version", 0))
    except (TypeError, ValueError):
        return 0
    return max(0, value)


def _parse_presence_time(raw):
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _latest_live_presence_session(sessions, *, now=None, ttl_seconds: int = _PRESENCE_SESSION_TTL_S):
    """Devuelve la sesión de presencia viva más reciente, si existe."""
    if not isinstance(sessions, dict):
        return None
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=max(1, int(ttl_seconds)))
    candidates = []
    for session_id, row in sessions.items():
        if not isinstance(row, dict):
            continue
        parsed = _parse_presence_time(row.get("last_activity"))
        if parsed is None or parsed < cutoff:
            continue
        candidates.append((parsed, str(session_id), row))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    parsed, session_id, row = candidates[0]
    return session_id, parsed, row


def _stale_presence_sessions(sessions, *, now=None, retention_seconds: int = _PRESENCE_SESSION_RETENTION_S):
    """Devuelve ids+timestamps de sesiones claramente caducadas.

    Separamos retención de presencia (15 min) del TTL de online (150 s): una
    pestaña que dejó de reportar deja de contar enseguida, pero damos margen
    antes de borrar su registro para tolerar suspensiones/cierres bruscos. El
    timestamp devuelto permite hacer un `$unset` condicional y no borrar una
    sesión que haya revivido entre la lectura y la limpieza.
    """
    if not isinstance(sessions, dict):
        return []
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=max(_PRESENCE_SESSION_TTL_S + 1, int(retention_seconds)))
    stale = []
    for session_id, row in sessions.items():
        if not isinstance(row, dict):
            stale.append((str(session_id), None))
            continue
        raw = row.get("last_activity")
        parsed = _parse_presence_time(raw)
        if parsed is None or parsed < cutoff:
            stale.append((str(session_id), raw))
    return stale


def _prune_memory_presence_sessions(user: dict, *, now=None) -> None:
    sessions = user.get("presence_sessions")
    if not isinstance(sessions, dict):
        return
    for session_id, _raw in _stale_presence_sessions(sessions, now=now):
        sessions.pop(session_id, None)
    if not sessions:
        user.pop("presence_sessions", None)


class UserAlreadyExists(RuntimeError):
    """La creación perdió una carrera contra otro registro del mismo username."""


class ReservedIdentityName(RuntimeError):
    """ShadowOps ID owns this staging profile; legacy writes cannot claim it."""


class UserEmailAlreadyExists(RuntimeError):
    """El email ya pertenece a otra cuenta (incluida una carrera concurrente)."""


_email_index_ready = False


async def _ensure_email_index(col) -> None:
    """Índice único parcial: cuentas legacy sin email siguen siendo válidas."""
    global _email_index_ready
    if _email_index_ready or col is None:
        return
    try:
        await col.create_index(
            [("email", 1)],
            unique=True,
            partialFilterExpression={"email": {"$type": "string"}},
            name="uniq_recovery_email",
        )
    except PyMongoError as exc:
        raise PersistentStorageUnavailable("No se pudo preparar el índice de emails.") from exc
    _email_index_ready = True


async def _get_collection():
    db = await get_db()
    if db is not None:
        return db[COLLECTION]
    if persistent_storage_required():
        raise PersistentStorageUnavailable("MongoDB no está disponible para usuarios.")
    return None


async def get_user(username: str) -> Optional[dict]:
    if legacy_subject_reserved(username):
        return None
    col = await _get_collection()
    if col is not None:
        try:
            doc = await col.find_one({"_id": username})
        except PyMongoError as exc:
            raise PersistentStorageUnavailable("MongoDB no está disponible para usuarios.") from exc
        if doc:
            doc.pop("_id", None)
            doc["username"] = username
            remember_account_session_version(session_version(doc))
        return doc
    user = _memory_users.get(username)
    if user is not None:
        remember_account_session_version(session_version(user))
    return user


async def create_user(username: str, password_hash: str, email: str | None = None) -> dict:
    if legacy_subject_reserved(username):
        raise ReservedIdentityName(username)
    created_at = datetime.now(timezone.utc).isoformat()
    doc = {
        "username": username,
        "password_hash": password_hash,
        "session_version": 0,
        "created_at": created_at,
        "last_activity": created_at,
    }
    if email:
        doc["email"] = email
    col = await _get_collection()
    if col is not None:
        if email:
            await _ensure_email_index(col)
        try:
            stored = {
                "_id": username,
                "password_hash": password_hash,
                "session_version": 0,
                "created_at": created_at,
                "last_activity": created_at,
            }
            if email:
                stored["email"] = email
            await col.insert_one(stored)
        except DuplicateKeyError as exc:
            # Puede ser username o email; distinguimos para dar un 409 útil.
            if email and await col.find_one({"email": email}, {"_id": 1}):
                raise UserEmailAlreadyExists(email) from exc
            raise UserAlreadyExists(username) from exc
        except PyMongoError as exc:
            raise PersistentStorageUnavailable("MongoDB no está disponible para usuarios.") from exc
    else:
        _memory_users[username] = doc
    _user_existence_cache[username] = (time.monotonic(), True, 0)
    remember_account_session_version(0)
    return doc


async def get_auth_state(username: str, *, force: bool = False) -> tuple[bool, int]:
    """Comprueba existencia + versión de sesión con una sola caché corta.

    El cambio de contraseña actualiza esta caché inmediatamente, de modo que la
    revocación de JWT antiguos no queda esperando al TTL. Tras un reinicio, la
    primera request vuelve a consultar Mongo y reconstruye el estado.
    """
    if legacy_subject_reserved(username):
        return False, 0
    now = time.monotonic()
    cached = _user_existence_cache.get(username)
    if not force and cached and now - cached[0] < _USER_EXISTENCE_CACHE_TTL_S:
        exists, version = cached[1], cached[2]
        if exists:
            remember_account_session_version(version)
        return exists, version

    col = await _get_collection()
    if col is not None:
        try:
            doc = await col.find_one({"_id": username}, {"_id": 1, "session_version": 1})
        except PyMongoError as exc:
            raise PersistentStorageUnavailable("MongoDB no está disponible para usuarios.") from exc
        exists = doc is not None
        version = session_version(doc)
    else:
        user = _memory_users.get(username)
        exists = user is not None
        version = session_version(user)

    _user_existence_cache[username] = (now, exists, version)
    if exists:
        remember_account_session_version(version)
    return exists, version


async def user_exists(username: str, *, force: bool = False) -> bool:
    """Existencia de cuenta y, si hay JWT en contexto, versión de sesión válida."""
    exists, version = await get_auth_state(username, force=force)
    if not exists:
        return False
    claim = current_session_version_claim()
    return claim is None or claim == version


async def delete_user(username: str) -> bool:
    """Elimina la cuenta persistida y limpia su estado de actividad local."""
    if legacy_subject_reserved(username):
        raise ReservedIdentityName(username)
    col = await _get_collection()
    if col is not None:
        try:
            result = await col.delete_one({"_id": username})
            existed = result.deleted_count > 0
        except PyMongoError as exc:
            raise PersistentStorageUnavailable("MongoDB no está disponible para usuarios.") from exc
    else:
        existed = _memory_users.pop(username, None) is not None

    _last_activity_write_monotonic.pop(username, None)
    _user_existence_cache[username] = (time.monotonic(), False, 0)
    return existed


async def get_user_by_email(email: str) -> Optional[dict]:
    col = await _get_collection()
    if col is not None:
        try:
            doc = await col.find_one({"email": email})
        except PyMongoError as exc:
            raise PersistentStorageUnavailable("MongoDB no está disponible para usuarios.") from exc
        if doc:
            username = doc.pop("_id", None)
            if legacy_subject_reserved(username):
                return None
            doc["username"] = username
        return doc
    for username, user in _memory_users.items():
        if user.get("email") == email and not legacy_subject_reserved(username):
            return {**user, "username": username}
    return None


async def update_email(username: str, email: str | None) -> None:
    if legacy_subject_reserved(username):
        raise ReservedIdentityName(username)
    col = await _get_collection()
    if col is not None:
        if email:
            await _ensure_email_index(col)
        try:
            if email:
                await col.update_one({"_id": username}, {"$set": {"email": email}})
            else:
                await col.update_one({"_id": username}, {"$unset": {"email": ""}})
        except DuplicateKeyError as exc:
            raise UserEmailAlreadyExists(email or "") from exc
        except PyMongoError as exc:
            raise PersistentStorageUnavailable("MongoDB no está disponible para usuarios.") from exc
        return
    user = _memory_users.get(username)
    if user is None:
        return
    if email:
        user["email"] = email
    else:
        user.pop("email", None)


async def update_password(username: str, password_hash: str) -> Optional[int]:
    """Cambia contraseña y avanza la versión que revoca JWT anteriores."""
    if legacy_subject_reserved(username):
        raise ReservedIdentityName(username)
    col = await _get_collection()
    if col is not None:
        try:
            doc = await col.find_one_and_update(
                {"_id": username},
                {"$set": {"password_hash": password_hash}, "$inc": {"session_version": 1}},
                projection={"session_version": 1},
                return_document=ReturnDocument.AFTER,
            )
        except PyMongoError as exc:
            raise PersistentStorageUnavailable("MongoDB no está disponible para usuarios.") from exc
        if not doc:
            _user_existence_cache[username] = (time.monotonic(), False, 0)
            return None
        version = session_version(doc)
        _user_existence_cache[username] = (time.monotonic(), True, version)
        remember_account_session_version(version)
        return version

    user = _memory_users.get(username)
    if user is None:
        _user_existence_cache[username] = (time.monotonic(), False, 0)
        return None
    user["password_hash"] = password_hash
    user["session_version"] = session_version(user) + 1
    version = session_version(user)
    _user_existence_cache[username] = (time.monotonic(), True, version)
    remember_account_session_version(version)
    return version


USER_OVERVIEW_FIELDS = (
    "created_at",
    "current_activity",
    "client_release",
    "last_client_ip",
    "last_client_country",
    "last_activity",
    "last_login",
    "presence_online",
    "is_foreground",
    "foreground_updated_at",
)


def _user_overview(username: str, user: dict | None) -> dict:
    source = user or {}
    return {
        "username": username,
        **{field: source.get(field) for field in USER_OVERVIEW_FIELDS if field in source},
    }


async def list_user_overview() -> list[dict]:
    """Carga en una sola query los campos que necesita el listado de Admin."""
    col = await _get_collection()
    if col is not None:
        projection = {"_id": 1, **{field: 1 for field in USER_OVERVIEW_FIELDS}}
        try:
            cursor = col.find({}, projection)
            return [_user_overview(str(doc.get("_id")), doc) async for doc in cursor]
        except PyMongoError as exc:
            raise PersistentStorageUnavailable("MongoDB no está disponible para listar usuarios.") from exc
    return [_user_overview(username, user) for username, user in _memory_users.items()]


async def list_usernames() -> list[str]:
    col = await _get_collection()
    if col is not None:
        try:
            cursor = col.find({}, {"_id": 1})
            return [doc["_id"] async for doc in cursor]
        except PyMongoError as exc:
            raise PersistentStorageUnavailable("MongoDB no está disponible para usuarios.") from exc
    return list(_memory_users.keys())


async def update_client_country(username: str, country: str) -> None:
    """Completa sólo el país de la última IP, sin crear historial de red."""
    normalized = str(country or "").strip().upper()
    if len(normalized) != 2:
        return
    col = await _get_collection()
    if col is not None:
        try:
            await col.update_one({"_id": username}, {"$set": {"last_client_country": normalized}})
        except PyMongoError as exc:
            raise PersistentStorageUnavailable("MongoDB no está disponible para usuarios.") from exc
        return
    user = _memory_users.get(username)
    if user is not None:
        user["last_client_country"] = normalized

async def count_online_users(
    *,
    window_seconds: int = 150,
    exclude_usernames: set[str] | None = None,
    exclude_all: bool = False,
) -> int:
    """Cuenta sesiones con actividad reciente sin exponer identidades.

    ``online`` y ``foreground`` son conceptos distintos: el heartbeat de
    presencia mantiene ``last_activity`` cada 120 s, mientras que
    ``is_foreground`` sólo describe si la pestaña estaba visible en el último
    reporte. El contador público debe usar la misma semántica de ``online``
    que Admin (actividad <= 150 s) y no desaparecer al mandar una pestaña al
    segundo plano.

    Los admins se pueden excluir en la propia consulta para no depender del
    usuario que esté mirando Home ni hacer restas ciegas.
    """
    if exclude_all:
        return 0

    excluded = {str(name).strip().lower() for name in (exclude_usernames or set()) if str(name).strip() and name != "*"}
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=max(1, int(window_seconds)))
    cutoff_iso = cutoff.isoformat()
    col = await _get_collection()
    if col is not None:
        query: dict = {"last_activity": {"$gte": cutoff_iso}, "presence_online": {"$ne": False}}
        if excluded:
            query["_id"] = {"$nin": sorted(excluded)}
        try:
            return int(await col.count_documents(query))
        except PyMongoError as exc:
            raise PersistentStorageUnavailable("MongoDB no está disponible para contar presencia.") from exc

    count = 0
    for username, user in _memory_users.items():
        if str(username).lower() in excluded:
            continue
        if user.get("presence_online") is False:
            continue
        raw = user.get("last_activity")
        if not raw:
            continue
        try:
            parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            if parsed.astimezone(timezone.utc) >= cutoff:
                count += 1
        except (TypeError, ValueError):
            continue
    return count


async def mark_logged_out(username: str, *, session_id: str | None = None) -> str:
    """Cierra la presencia del contexto que hace logout.

    Con una ``session_id`` sólo retiramos esa sesión de navegador. Si el mismo
    usuario sigue vivo en otro dispositivo/contexto, permanece online. Clientes
    legacy sin id conservan el comportamiento histórico de logout global.
    """
    value = datetime.now(timezone.utc).isoformat()
    col = await _get_collection()
    if col is not None:
        try:
            if session_id:
                await col.update_one({"_id": username}, {"$unset": {f"presence_sessions.{session_id}": ""}})
                doc = await col.find_one({"_id": username}, {"presence_sessions": 1}) or {}
                latest = _latest_live_presence_session(doc.get("presence_sessions"))
                if latest:
                    _, parsed, row = latest
                    fields = {
                        "presence_online": True,
                        "last_activity": parsed.isoformat(),
                        "is_foreground": bool(row.get("foreground")),
                        "foreground_updated_at": row.get("foreground_updated_at") or parsed.isoformat(),
                    }
                    if row.get("activity"):
                        fields["current_activity"] = row.get("activity")
                    if row.get("release"):
                        fields["client_release"] = row.get("release")
                else:
                    fields = {"presence_online": False, "is_foreground": False, "foreground_updated_at": value}
                await col.update_one({"_id": username}, {"$set": fields})
            else:
                await col.update_one(
                    {"_id": username},
                    {"$set": {"presence_online": False, "is_foreground": False, "foreground_updated_at": value}},
                )
        except PyMongoError as exc:
            raise PersistentStorageUnavailable("MongoDB no está disponible para usuarios.") from exc
    else:
        user = _memory_users.get(username)
        if user is not None:
            if session_id:
                sessions = user.get("presence_sessions")
                if isinstance(sessions, dict):
                    sessions.pop(session_id, None)
                latest = _latest_live_presence_session(sessions)
                if latest:
                    _, parsed, row = latest
                    user["presence_online"] = True
                    user["last_activity"] = parsed.isoformat()
                    user["is_foreground"] = bool(row.get("foreground"))
                    user["foreground_updated_at"] = row.get("foreground_updated_at") or parsed.isoformat()
                    if row.get("activity"):
                        user["current_activity"] = row.get("activity")
                    if row.get("release"):
                        user["client_release"] = row.get("release")
                else:
                    user["presence_online"] = False
                    user["is_foreground"] = False
                    user["foreground_updated_at"] = value
            else:
                user["presence_online"] = False
                user["is_foreground"] = False
                user["foreground_updated_at"] = value
    _last_activity_write_monotonic.pop(username, None)
    return value


async def touch_last_activity(
    username: str,
    *,
    force: bool = False,
    activity: str | None = None,
    foreground: bool | None = None,
    release: str | None = None,
    client_ip: str | None = None,
    client_country: str | None = None,
    session_id: str | None = None,
) -> str:
    """Actualiza la última actividad con coalescing para no martillear Mongo.

    Cada request autenticada puede pasar por aquí, pero una cuenta activa escribe
    como máximo una vez cada 30 segundos por proceso. La presencia del panel de
    admin es deliberadamente aproximada: sirve para saber si alguien está usando
    la app, no pretende ser un websocket de presencia en tiempo real.
    """
    now_mono = time.monotonic()
    previous = _last_activity_write_monotonic.get(username)
    if not force and previous is not None and now_mono - previous < _ACTIVITY_WRITE_INTERVAL_S:
        return ""

    value = datetime.now(timezone.utc).isoformat()
    col = await _get_collection()
    if col is not None:
        try:
            fields = {"last_activity": value, "presence_online": True}
            if activity:
                fields["current_activity"] = activity
            if foreground is not None:
                fields["is_foreground"] = bool(foreground)
                fields["foreground_updated_at"] = value
            if release:
                fields["client_release"] = release
            if client_ip:
                fields["last_client_ip"] = str(client_ip)[:64]
            if client_country:
                fields["last_client_country"] = str(client_country)[:2].upper()
            if session_id:
                prefix = f"presence_sessions.{session_id}"
                fields[f"{prefix}.last_activity"] = value
                if activity:
                    fields[f"{prefix}.activity"] = activity
                if foreground is not None:
                    fields[f"{prefix}.foreground"] = bool(foreground)
                    fields[f"{prefix}.foreground_updated_at"] = value
                if release:
                    fields[f"{prefix}.release"] = release
            # `force=True` se usa en login (y tras reset, que también entrega
            # sesión nueva). Guardamos un ancla de último acceso además del
            # heartbeat para que cuentas legacy nunca vuelvan a quedar como
            # “Sin actividad” por carecer del campo histórico.
            if force:
                fields["last_login"] = value
            result = await col.update_one({"_id": username}, {"$set": fields})
        except PyMongoError as exc:
            raise PersistentStorageUnavailable("MongoDB no está disponible para usuarios.") from exc
        # Tokens válidos de cuentas borradas no deberían recrear usuarios.
        if result.matched_count == 0:
            return value

        # Un cierre de pestaña puede ser asesinado por el navegador antes de
        # que llegue `/auth/logout`. Esas ids ya no cuentan como online por el
        # TTL, pero sin limpieza acabarían creciendo para siempre en el doc de
        # usuario. Podamos como máximo cada 10 min/proceso y con CAS sobre el
        # timestamp observado para no borrar una pestaña que haya revivido
        # entre la lectura y el `$unset`.
        prune_previous = _last_presence_prune_monotonic.get(username)
        if session_id and (prune_previous is None or now_mono - prune_previous >= _PRESENCE_PRUNE_INTERVAL_S):
            try:
                doc = await col.find_one({"_id": username}, {"presence_sessions": 1}) or {}
                for stale_id, stale_raw in _stale_presence_sessions(doc.get("presence_sessions")):
                    path = f"presence_sessions.{stale_id}"
                    if stale_raw is None:
                        guard = {f"{path}.last_activity": {"$exists": False}}
                    else:
                        guard = {f"{path}.last_activity": stale_raw}
                    await col.update_one({"_id": username, **guard}, {"$unset": {path: ""}})
            except PyMongoError:
                # La escritura de presencia principal ya salió bien. La poda
                # es mantenimiento best-effort y no debe convertir un
                # heartbeat sano en un 503.
                pass
            finally:
                _last_presence_prune_monotonic[username] = now_mono
    else:
        user = _memory_users.get(username)
        if user is not None:
            user["last_activity"] = value
            user["presence_online"] = True
            if activity:
                user["current_activity"] = activity
            if foreground is not None:
                user["is_foreground"] = bool(foreground)
                user["foreground_updated_at"] = value
            if release:
                user["client_release"] = release
            if client_ip:
                user["last_client_ip"] = str(client_ip)[:64]
            if client_country:
                user["last_client_country"] = str(client_country)[:2].upper()
            if session_id:
                sessions = user.setdefault("presence_sessions", {})
                row = sessions.setdefault(session_id, {})
                row["last_activity"] = value
                if activity:
                    row["activity"] = activity
                if foreground is not None:
                    row["foreground"] = bool(foreground)
                    row["foreground_updated_at"] = value
                if release:
                    row["release"] = release
                _prune_memory_presence_sessions(user)
            if force:
                user["last_login"] = value

    _last_activity_write_monotonic[username] = now_mono
    return value
