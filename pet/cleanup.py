"""Safety-first storage cleanup engine for Lilly.

Safety model
------------
- Explicit allowlist only. There is no blocklist-based "clean everything" mode.
- Configured roots are expanded, resolved, and validated before any scan/delete.
- Personal folders (Documents/Desktop/Downloads/Pictures/Videos/Music/OneDrive,
  etc.) are always refused, even if they appear in config.
- Every candidate path is resolved with Path.resolve()/os.path.realpath and must
  remain inside an allowed root. Paths outside allowed roots are refused.
- Symlinks, junctions, and other reparse points below an allowed root are
  refused (GetFileAttributesW FILE_ATTRIBUTE_REPARSE_POINT on Windows, plus
  Path.is_symlink()) to avoid following links into unintended locations.
- scan() never deletes anything; it only reports candidates.
- clean() only deletes paths that came from a prior scan plan and are
  revalidated (allowlist + age + reparse checks). Arbitrary paths are not
  accepted.
- Browser cache scanning only considers files under */Cache/* or */cache2/*.
  Cookies, history, passwords, and other profile files are never touched.
- Recycle Bin is handled via read-only SHQueryRecycleBinW for scan and
  SHEmptyRecycleBinW for clean; item paths are not enumerated.
- No elevation/admin actions. Errors are caught and recorded; cleanup continues.
"""

from __future__ import annotations

import ctypes
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Windows reparse point attribute.
FILE_ATTRIBUTE_REPARSE_POINT = 0x0400
INVALID_FILE_ATTRIBUTES = 0xFFFFFFFF

# SHEmptyRecycleBinW flags.
SHERB_NOCONFIRMATION = 0x00000001
SHERB_NOPROGRESS = 0x00000002
SHERB_NOSOUND = 0x00000004

# Sentinel label used for the Recycle Bin category.
RECYCLE_BIN_LABEL = "<Recycle Bin>"

# Personal/user-content folders that must never be cleaned.
FORBIDDEN_PERSONAL_NAMES = {
    "documents",
    "desktop",
    "downloads",
    "pictures",
    "videos",
    "music",
    "onedrive",
    "my documents",
    "my pictures",
    "my videos",
    "my music",
}


@dataclass(frozen=True)
class _AllowedRoot:
    name: str
    path: Path
    kind: str  # "tree" or "browser_cache"


def _is_windows() -> bool:
    return os.name == "nt"


def _expand_path(raw: str) -> Path:
    """Expand %VARS%, ~, and return a Path (not resolved)."""
    expanded = os.path.expandvars(os.path.expanduser(str(raw)))
    return Path(expanded)


def _real_path(path: Path) -> Path:
    """Resolve a path using os.path.realpath and Path.resolve semantics."""
    # os.path.realpath gives a stable absolute path; Path.resolve normalizes.
    return Path(os.path.realpath(str(path))).resolve()


def _get_file_attributes(path: Path) -> int | None:
    """Return Windows file attributes or None if unavailable."""
    if not _is_windows():
        return None
    try:
        windll = getattr(ctypes, "windll", None)
        if windll is None:
            return None
        GetFileAttributesW = windll.kernel32.GetFileAttributesW
        GetFileAttributesW.argtypes = [ctypes.c_wchar_p]
        GetFileAttributesW.restype = ctypes.c_uint32
        attrs = int(GetFileAttributesW(str(path)))
        if attrs == INVALID_FILE_ATTRIBUTES:
            return None
        return attrs
    except Exception:
        return None


def _is_reparse_point(path: Path) -> bool:
    """Detect symlinks/junctions/reparse points safely."""
    try:
        if path.is_symlink():
            return True
    except OSError:
        # If we cannot inspect it, treat as suspicious.
        return True
    attrs = _get_file_attributes(path)
    if attrs is None:
        # On non-Windows or when attributes unavailable, rely on is_symlink().
        return False
    return bool(attrs & FILE_ATTRIBUTE_REPARSE_POINT)


def _path_is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _forbidden_personal_paths() -> list[Path]:
    """Known personal folders resolved for the current user/profile."""
    paths: list[Path] = []
    home = _real_path(Path.home())
    profile = _expand_path("%USERPROFILE%")
    candidates = [home]
    if str(profile):
        try:
            candidates.append(_real_path(profile))
        except Exception:
            pass
    seen: set[str] = set()
    for base in candidates:
        key = str(base).lower()
        if key in seen:
            continue
        seen.add(key)
        for name in ("Documents", "Desktop", "Downloads", "Pictures", "Videos", "Music", "OneDrive"):
            paths.append(_real_path(base / name))
    # Also respect Windows-known env vars when present.
    for env_name in ("OneDrive", "OneDriveCommercial", "OneDriveConsumer"):
        val = os.environ.get(env_name)
        if val:
            try:
                paths.append(_real_path(_expand_path(val)))
            except Exception:
                pass
    return paths


def _is_forbidden_personal(path: Path) -> bool:
    """True if path is or is inside a known personal folder."""
    resolved = _real_path(path)
    name = resolved.name.lower()
    if name in FORBIDDEN_PERSONAL_NAMES:
        # A root literally named like a personal folder is suspicious.
        return True
    for forbidden in _forbidden_personal_paths():
        if resolved == forbidden or _path_is_relative_to(resolved, forbidden):
            return True
    # Also refuse common profile-root personal names even when localized names differ.
    # e.g. C:\Users\<user>\Desktop
    parts = [p.lower() for p in resolved.parts]
    if any(p in FORBIDDEN_PERSONAL_NAMES for p in parts):
        # Only treat as forbidden when it looks like a profile personal folder.
        # This catches C:\Users\name\Documents\... style paths.
        for i, part in enumerate(parts):
            if part in {"users", "home"} and i + 2 < len(parts):
                if parts[i + 2] in FORBIDDEN_PERSONAL_NAMES:
                    return True
            if part in FORBIDDEN_PERSONAL_NAMES:
                # Conservative: refuse any path segment matching known personal folder names.
                return True
    return False


def _has_reparse_in_path(path: Path, root: Path) -> bool:
    """Check root..path components for reparse points/symlinks.

    The root itself is allowed to be a normal directory; components below it
    are checked. If the root is a reparse point, it is treated as suspicious.
    """
    resolved_root = _real_path(root)
    resolved_path = _real_path(path)
    if not _path_is_relative_to(resolved_path, resolved_root):
        return True
    # Check root and each descendant component.
    try:
        rel = resolved_path.relative_to(resolved_root)
    except ValueError:
        return True
    current = resolved_root
    # Check the root itself too; a reparse root is unsafe.
    if _is_reparse_point(current):
        return True
    for part in rel.parts:
        current = current / part
        # Use the non-resolved join for attribute checks where possible, but
        # also guard against a component that is a symlink.
        if _is_reparse_point(current):
            return True
        # If realpath diverges from lexical join, a link was traversed.
        try:
            if _real_path(current) != current.resolve():
                # resolve() may normalize differently; compare realpath forms.
                pass
        except OSError:
            return True
        try:
            real_current = _real_path(current)
            expected = _real_path(resolved_root / Path(*rel.parts[: rel.parts.index(part) + 1]))
            if real_current != expected:
                return True
        except Exception:
            return True
    return False


_FORBIDDEN_CACHE_NAMES = {
    "cookies",
    "cookie",
    "history",
    "login data",
    "logins.json",
    "key3.db",
    "key4.db",
    "passwords",
    "password",
    "web data",
    "places.sqlite",
    "formhistory.sqlite",
}


def _is_under_cache_subpath(path: Path, root: Path) -> bool:
    """Allow only browser cache data under */Cache/* or */cache2/*.

    Cookies, history, password stores and profile databases are refused even
    if a misplaced file appears inside a cache directory.
    """
    try:
        rel = _real_path(path).relative_to(_real_path(root))
    except ValueError:
        return False
    parts = [p.lower() for p in rel.parts]
    if any(part in _FORBIDDEN_CACHE_NAMES for part in parts):
        return False
    # Must be inside a Cache/cache2 directory, not the directory entry itself.
    for part in parts[:-1]:
        if part in {"cache", "cache2"}:
            return True
    return False
def _coerce_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    return default


def _coerce_int(value: Any, default: int, minimum: int = 0) -> int:
    try:
        n = int(value)
    except Exception:
        return default
    return n if n >= minimum else default


def _safe_stat(path: Path) -> os.stat_result | None:
    try:
        return path.lstat()
    except OSError:
        return None


def _is_file_like(st: os.stat_result) -> bool:
    # Skip directories and special files; clean regular files only.
    import stat as stat_mod

    return stat_mod.S_ISREG(st.st_mode)


class CleanupManager:
    """Safety-first cleanup manager.

    The manager only scans/deletes within explicit allowlisted roots from config.
    It is designed to fail closed: suspicious or unresolvable paths are skipped.
    """

    def __init__(self, config: dict, root: Path | None = None):
        self._config = config if isinstance(config, dict) else {}
        self._root = _real_path(Path(root) if root else Path(__file__).resolve().parents[1])
        cleanup = self._config.get("cleanup")
        self._cleanup = cleanup if isinstance(cleanup, dict) else {}

        self._enabled = _coerce_bool(self._cleanup.get("enabled"), False)
        self._min_file_age_hours = _coerce_int(self._cleanup.get("min_file_age_hours"), 24, minimum=0)
        targets = self._cleanup.get("targets")
        targets = targets if isinstance(targets, dict) else {}
        self._targets = {
            "temp": _coerce_bool(targets.get("temp"), False),
            "recycle_bin": _coerce_bool(targets.get("recycle_bin"), False),
            "windows_temp": _coerce_bool(targets.get("windows_temp"), False),
            "browser_cache": _coerce_bool(targets.get("browser_cache"), False),
        }

        self._allowlist = self._load_allowlist(self._cleanup.get("allowlist"))
        self._log_path = self._root / "logs" / "cleanup.log"

    @property
    def enabled(self) -> bool:
        """Master switch from config['cleanup']['enabled']."""
        return self._enabled

    def _load_allowlist(self, raw: Any) -> list[_AllowedRoot]:
        roots: list[_AllowedRoot] = []
        if not isinstance(raw, list):
            return roots
        for item in raw:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip() or "unnamed"
            kind = str(item.get("kind") or "tree").strip().lower()
            if kind not in {"tree", "browser_cache"}:
                continue
            raw_path = item.get("path")
            if not isinstance(raw_path, str) or not raw_path.strip():
                continue
            try:
                expanded = _expand_path(raw_path)
                resolved = _real_path(expanded)
            except Exception:
                continue
            # Refuse personal folders even if explicitly configured.
            if _is_forbidden_personal(resolved):
                continue
            # Refuse non-existent/non-directory roots.
            try:
                if not resolved.exists() or not resolved.is_dir():
                    continue
            except OSError:
                continue
            # Refuse reparse-point roots.
            if _is_reparse_point(resolved):
                continue
            roots.append(_AllowedRoot(name=name, path=resolved, kind=kind))
        # De-duplicate by resolved path+kind.
        unique: list[_AllowedRoot] = []
        seen: set[tuple[str, str]] = set()
        for r in roots:
            key = (str(r.path).lower(), r.kind)
            if key in seen:
                continue
            seen.add(key)
            unique.append(r)
        return unique

    def _roots_for_category(self, category: str) -> list[_AllowedRoot]:
        kind = "browser_cache" if category == "browser_cache" else "tree"
        # Only use allowlist entries whose kind matches the category semantics.
        # temp/windows_temp use tree roots named/identified by config; we don't guess.
        return [r for r in self._allowlist if r.kind == kind and self._root_matches_category(r, category)]

    def _root_matches_category(self, root: _AllowedRoot, category: str) -> bool:
        """Map allowlist roots to target categories by conservative name matching.

        The config owns the allowlist; targets only enable categories. A root is
        considered for a category when its name matches the category or when the
        category is temp/windows_temp and the root kind is tree and the name is a
        common alias. This avoids scanning arbitrary allowlist entries.
        """
        name = root.name.strip().lower().replace("-", "_").replace(" ", "_")
        aliases = {
            "temp": {"temp", "tmp", "user_temp"},
            "windows_temp": {"windows_temp", "win_temp", "system_temp"},
            "browser_cache": {
                "browser_cache",
                "cache",
                "browsercache",
                "chrome_cache",
                "edge_cache",
                "firefox_cache",
            },
        }
        return name in aliases.get(category, {category})

    def is_allowed_path(self, path: Path) -> bool:
        """Return True only for safe, allowlisted, non-reparse paths.

        The path is resolved and must lie under a configured allowlist root.
        Any symlink/junction/reparse point in the path below the root is refused.
        Personal folders are always refused.
        """
        try:
            candidate = Path(path)
            resolved = _real_path(candidate)
        except Exception:
            return False

        if _is_forbidden_personal(resolved):
            return False

        # Must be under some allowlist root.
        for root in self._allowlist:
            try:
                if not _path_is_relative_to(resolved, root.path):
                    continue
            except Exception:
                continue
            # Refuse if any path component is a reparse point/symlink.
            if _has_reparse_in_path(resolved, root.path):
                return False
                # Safety boundary passed (inside allowlist root, no reparse, not personal).
            # Category-specific policy (e.g. browser_cache subpath) is enforced by scan/clean.
            return True
        return False

    def _age_allows(self, path: Path, now: float) -> bool:
        st = _safe_stat(path)
        if st is None:
            return False
        age_hours = (now - st.st_mtime) / 3600.0
        return age_hours >= float(self._min_file_age_hours)

    def _iter_tree_candidates(self, root: _AllowedRoot, category: str, now: float) -> tuple[list[dict[str, Any]], list[str]]:
        candidates: list[dict[str, Any]] = []
        warnings: list[str] = []
        root_path = root.path
        try:
            # os.walk with followlinks=False prevents symlink dir traversal.
            for dirpath, dirnames, filenames in os.walk(root_path, topdown=True, followlinks=False):
                current_dir = Path(dirpath)
                # Prune reparse/symlink directories so we never descend into them.
                kept_dirs: list[str] = []
                for d in dirnames:
                    full = current_dir / d
                    try:
                        if _is_reparse_point(full):
                            continue
                        if _is_forbidden_personal(_real_path(full)):
                            continue
                        if not self.is_allowed_path(full):
                            # It may be outside due to oddities; skip.
                            continue
                    except Exception:
                        continue
                    kept_dirs.append(d)
                dirnames[:] = kept_dirs

                for fname in filenames:
                    full = current_dir / fname
                    try:
                        if _is_reparse_point(full):
                            continue
                        if category == "browser_cache" and not _is_under_cache_subpath(full, root_path):
                            continue
                        if not self.is_allowed_path(full):
                            continue
                        st = _safe_stat(full)
                        if st is None or not _is_file_like(st):
                            continue
                        if (now - st.st_mtime) / 3600.0 < float(self._min_file_age_hours):
                            continue
                        candidates.append(
                            {
                                "path": str(_real_path(full)),
                                "bytes": int(st.st_size),
                                "category": category,
                            }
                        )
                    except OSError as exc:
                        warnings.append(f"{category}: skipped {full}: {exc}")
                    except Exception as exc:
                        warnings.append(f"{category}: skipped {full}: {exc}")
        except OSError as exc:
            warnings.append(f"{category}: could not scan {root_path}: {exc}")
        except Exception as exc:
            warnings.append(f"{category}: could not scan {root_path}: {exc}")
        return candidates, warnings
    def _scan_recycle_bin(self) -> tuple[dict[str, Any], list[str]]:
        """Return recycle bin stats using read-only SHQueryRecycleBinW."""
        warnings: list[str] = []
        info = {"bytes": 0, "files": 0, "paths": [RECYCLE_BIN_LABEL], "items": []}
        if not _is_windows():
            warnings.append("recycle_bin: not supported on this platform")
            return info, warnings
        try:
            windll = getattr(ctypes, "windll", None)
            if windll is None:
                warnings.append("recycle_bin: ctypes.windll unavailable")
                return info, warnings

            class SHQUERYRBINFO(ctypes.Structure):
                _fields_ = [
                    ("cbSize", ctypes.c_ulong),
                    ("i64Size", ctypes.c_longlong),
                    ("i64NumItems", ctypes.c_longlong),
                ]

            rbinfo = SHQUERYRBINFO()
            rbinfo.cbSize = ctypes.sizeof(SHQUERYRBINFO)
            # pszRootPath=None queries all recycle bins on all fixed drives.
            SHQueryRecycleBinW = windll.shell32.SHQueryRecycleBinW
            SHQueryRecycleBinW.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(SHQUERYRBINFO)]
            SHQueryRecycleBinW.restype = ctypes.c_long
            result = SHQueryRecycleBinW(None, ctypes.byref(rbinfo))
            if result != 0:
                # HRESULT non-zero means failure; report but do not raise.
                warnings.append(f"recycle_bin: SHQueryRecycleBinW failed (hr=0x{result & 0xFFFFFFFF:08X})")
                return info, warnings
            info["bytes"] = max(0, int(rbinfo.i64Size))
            info["files"] = max(0, int(rbinfo.i64NumItems))
        except Exception as exc:
            warnings.append(f"recycle_bin: query failed: {exc}")
        return info, warnings

    def scan(self) -> dict:
        """Scan allowlisted targets and return a deletion plan summary.

        This method NEVER deletes anything. It only reports files that are eligible
        for deletion under the safety rules (allowlist, age, reparse checks).
        """
        now = time.time()
        categories: dict[str, dict[str, Any]] = {
            "temp": {"bytes": 0, "files": 0, "paths": [], "items": []},
            "recycle_bin": {"bytes": 0, "files": 0, "paths": [], "items": []},
            "windows_temp": {"bytes": 0, "files": 0, "paths": [], "items": []},
            "browser_cache": {"bytes": 0, "files": 0, "paths": [], "items": []},
        }
        warnings: list[str] = []

        if not self._enabled:
            return {"categories": categories, "total_bytes": 0, "warnings": ["cleanup is disabled"]}

        for category in ("temp", "windows_temp", "browser_cache"):
            if not self._targets.get(category, False):
                continue
            roots = self._roots_for_category(category)
            if not roots:
                # No explicit allowlist root configured for this enabled target.
                continue
            seen_paths: set[str] = set()
            for root in roots:
                candidates, scan_warnings = self._iter_tree_candidates(root, category, now)
                warnings.extend(scan_warnings)
                for item in candidates:
                    p = item["path"]
                    key = p.lower()
                    if key in seen_paths:
                        continue
                    seen_paths.add(key)
                    categories[category]["paths"].append(p)
                    categories[category]["items"].append(
                        {"path": p, "bytes": int(item["bytes"]), "category": category}
                    )
                    categories[category]["bytes"] += int(item["bytes"])
                    categories[category]["files"] += 1

        if self._targets.get("recycle_bin", False):
            rb_info, rb_warnings = self._scan_recycle_bin()
            categories["recycle_bin"] = rb_info
            warnings.extend(rb_warnings)

        total_bytes = sum(int(v.get("bytes", 0)) for v in categories.values())
        return {"categories": categories, "total_bytes": total_bytes, "warnings": warnings}

    def _ensure_log_dir(self) -> None:
        self._log_path.parent.mkdir(parents=True, exist_ok=True)

    def _log_line(self, message: str) -> None:
        try:
            self._ensure_log_dir()
            ts = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
            with self._log_path.open("a", encoding="utf-8") as fh:
                fh.write(f"[{ts}] {message}\n")
        except Exception:
            # Logging must never break cleanup.
            pass

    def _delete_file(self, path: Path) -> tuple[bool, int, str | None]:
        """Delete a single file after safety checks. Returns (deleted, bytes, error)."""
        try:
            st = _safe_stat(path)
            if st is None or not _is_file_like(st):
                return False, 0, "not a regular file"
            size = int(st.st_size)
            # Refuse files that are in use: if another process holds a
            # conflicting handle this open fails, and we skip rather than
            # forcing a delete.
            try:
                with path.open("r+b"):
                    pass
            except OSError as exc:
                return False, 0, f"in use or unreadable ({exc})"
            os.remove(path)
            return True, size, None
        except OSError as exc:
            return False, 0, str(exc)
        except Exception as exc:
            return False, 0, str(exc)

    def _cleanup_empty_dirs(self, root: Path) -> None:
        """Best-effort removal of empty directories under root (not root itself)."""
        try:
            for dirpath, dirnames, filenames in os.walk(root, topdown=False, followlinks=False):
                current = Path(dirpath)
                if current == root:
                    continue
                if dirnames or filenames:
                    continue
                try:
                    if _is_reparse_point(current) or not self.is_allowed_path(current):
                        continue
                    current.rmdir()
                except OSError:
                    pass
                except Exception:
                    pass
        except Exception:
            pass

    def _empty_recycle_bin(self) -> tuple[int, int, str | None]:
        """Empty recycle bin via SHEmptyRecycleBinW. Returns (bytes, files, error)."""
        if not _is_windows():
            return 0, 0, "recycle bin not supported on this platform"
        try:
            windll = getattr(ctypes, "windll", None)
            if windll is None:
                return 0, 0, "ctypes.windll unavailable"
            # Query first for summary logging (best effort).
            before, _warnings = self._scan_recycle_bin()
            flags = SHERB_NOCONFIRMATION | SHERB_NOPROGRESS | SHERB_NOSOUND
            SHEmptyRecycleBinW = windll.shell32.SHEmptyRecycleBinW
            SHEmptyRecycleBinW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint]
            SHEmptyRecycleBinW.restype = ctypes.c_long
            result = SHEmptyRecycleBinW(None, None, flags)
            if result != 0:
                return 0, 0, f"SHEmptyRecycleBinW failed (hr=0x{result & 0xFFFFFFFF:08X})"
            return int(before.get("bytes", 0)), int(before.get("files", 0)), None
        except Exception as exc:
            return 0, 0, str(exc)

    def _plan_paths_for_category(self, plan: dict, category: str) -> list[str]:
        categories = plan.get("categories") if isinstance(plan, dict) else None
        if not isinstance(categories, dict):
            return []
        info = categories.get(category)
        if not isinstance(info, dict):
            return []
        paths = info.get("paths")
        if not isinstance(paths, list):
            return []
        out: list[str] = []
        for p in paths:
            if isinstance(p, str) and p:
                out.append(p)
        return out

    def clean(self, plan: dict) -> dict:
        """Delete only files listed in a prior scan plan.

        Every path is revalidated against the allowlist, reparse-point checks,
        and age filter. Arbitrary paths are not accepted. Recycle Bin is emptied
        via SHEmptyRecycleBinW when the plan indicates it was scanned/selected.
        """
        now = time.time()
        result = {
            "deleted_bytes": 0,
            "deleted_files": 0,
            "failed": [],
            "categories": {
                "temp": {"bytes": 0, "files": 0},
                "recycle_bin": {"bytes": 0, "files": 0},
                "windows_temp": {"bytes": 0, "files": 0},
                "browser_cache": {"bytes": 0, "files": 0},
            },
        }

        if not self._enabled:
            result["failed"].append("cleanup is disabled")
            return result
        if not isinstance(plan, dict):
            result["failed"].append("invalid plan")
            return result

        # File-based categories.
        for category in ("temp", "windows_temp", "browser_cache"):
            if not self._targets.get(category, False):
                continue
            allowed_roots = self._roots_for_category(category)
            if not allowed_roots:
                continue
            seen: set[str] = set()
            for raw_path in self._plan_paths_for_category(plan, category):
                key = raw_path.lower()
                if key in seen:
                    continue
                seen.add(key)
                try:
                    candidate = Path(raw_path)
                    resolved = _real_path(candidate)
                except Exception as exc:
                    result["failed"].append(f"{raw_path}: invalid path ({exc})")
                    continue

                # Revalidate: must be allowed now and must belong to this category root kind.
                if not self.is_allowed_path(resolved):
                    result["failed"].append(f"{raw_path}: not in allowlist or unsafe")
                    continue
                # Ensure the path is under a root valid for this category.
                if not any(_path_is_relative_to(resolved, r.path) for r in allowed_roots):
                    result["failed"].append(f"{raw_path}: not in allowed roots for {category}")
                    continue
                if category == "browser_cache":
                    if not any(r.kind == "browser_cache" and _is_under_cache_subpath(resolved, r.path) for r in allowed_roots):
                        result["failed"].append(f"{raw_path}: not a browser cache subpath")
                        continue
                # Re-check age at deletion time.
                if not self._age_allows(resolved, now):
                    result["failed"].append(f"{raw_path}: too new or unreadable")
                    continue
                # Re-check reparse status on the actual path.
                if _is_reparse_point(resolved):
                    result["failed"].append(f"{raw_path}: reparse point")
                    continue

                deleted, size, err = self._delete_file(resolved)
                if deleted:
                    result["deleted_bytes"] += size
                    result["deleted_files"] += 1
                    result["categories"][category]["bytes"] += size
                    result["categories"][category]["files"] += 1
                    self._log_line(f"DELETED category={category} bytes={size} path={resolved}")
                else:
                    result["failed"].append(f"{raw_path}: {err or 'delete failed'}")

            # Best-effort empty directory cleanup under allowed roots for this category.
            for root in allowed_roots:
                self._cleanup_empty_dirs(root.path)

        # Recycle Bin: only when enabled and plan contained the recycle bin marker.
        if self._targets.get("recycle_bin", False):
            rb_plan = self._plan_paths_for_category(plan, "recycle_bin")
            if RECYCLE_BIN_LABEL in rb_plan or any(p == RECYCLE_BIN_LABEL for p in rb_plan):
                bytes_before, files_before, err = self._empty_recycle_bin()
                if err is None:
                    result["deleted_bytes"] += bytes_before
                    result["deleted_files"] += files_before
                    result["categories"]["recycle_bin"]["bytes"] += bytes_before
                    result["categories"]["recycle_bin"]["files"] += files_before
                    self._log_line(
                        f"RECYCLE_BIN_EMPTIED bytes={bytes_before} items={files_before} note=original item paths not enumerable via SHEmptyRecycleBinW"
                    )
                else:
                    result["failed"].append(f"recycle_bin: {err}")
                    self._log_line(f"RECYCLE_BIN_FAILED error={err}")

        return result
