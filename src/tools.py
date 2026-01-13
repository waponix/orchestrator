from __future__ import annotations

import difflib
import fnmatch
import json
import math
import os
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Tuple, Union

from rich.console import Console
from rich.markdown import Markdown

from constants import WORKSPACE, TOOL_DEFINITIONS

console = Console()

try:
    from tree_sitter_languages import get_parser
except ImportError:  # pragma: no cover - optional dependency
    get_parser = None  # type: ignore

LOG_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "log"))
LOG_FILE = os.path.join(LOG_DIR, "tool_errors.log")

TREE_SITTER_LANG_BY_EXT = {
    ".php": "php",
    ".phtml": "php",
    ".py": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".css": "css",
    ".scss": "css",
    ".html": "html",
    ".htm": "html",
    ".sh": "bash",
    ".bash": "bash",
    ".json": "json",
    ".yml": "yaml",
    ".yaml": "yaml",
    ".md": "markdown",
    ".markdown": "markdown",
}

CONFIG_FILE_LANGS = {"json", "yaml", "toml", "ini"}
CONFIG_MAX_KEY_PATHS = 50
CONFIG_MAX_CONFIG_DEPTH = 4
CONFIG_BOOL_LITERALS = {"true", "false", "yes", "no", "on", "off"}
CONFIG_NULL_LITERALS = {"null", "nil", "none", "~"}

def log_tool_error(tool_name: str, message: str) -> None:
    """Persist tool errors for later debugging."""
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        timestamp = datetime.utcnow().isoformat()
        with open(LOG_FILE, "a", encoding="utf-8") as log_file:
            log_file.write(f"[{timestamp}] {tool_name}: {message}\n")
    except Exception:
        # Avoid cascading failures if logging cannot be completed.
        pass

# ---- Tool implementations ----

DEFAULT_HIDE_NAMES = {
    ".git",
    "node_modules",
    "vendor",
    "dist",
    "build",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
}

def list_dir(
    purpose_for_calling: str,
    rel_path: str = ".",
    max_entries: int = 200,
    include_files: bool = True,
    include_dirs: bool = True,
    hide_names: list[str] | None = None,
) -> dict[str, Any]:
    """List files and folders in a directory (non-recursive), agent-friendly."""
    tool_name = "list_dir"

    try:
        target_path = safe_join(WORKSPACE, rel_path)
        try:
            console.print(Markdown(f"> .....Exploring `{target_path}` {purpose_for_calling}"))
        except Exception:
            pass

        if not os.path.exists(target_path):
            return {"error": "path not found", "rel_path": rel_path}

        if not os.path.isdir(target_path):
            return {"error": "not a directory", "rel_path": rel_path}

        hidden = set(DEFAULT_HIDE_NAMES)
        if hide_names:
            hidden |= set(hide_names)

        entries = sorted(os.listdir(target_path))

        dirs: list[str] = []
        files: list[str] = []
        total = 0
        truncated = False

        for name in entries:
            if name in hidden:
                continue

            total += 1
            if max_entries and (len(dirs) + len(files)) >= max_entries:
                truncated = True
                break

            full = os.path.join(target_path, name)
            try:
                is_dir = os.path.isdir(full)
            except Exception:
                # If we can't stat it, treat as file-ish and move on
                is_dir = False

            if is_dir:
                if include_dirs:
                    dirs.append(name)
            else:
                if include_files:
                    files.append(name)

        prefix = "" if rel_path in (".", "") else rel_path.rstrip("/\\") + "/"
        return {
            "rel_path": rel_path,
            "abs_path": target_path,
            "directories": [prefix + d for d in dirs],
            "files": [prefix + f for f in files],
            "total_entries": total,
            "returned_entries": len(dirs) + len(files),
            "truncated": truncated,
            "limits": {"max_entries": max_entries},
        }

    except Exception as e:
        log_tool_error(
            tool_name,
            f"purpose={purpose_for_calling}, rel_path={rel_path}, error={type(e).__name__}: {e}",
        )
        return {"error": f"{type(e).__name__}: {e}", "rel_path": rel_path}


def file_search(
    purpose_for_calling: str,
    rel_path: str = ".",
    glob_pattern: str = "*",
    recursive: bool = True,
    include_dirs: bool = False,
    max_results: int = 200,
) -> Union[str, List[str]]:
    """
    Simple glob-style file search (no shell, no grep).
    - Matches paths by glob pattern (fnmatch), e.g. "*.php", "src/**/Controller*.php"
    - Safely constrained to WORKSPACE (blocks directory traversal)
    - Returns paths relative to WORKSPACE

    Notes:
    - `glob_pattern` is matched against the *relative path* (POSIX-style) from WORKSPACE.
    - If the pattern contains '/', it's treated as a path pattern; otherwise it matches filenames too.
    """
    try:
        target_path = safe_join(WORKSPACE, rel_path)
        console.print(Markdown(f"> .....Looking for `{glob_pattern}` in the workspace {purpose_for_calling}"))

        ws = Path(WORKSPACE).resolve()
        base = Path(target_path).resolve()

        it = base.rglob("*") if recursive else base.glob("*")

        if max_results <= 0:
            return "ERROR: max_results must be > 0"

        matches: List[str] = []
        for p in it:
            if not include_dirs and p.is_dir():
                continue
            try:
                rel_ws = p.resolve().relative_to(ws).as_posix()
            except Exception:
                continue

            name = p.name

            if "/" in glob_pattern:
                ok = fnmatch.fnmatch(rel_ws, glob_pattern)
            else:
                ok = fnmatch.fnmatch(name, glob_pattern) or fnmatch.fnmatch(rel_ws, glob_pattern)

            if ok:
                matches.append(rel_ws)

        normalized_pattern = _normalize_similarity_pattern(glob_pattern)
        matches.sort(key=lambda rel: _similarity_sort_key(normalized_pattern, rel))

        if len(matches) > max_results:
            truncated = matches[:max_results]
            truncated.append(f"... (truncated, {len(matches) - max_results} more)")
            matches = truncated

        return matches if matches else ["(no matches found)"]
    except Exception as e:
        log_tool_error(
            "file_search",
            f"purpose={purpose_for_calling}, rel_path={rel_path}, glob_pattern={glob_pattern}, error={type(e).__name__}: {e}",
        )
        return f"ERROR: {e}"

QueryMode = Literal["auto", "literal", "regex"]


@dataclass
class RgSubquery:
    type: Literal["literal", "identifier", "keyword"]
    text: str


@dataclass
class RgMatch:
    path: str               # workspace-relative
    abs_path: str           # absolute path (optional but handy)
    line: int               # 1-based
    col_start: int          # 1-based
    col_end: int            # 1-based, exclusive-ish depending on rg, but consistent within tool
    line_text: str
    match_text: str
    query_used: str
    match_kind: Literal["literal", "word", "regex", "identifier_guess", "keyword"]
    score: float


@dataclass
class RgRegion:
    path: str
    abs_path: str
    start_line: int
    end_line: int
    hit_count: int
    subqueries: list[str]
    score: float


@dataclass
class CodebaseSearchResult:
    query: str
    rel_path: str
    mode: QueryMode
    case_sensitive: bool
    glob: str | None
    subqueries: list[RgSubquery]
    matches: list[RgMatch]
    regions: list[RgRegion]
    limits: dict[str, Any]


# -----------------------------
# Helpers: query parsing
# -----------------------------

_STOPWORDS = {
    "the", "a", "an", "and", "or", "to", "of", "in", "on", "for", "with", "from",
    "where", "how", "do", "does", "did", "we", "our", "is", "are", "be", "this",
    "that", "it", "as", "at", "by", "into", "when"
}

_IDENTIFIER_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")
_CAMEL_HINT_RE = re.compile(r"[A-Z][a-z]+|[a-z]+|[0-9]+")

_REGEX_META = set(r".^$*+?{}[]\|()")
_FILE_QUERY_RE = re.compile(r"^[A-Za-z0-9._/\\-]+$")


def _looks_like_regex(q: str) -> bool:
    # Heuristic: if it contains regex metacharacters, treat as regex in "auto" mode
    return any(ch in _REGEX_META for ch in q)


def _looks_like_error_or_trace(q: str) -> bool:
    # Heuristic: stack traces / errors often have these markers
    ql = q.lower()
    return ("exception" in ql) or ("traceback" in ql) or ("error" in ql) or ("failed" in ql) or ("panic" in ql)


def _looks_like_file_query(q: str) -> bool:
    q = q.strip()
    if not q or " " in q or len(q) > 200:
        return False
    if not (_FILE_QUERY_RE.fullmatch(q) or "/" in q):
        return False
    if q.startswith("."):
        return True
    # has extension like "requirements.txt"
    if "." in q and not q.endswith(".") and not q.startswith("."):
        return True
    # path-ish (e.g. src/app)
    if "/" in q:
        return True
    return False


def _file_match_score(q_cmp: str, rel_cmp: str, base_cmp: str) -> tuple[int, int]:
    """
    Higher score = better match. Secondary sort prefers shorter paths.
    """
    if base_cmp == q_cmp:
        return (4, -len(rel_cmp))
    if rel_cmp == q_cmp or rel_cmp.endswith("/" + q_cmp):
        return (3, -len(rel_cmp))
    if q_cmp in base_cmp:
        return (2, -len(base_cmp))
    if q_cmp in rel_cmp:
        return (1, -len(rel_cmp))
    return (0, 0)


def _extract_terms(query: str) -> tuple[list[str], list[str]]:
    """
    Returns (identifiers, keywords).
    identifiers: tokens that look like code identifiers
    keywords: remaining meaningful tokens
    """
    q = query.strip()
    identifiers = list(dict.fromkeys(_IDENTIFIER_RE.findall(q)))  # keep order, dedupe
    # Basic keyword split
    words = re.findall(r"[A-Za-z0-9_]+", q)
    keywords = []
    for w in words:
        wl = w.lower()
        if wl in _STOPWORDS:
            continue
        # Skip if it is already counted as identifier (case-insensitive check)
        if any(wl == i.lower() for i in identifiers):
            continue
        # Skip tiny tokens
        if len(wl) < 3:
            continue
        keywords.append(wl)
    # Dedupe while preserving order
    keywords = list(dict.fromkeys(keywords))
    return identifiers, keywords


def _build_subqueries(query: str, mode: QueryMode) -> list[RgSubquery]:
    q = query.strip()
    if not q:
        return []

    identifiers, keywords = _extract_terms(q)

    subs: list[RgSubquery] = []

    # If query is quoted, preserve as literal subquery without quotes for rg -F
    quoted = re.findall(r'"([^"]+)"', q)
    for lit in quoted:
        if lit.strip():
            subs.append(RgSubquery(type="literal", text=lit.strip()))

    # If nothing quoted, still include the full query as a subquery for recall.
    # Keep it as literal unless explicitly regex mode.
    subs.append(RgSubquery(type="literal", text=q))

    # Identifiers are often high-signal
    for ident in identifiers[:8]:
        subs.append(RgSubquery(type="identifier", text=ident))

    # Keywords are medium-signal
    for kw in keywords[:8]:
        subs.append(RgSubquery(type="keyword", text=kw))

    # Dedupe by (type,text lower)
    seen = set()
    out = []
    for s in subs:
        key = (s.type, s.text.lower())
        if key in seen:
            continue
        seen.add(key)
        out.append(s)

    # In regex mode, we should avoid spraying keyword literals that could break.
    if mode == "regex":
        return [RgSubquery(type="literal", text=q)]

    return out


# -----------------------------
# Helpers: rg invocation + parsing
# -----------------------------

def _run_rg_json(
    query: str,
    target_path: str,
    *,
    glob: str | None,
    case_sensitive: bool,
    mode: QueryMode,
    context_lines: int,
    max_matches: int,
    max_filesize: str | None,
    timeout_s: float,
) -> tuple[list[dict[str, Any]], str | None]:
    """
    Returns (rg_json_events, error_message_or_none).
    """
    cmd = ["rg", "--json", "--line-number", "--column"]

    # Mode handling
    if mode == "literal" or (mode == "auto" and not _looks_like_regex(query)):
        cmd.append("-F")  # fixed string
    # else regex: default rg regex engine; allow user to pass true regex

    if not case_sensitive:
        cmd.append("-i")

    if context_lines and context_lines > 0:
        cmd.extend(["-C", str(context_lines)])

    if max_matches and max_matches > 0:
        cmd.extend(["--max-count", str(max_matches)])

    if max_filesize:
        cmd.extend(["--max-filesize", max_filesize])

    # Avoid scanning common junk unless user wants it via glob/rel_path
    # (You can tune this list for your repo.)
    cmd.extend([
        "--glob", "!.git/**",
        "--glob", "!**/node_modules/**",
        "--glob", "!**/dist/**",
        "--glob", "!**/build/**",
    ])

    if glob:
        cmd.extend(["--glob", glob])

    cmd.extend([query, target_path])

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout_s,
        )
    except FileNotFoundError:
        return ([], "ripgrep (rg) is not installed")
    except subprocess.TimeoutExpired:
        return ([], f"ripgrep timed out after {timeout_s}s")

    if proc.returncode == 2:
        stderr = proc.stderr.strip() or "rg returned exit code 2"
        return ([], stderr)

    events: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines():
        try:
            events.append(json.loads(line))
        except Exception:
            # Ignore malformed lines; rare but better than crashing agent
            continue

    return (events, None)


def _list_files_via_rg(target_path: str, glob: str | None) -> tuple[list[str], str | None]:
    cmd = ["rg", "--files"]
    cmd.extend([
        "--glob", "!.git/**",
        "--glob", "!**/node_modules/**",
        "--glob", "!**/dist/**",
        "--glob", "!**/build/**",
        "--glob", "!**/public/build/**",
    ])
    if glob:
        cmd.extend(["--glob", glob])
    cmd.append(target_path)

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
            cwd=WORKSPACE,
        )
    except FileNotFoundError:
        return ([], "ripgrep (rg) is not installed")
    except Exception as exc:
        return ([], f"rg --files failed: {exc}")

    if proc.returncode not in (0, 1):
        stderr = proc.stderr.strip() or "rg --files returned an error"
        return ([], stderr)

    files: list[str] = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        abs_path = os.path.abspath(line if os.path.isabs(line) else os.path.join(WORKSPACE, line))
        files.append(_workspace_relpath(abs_path))

    return (files, None)


def _workspace_relpath(abs_path: str) -> str:
    try:
        rel = os.path.relpath(abs_path, WORKSPACE)
    except Exception:
        rel = abs_path
    # Normalize to forward slashes for consistency across platforms
    return rel.replace("\\", "/")


# -----------------------------
# Scoring + grouping
# -----------------------------

def _tokenize_for_overlap(s: str) -> set[str]:
    toks = set()
    for w in re.findall(r"[A-Za-z0-9_]+", s.lower()):
        if w in _STOPWORDS:
            continue
        if len(w) < 3:
            continue
        toks.add(w)
    return toks


def _match_score(
    *,
    query_tokens: set[str],
    path: str,
    line_text: str,
    match_text: str,
    subq: RgSubquery,
    is_word_boundary: bool,
) -> float:
    path_l = path.lower()
    line_l = line_text.lower()
    mt_l = match_text.lower()

    overlap = len(query_tokens & _tokenize_for_overlap(line_l))
    path_overlap = len(query_tokens & _tokenize_for_overlap(path_l))

    score = 0.0

    # Subquery type weights
    if subq.type == "identifier":
        score += 2.0
    elif subq.type == "literal":
        score += 1.3
    elif subq.type == "keyword":
        score += 0.9

    # Overlap bonuses
    score += 0.35 * overlap
    score += 0.10 * path_overlap

    # Exact-ish bonuses
    if mt_l == subq.text.lower():
        score += 0.8
    if is_word_boundary:
        score += 0.4

    # Small path priors (tune to your repo)
    if "/test/" in path_l or path_l.endswith(".spec.ts") or path_l.endswith(".test.ts"):
        # Only penalize tests if query doesn't mention tests
        if "test" not in query_tokens and "spec" not in query_tokens:
            score -= 0.6
    if "/src/" in path_l:
        score += 0.2

    return score


def _merge_regions(match_lines: list[int], *, gap: int) -> list[tuple[int, int]]:
    """
    Given sorted line numbers, merge into regions where consecutive hits
    are within `gap` lines.
    Returns list of (start_line, end_line).
    """
    if not match_lines:
        return []
    regions: list[tuple[int, int]] = []
    start = prev = match_lines[0]
    for ln in match_lines[1:]:
        if ln - prev <= gap:
            prev = ln
            continue
        regions.append((start, prev))
        start = prev = ln
    regions.append((start, prev))
    return regions


# -----------------------------
# Main tool
# -----------------------------

def codebase_search(
    purpose_for_calling: str,
    query: str,
    rel_path: str = ".",
    glob: str | None = None,
    case_sensitive: bool = False,
    mode: QueryMode = "auto",
    search_kind: Literal["auto", "content", "files"] = "auto",
    context_lines: int = 0,
    max_matches: int = 600,          # rg --max-count (total matches)
    max_results: int = 200,          # final matches returned after scoring/dedupe
    max_regions: int = 40,           # final regions returned
    region_gap_lines: int = 60,      # merge hits within this distance
    max_filesize: str | None = "2M", # skip huge files by default
    timeout_s: float = 6.0,
    max_files_results: int = 50,
) -> dict[str, Any]:
    """
    Agent-ready ripgrep search.

    - Runs multiple subqueries (literal + identifier + keywords)
    - Uses `rg --json` to capture columns and exact match spans
    - Dedupes matches and ranks them with simple heuristics
    - Produces "regions" per file to feed into parse_code(file, ranges)
    """
    tool_name = "codebase_search"

    # Optional user-facing printing
    try:
        console.print(Markdown(f"> .....Looking for `{query}` in `{rel_path}` {purpose_for_calling}"))
    except Exception:
        pass

    q = (query or "").strip()
    if not q:
        message = "query cannot be empty"
        log_tool_error(tool_name, f"purpose={purpose_for_calling}, rel_path={rel_path}, error={message}")
        return {"error": message}

    try:
        target_path = safe_join(WORKSPACE, rel_path)

        if search_kind == "auto":
            effective_search_kind: Literal["content", "files"] = (
                "files" if _looks_like_file_query(q) else "content"
            )
        else:
            effective_search_kind = search_kind

        if effective_search_kind == "files":
            files, err = _list_files_via_rg(target_path, glob)
            if err:
                log_tool_error(tool_name, f"purpose={purpose_for_calling}, rel_path={rel_path}, query={q}, error={err}")
                return {"error": err}

            q_cmp = q if case_sensitive else q.lower()
            scored_matches: list[tuple[tuple[int, int], str]] = []
            for rel in files:
                rel_cmp = rel if case_sensitive else rel.lower()
                base = os.path.basename(rel)
                base_cmp = base if case_sensitive else base.lower()
                score = _file_match_score(q_cmp, rel_cmp, base_cmp)
                if score[0] > 0:
                    scored_matches.append((score, rel))

            scored_matches.sort(key=lambda item: item[0], reverse=True)
            matches = [rel for _, rel in scored_matches]

            truncated_files = False
            if max_files_results and len(matches) > max_files_results:
                matches = matches[:max_files_results]
                truncated_files = True

            return {
                "query": q,
                "search_kind": "files",
                "files": matches,
                "truncated": truncated_files,
                "rel_path": rel_path,
                "glob": glob,
            }

        # Auto-mode tweak: if it looks like an error/trace, prioritize literal
        effective_mode: QueryMode = mode
        if mode == "auto" and _looks_like_error_or_trace(q):
            effective_mode = "literal"

        subqueries = _build_subqueries(q, effective_mode)
        query_tokens = _tokenize_for_overlap(q)

        all_matches: list[RgMatch] = []
        seen_match_keys: set[tuple[str, int, int, int, str]] = set()  # path,line,col_start,col_end,query_used

        for subq in subqueries:
            events, err = _run_rg_json(
                subq.text,
                target_path,
                glob=glob,
                case_sensitive=case_sensitive,
                mode=effective_mode,
                context_lines=context_lines,
                max_matches=max_matches,
                max_filesize=max_filesize,
                timeout_s=timeout_s,
            )
            if err:
                # Only fail hard if the *first* subquery fails; otherwise keep partial
                if not all_matches:
                    log_tool_error(tool_name, f"purpose={purpose_for_calling}, rel_path={rel_path}, query={q}, error={err}")
                    return {"error": err}
                continue

            for ev in events:
                if ev.get("type") != "match":
                    continue
                data = ev.get("data") or {}
                path_info = data.get("path") or {}
                abs_path = path_info.get("text") or ""
                if not abs_path:
                    continue

                line_number = int((data.get("line_number") or 0))
                # `submatches` provides match spans on the line
                submatches = data.get("submatches") or []
                lines_obj = data.get("lines") or {}
                line_text = (lines_obj.get("text") or "").rstrip("\n")

                rel = _workspace_relpath(abs_path)

                for sm in submatches:
                    # rg json gives byte offsets within the line; we approximate as columns via rg's "column"
                    # BUT "column" is only the first match column; submatches have "start" and "end" indices.
                    # We'll compute col based on rune count is tricky; treat them as 1-based offsets in bytes-ish.
                    # This is still useful for "jump near", even if not perfect for unicode.
                    start = int(sm.get("start") or 0)
                    end = int(sm.get("end") or 0)
                    match_text = line_text[start:end] if 0 <= start <= end <= len(line_text) else ""
                    # Fallback: use rg's first column if available
                    base_col = int((data.get("column") or 1))
                    col_start = max(1, start + 1) if start else base_col
                    col_end = max(col_start, end + 1) if end else (col_start + max(1, len(match_text)))

                    # word-boundary-ish check
                    is_word = False
                    if match_text:
                        is_word = bool(re.search(rf"\b{re.escape(match_text)}\b", line_text))

                    score = _match_score(
                        query_tokens=query_tokens,
                        path=rel,
                        line_text=line_text,
                        match_text=match_text or subq.text,
                        subq=subq,
                        is_word_boundary=is_word,
                    )

                    kind: RgMatch["match_kind"]
                    if effective_mode == "regex":
                        kind = "regex"
                    elif subq.type == "identifier":
                        kind = "identifier_guess"
                    elif subq.type == "keyword":
                        kind = "keyword"
                    else:
                        kind = "literal"

                    key = (rel, line_number, col_start, col_end, subq.text.lower())
                    if key in seen_match_keys:
                        continue
                    seen_match_keys.add(key)

                    all_matches.append(
                        RgMatch(
                            path=rel,
                            abs_path=abs_path,
                            line=line_number,
                            col_start=col_start,
                            col_end=col_end,
                            line_text=line_text,
                            match_text=match_text or subq.text,
                            query_used=subq.text,
                            match_kind=kind,
                            score=score,
                        )
                    )

        if not all_matches:
            return asdict(
                CodebaseSearchResult(
                    query=q,
                    rel_path=rel_path,
                    mode=effective_mode,
                    case_sensitive=case_sensitive,
                    glob=glob,
                    subqueries=subqueries,
                    matches=[],
                    regions=[],
                    limits={"max_results": max_results, "truncated": False, "total_matches": 0},
                )
            )

        # Rank matches
        all_matches.sort(key=lambda m: (-m.score, m.path, m.line, m.col_start))

        total_matches = len(all_matches)
        truncated = False
        if max_results and len(all_matches) > max_results:
            all_matches = all_matches[:max_results]
            truncated = True

        # Build regions per file from the top matches
        by_file: dict[str, dict[str, Any]] = {}
        for m in all_matches:
            rec = by_file.setdefault(m.path, {"abs_path": m.abs_path, "lines": [], "subqs": set(), "score_sum": 0.0})
            rec["lines"].append(m.line)
            rec["subqs"].add(m.query_used)
            rec["score_sum"] += m.score

        regions: list[RgRegion] = []
        for path, rec in by_file.items():
            lines_sorted = sorted(set(rec["lines"]))
            merged = _merge_regions(lines_sorted, gap=region_gap_lines)
            # score regions: base on file score + hits in region
            for (start, end) in merged:
                # count hits in this region
                hit_count = sum(1 for ln in lines_sorted if start <= ln <= end)
                score = rec["score_sum"] + 0.6 * math.log(1 + hit_count)
                # expand region a bit (gives parse_code more context)
                pad = max(10, context_lines * 2)
                start2 = max(1, start - pad)
                end2 = end + pad
                regions.append(
                    RgRegion(
                        path=path,
                        abs_path=rec["abs_path"],
                        start_line=start2,
                        end_line=end2,
                        hit_count=hit_count,
                        subqueries=sorted(rec["subqs"]),
                        score=score,
                    )
                )

        regions.sort(key=lambda r: (-r.score, r.path, r.start_line))

        if max_regions and len(regions) > max_regions:
            regions = regions[:max_regions]

        result = CodebaseSearchResult(
            query=q,
            rel_path=rel_path,
            mode=effective_mode,
            case_sensitive=case_sensitive,
            glob=glob,
            subqueries=subqueries,
            matches=all_matches,
            regions=regions,
            limits={
                "max_results": max_results,
                "max_regions": max_regions,
                "max_matches_per_rg": max_matches,
                "timeout_s": timeout_s,
                "truncated": truncated,
                "total_matches": total_matches,
            },
        )
        return asdict(result)

    except Exception as e:
        log_tool_error(
            tool_name,
            f"purpose={purpose_for_calling}, rel_path={rel_path}, query={q}, error={type(e).__name__}: {e}",
        )
        return {"error": f"{type(e).__name__}: {e}"}


def read_file(
    purpose_for_calling: str,
    rel_path: str,
    offset: int = 0,
    max_chars: int = 4000,
) -> str:
    """
    Read a text file starting at a CHARACTER offset, truncated to max_chars.
    """
    
    try:
        target_path = safe_join(WORKSPACE, rel_path)
        console.print(Markdown("> .....Exploring `" + target_path + "` " + purpose_for_calling))

        if offset < 0:
            return "ERROR: offset must be >= 0"
        if max_chars <= 0:
            return "ERROR: max_chars must be > 0"

        with open(target_path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()

        if offset >= len(text):
            return "(offset beyond end of file)"

        chunk = text[offset : offset + max_chars]
        if offset + max_chars < len(text):
            chunk += "\n... (truncated)"

        return chunk
    except Exception as e:
        log_tool_error(
            "read_file",
            f"purpose={purpose_for_calling}, rel_path={rel_path}, offset={offset}, error={type(e).__name__}: {e}",
        )
        return f"ERROR: {e}"

def read_lines(
    purpose_for_calling: str,
    rel_path: str,
    start_line: int,
    num_lines: int,
    max_chars: int = 8000,
) -> str:
    """
    Read lines from a text file.

    - start_line is 1-based (start_line=1 means first line).
    - num_lines is how many lines to return.
    - max_chars prevents huge outputs.
    """
    
    try:
        target_path = safe_join(WORKSPACE, rel_path)
        console.print(Markdown("> .....Reading lines " + str(start_line) + " to " + str(start_line + num_lines) + " from `" + target_path + "` " + purpose_for_calling))

        if start_line < 1:
            return "ERROR: start_line must be >= 1"
        if num_lines <= 0:
            return "ERROR: num_lines must be > 0"
        if max_chars <= 0:
            return "ERROR: max_chars must be > 0"

        with open(target_path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()

        total = len(lines)
        if total == 0:
            return "(empty file)"

        start_idx = start_line - 1
        if start_idx >= total:
            return f"(start_line beyond end of file; total_lines={total})"

        end_idx = min(start_idx + num_lines, total)
        selected = lines[start_idx:end_idx]

        # Add line numbers for easier referencing
        out = "".join(f"{i+1}: {line}" for i, line in enumerate(selected, start=start_idx))

        if len(out) > max_chars:
            out = out[:max_chars] + "\n... (truncated by max_chars)"

        if end_idx < total:
            out += f"\n... (more lines available; next start_line={end_idx + 1}, total_lines={total})"

        return out
    except Exception as e:
        log_tool_error(
            "read_lines",
            f"purpose={purpose_for_calling}, rel_path={rel_path}, start_line={start_line}, error={type(e).__name__}: {e}",
        )
        return f"ERROR: {e}"

# -----------------------------
# Output schema
# -----------------------------

UnitKind = Literal[
    "function",
    "method",
    "class",
    "interface",
    "type",
    "module",
    "variable",
    "enum",
    "unknown",
]

@dataclass
class CodeUnit:
    kind: UnitKind
    name: str | None
    start_line: int          # 1-based inclusive
    end_line: int            # 1-based inclusive
    header: str | None       # short signature-ish preview
    doc: str | None          # doc/comment immediately above (best effort)
    node_type: str           # tree-sitter node.type
    container: str | None    # e.g. "ClassName" for methods (best effort)


@dataclass
class ParseCodeResult:
    rel_path: str
    abs_path: str
    language: str
    mode: Literal["file", "ranges"]
    ranges: list[dict[str, int]] | None
    units: list[CodeUnit]
    truncated: bool
    limits: dict[str, Any]
    parse_kind: Literal["code_units", "config_tree"]


# -----------------------------
# Helpers
# -----------------------------

def _clip(s: str, max_chars: int) -> str:
    s = s.strip("\n")
    if max_chars <= 0:
        return ""
    if len(s) <= max_chars:
        return s
    return s[: max(0, max_chars - 1)] + "…"


def _node_lines(node) -> tuple[int, int]:
    # tree-sitter uses 0-based points; convert to 1-based inclusive line numbers
    start = int(node.start_point[0]) + 1
    end = int(node.end_point[0]) + 1
    if end < start:
        end = start
    return start, end


def _ranges_intersect(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return not (a_end < b_start or b_end < a_start)


def _text_for_node(source_bytes: bytes, node) -> str:
    try:
        return source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")
    except Exception:
        return ""


def _best_effort_doc_above(source_text: str, start_line: int, *, max_lines: int = 8) -> str | None:
    """
    Pull contiguous comment/doc lines immediately above start_line (1-based).
    This is heuristic and language-agnostic; good enough for agent previews.
    """
    lines = source_text.splitlines()
    i = start_line - 2  # line above
    if i < 0 or i >= len(lines):
        return None

    collected: list[str] = []
    # Accept common comment styles
    comment_re = re.compile(r"^\s*(#|//|/\*\*?| \*|<!--|;|--)\s?.*$")
    blank_re = re.compile(r"^\s*$")

    # Skip one blank line directly above (optional)
    if i >= 0 and blank_re.match(lines[i]):
        i -= 1

    while i >= 0 and len(collected) < max_lines:
        line = lines[i]
        if comment_re.match(line):
            collected.append(line.rstrip())
            i -= 1
            continue
        # Allow being inside a block comment tail: keep collecting lines that start with '*'
        if re.match(r"^\s*\*\s?.*$", line):
            collected.append(line.rstrip())
            i -= 1
            continue
        break

    if not collected:
        return None
    collected.reverse()
    doc = "\n".join(collected).strip()
    return doc or None


def _kind_from_node_type(node_type: str) -> UnitKind:
    nt = node_type
    if "class" in nt:
        return "class"
    if "interface" in nt:
        return "interface"
    if "enum" in nt:
        return "enum"
    if "function" in nt or nt in ("method_definition", "constructor_definition"):
        # We'll refine method vs function later if we can detect container
        return "function"
    if "type" in nt and ("alias" in nt or "definition" in nt or "type" == nt):
        return "type"
    if nt in ("program", "module"):
        return "module"
    if "variable" in nt or nt in ("lexical_declaration", "variable_declaration"):
        return "variable"
    return "unknown"


def _name_from_node(node, source_bytes: bytes) -> str | None:
    """
    Best-effort name extraction across languages:
    Look for common child fields: name, identifier, property_identifier, type_identifier.
    """
    # tree-sitter python bindings support child_by_field_name on many grammars
    for field in ("name",):
        try:
            c = node.child_by_field_name(field)
            if c is not None:
                name = _text_for_node(source_bytes, c).strip()
                return name or None
        except Exception:
            pass

    # Fallback: search immediate children for identifier-like nodes
    try:
        for ch in node.children:
            if ch.type in ("identifier", "type_identifier", "property_identifier", "field_identifier"):
                name = _text_for_node(source_bytes, ch).strip()
                if name:
                    return name
    except Exception:
        pass

    return None


def _header_preview(node, source_bytes: bytes, *, max_chars: int) -> str | None:
    """
    Best-effort 'signature' preview: take the first line (or first ~max_chars) of the node text.
    """
    txt = _text_for_node(source_bytes, node).strip()
    if not txt:
        return None
    first_line = txt.splitlines()[0]
    return _clip(first_line, max_chars)


def _collect_top_level_units(root, source_bytes: bytes) -> list[Any]:
    """
    Collect top-level candidate nodes (children of root) that often represent
    classes/functions/etc. Works across many grammars without hardcoding too much.
    """
    units: list[Any] = []
    for ch in root.children:
        # skip trivial punctuation nodes; many grammars include them
        if ch.is_named:
            units.append(ch)
    return units


def _is_method_like(node) -> bool:
    return node.type in ("method_definition", "constructor_definition")


def _clean_config_key(raw: str) -> str:
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in {'"', "'"}:
        raw = raw[1:-1]
    return raw.strip()


def _config_value_type(node, source_bytes: bytes) -> str:
    node_type = node.type.lower()
    if any(term in node_type for term in ("object", "mapping", "table", "section", "body", "document")):
        return "object"
    if any(term in node_type for term in ("array", "sequence", "list")):
        return "array"
    if "string" in node_type or "scalar" in node_type or "text" in node_type:
        return "string"

    text = _text_for_node(source_bytes, node).strip()
    if not text:
        return "unknown"

    lowered = text.lower()
    if lowered in CONFIG_BOOL_LITERALS:
        return "boolean"
    if lowered in CONFIG_NULL_LITERALS:
        return "null"

    normalized = text.replace("_", "")
    try:
        float(normalized)
        return "number"
    except ValueError:
        pass

    if text and text[0] in {'"', "'"}:
        return "string"

    return "string" if text else "unknown"


def _estimate_config_count(node, container_type: str, source_bytes: bytes) -> int | None:
    if container_type == "object":
        count = 0
        for child in node.children:
            if _extract_config_entry(child, source_bytes):
                count += 1
        return count
    if container_type == "array":
        return sum(1 for child in node.children if child.is_named)
    return None


def _extract_config_entry(node, source_bytes: bytes) -> tuple[str, Any, int, int] | None:
    key_node = node.child_by_field_name("key") or node.child_by_field_name("name")
    value_node = (
        node.child_by_field_name("value")
        or node.child_by_field_name("body")
        or node.child_by_field_name("content")
    )
    if key_node is None or value_node is None:
        return None

    key_text = _clean_config_key(_text_for_node(source_bytes, key_node))
    if not key_text:
        return None

    start_line = key_node.start_point[0] + 1
    end_line = value_node.end_point[0] + 1
    return key_text, value_node, start_line, end_line


def _summarize_config_tree(
    root,
    source_bytes: bytes,
    *,
    max_key_paths: int,
    max_depth: int,
) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "top_level_keys": [],
        "key_paths": [],
        "value_types": {},
        "counts": {},
        "truncated": False,
    }

    def walk(node, prefix: str, depth: int) -> None:
        if summary["truncated"]:
            return
        for child in node.children:
            entry = _extract_config_entry(child, source_bytes)
            if entry:
                key_text, value_node, start_line, end_line = entry
                new_path = key_text if not prefix else f"{prefix}.{key_text}"
                if len(summary["key_paths"]) >= max_key_paths:
                    summary["truncated"] = True
                    return
                value_type = _config_value_type(value_node, source_bytes)
                summary["key_paths"].append(new_path)
                summary["value_types"][new_path] = value_type
                if depth + 1 == 1:
                    summary["top_level_keys"].append(
                        {
                            "key": key_text,
                            "value_type": value_type,
                            "start_line": start_line,
                            "end_line": end_line,
                        }
                    )
                if value_type in ("object", "array"):
                    count = _estimate_config_count(value_node, value_type, source_bytes)
                    if count is not None:
                        summary["counts"][new_path] = count
                if value_type == "object" and depth + 1 < max_depth:
                    walk(value_node, new_path, depth + 1)
                continue
            if child.is_named:
                walk(child, prefix, depth)

    walk(root, "", 0)

    if len(summary["key_paths"]) > max_key_paths:
        summary["key_paths"] = summary["key_paths"][:max_key_paths]
        summary["truncated"] = True

    if not summary["counts"]:
        summary.pop("counts")

    summary["limits"] = {
        "max_key_paths": max_key_paths,
        "max_depth": max_depth,
        "returned_key_paths": len(summary["key_paths"]),
    }
    return summary


# -----------------------------
# Main tool
# -----------------------------

def parse_code(
    purpose_for_calling: str,
    rel_path: str,
    language: str | None = None,
    ranges: list[dict[str, int]] | None = None,
    parse_kind: Literal["auto", "code_units", "config_tree"] = "auto",
    max_units: int = 40,
    max_header_chars: int = 220,
    max_doc_chars: int = 500,
) -> dict[str, Any]:
    """
    Parse a source file with Tree-sitter and return agent-friendly 'code units'.

    If `ranges` is provided: returns only units intersecting any range.
    Otherwise: returns top-level units for the whole file.

    Returns a dict; stringify in orchestrator (NOT inside this tool).
    """
    tool_name = "parse_code"

    if get_parser is None:
        return {"error": "tree-sitter-languages is not installed; run `pip install tree-sitter-languages`."}

    try:
        target_path = safe_join(WORKSPACE, rel_path)
        try:
            console.print(Markdown(f"> .....Reading `{target_path}` {purpose_for_calling}"))
        except Exception:
            pass
    except Exception as e:
        log_tool_error(tool_name, f"purpose={purpose_for_calling}, rel_path={rel_path}, error={type(e).__name__}: {e}")
        return {"error": f"{type(e).__name__}: {e}"}

    if not os.path.exists(target_path):
        return {"error": "file not found"}

    resolved_language = _detect_tree_sitter_language(rel_path, language)
    if not resolved_language:
        return {"error": "unsupported language or missing file extension"}

    if parse_kind not in ("auto", "code_units", "config_tree"):
        return {"error": "invalid parse_kind"}

    effective_parse_kind: Literal["code_units", "config_tree"]
    if parse_kind == "auto":
        effective_parse_kind = "config_tree" if resolved_language in CONFIG_FILE_LANGS else "code_units"
    else:
        effective_parse_kind = parse_kind

    try:
        parser = get_parser(resolved_language)
    except Exception as e:
        log_tool_error(tool_name, f"rel_path={rel_path}, language={resolved_language}, error={type(e).__name__}: {e}")
        return {"error": f"failed to load parser for {resolved_language}: {type(e).__name__}: {e}"}

    with open(target_path, "rb") as f:
        source_bytes = f.read()

    # Keep decoded text for doc-extraction only (best effort)
    source_text = source_bytes.decode("utf-8", errors="replace")

    tree = parser.parse(source_bytes)
    root = tree.root_node

    if effective_parse_kind == "config_tree":
        summary = _summarize_config_tree(
            root,
            source_bytes,
            max_key_paths=CONFIG_MAX_KEY_PATHS,
            max_depth=CONFIG_MAX_CONFIG_DEPTH,
        )
        return {
            "rel_path": rel_path,
            "abs_path": target_path,
            "language": resolved_language,
            "mode": "config_tree",
            "parse_kind": "config_tree",
            **summary,
        }

    # Validate and normalize ranges
    normalized_ranges: list[dict[str, int]] | None = None
    if ranges:
        normalized_ranges = []
        for r in ranges:
            try:
                s = int(r.get("start_line", 0))
                e = int(r.get("end_line", 0))
            except Exception:
                continue
            if s <= 0 or e <= 0:
                continue
            if e < s:
                s, e = e, s
            normalized_ranges.append({"start_line": s, "end_line": e})
        if not normalized_ranges:
            normalized_ranges = None

    # Collect candidate nodes (top-level named nodes)
    candidates = _collect_top_level_units(root, source_bytes)

    out_units: list[CodeUnit] = []
    truncated = False

    for node in candidates:
        start_line, end_line = _node_lines(node)

        if normalized_ranges:
            hit = any(_ranges_intersect(start_line, end_line, r["start_line"], r["end_line"]) for r in normalized_ranges)
            if not hit:
                continue

        kind = _kind_from_node_type(node.type)
        name = _name_from_node(node, source_bytes)
        header = _header_preview(node, source_bytes, max_chars=max_header_chars)

        # Simple container heuristic: if node is method-like, try to find nearest named parent that looks like class
        container = None
        if _is_method_like(node):
            try:
                p = node.parent
                while p is not None:
                    if "class" in p.type:
                        container = _name_from_node(p, source_bytes)
                        break
                    p = p.parent
            except Exception:
                pass
            kind = "method"

        doc = _best_effort_doc_above(source_text, start_line)
        if doc:
            doc = _clip(doc, max_doc_chars)

        out_units.append(
            CodeUnit(
                kind=kind,
                name=name,
                start_line=start_line,
                end_line=end_line,
                header=header,
                doc=doc,
                node_type=node.type,
                container=container,
            )
        )

        if max_units and len(out_units) >= max_units:
            truncated = True
            break

    result = ParseCodeResult(
        rel_path=rel_path,
        abs_path=target_path,
        language=resolved_language,
        mode="ranges" if normalized_ranges else "file",
        ranges=normalized_ranges,
        units=out_units,
        truncated=truncated,
        limits={
            "max_units": max_units,
            "returned_units": len(out_units),
        },
        parse_kind="code_units",
    )
    return asdict(result)


# ---- Dangerous tool: delete ----

def delete_path(purpose_for_calling: str, rel_path: str, recursive: bool = False) -> str:
    """
    Delete a file or directory at an absolute path.

    - If path is a file or symlink: removes it.
    - If path is a directory:
        - recursive=False: only removes if empty
        - recursive=True: deletes directory tree

    NOTE: Caller must ensure path is safe (use safe_join checks).
    """
    try:
        target_path = safe_join(WORKSPACE, rel_path)
        console.print(Markdown("> .....Deleting `" + target_path + "` " + purpose_for_calling))

        if not os.path.lexists(target_path):
            return "ERROR: path does not exist"

        # Remove symlinks as links (don't follow)
        if os.path.islink(target_path):
            os.unlink(target_path)
            return "OK: symlink deleted"

        if os.path.isfile(target_path):
            os.remove(target_path)
            return "OK: file deleted"

        if os.path.isdir(target_path):
            if recursive:
                shutil.rmtree(target_path)
                return "OK: directory deleted recursively"
            os.rmdir(target_path)
            return "OK: empty directory deleted"

        return "ERROR: unsupported path type"
    except Exception as e:
        log_tool_error(
            "delete_path",
            f"purpose={purpose_for_calling}, rel_path={rel_path}, recursive={recursive}, error={type(e).__name__}: {e}",
        )
        return f"ERROR: {e}"


def _detect_tree_sitter_language(rel_path: str, override: str | None) -> str | None:
    if override:
        return override.lower()

    suffix = Path(rel_path).suffix.lower()
    return TREE_SITTER_LANG_BY_EXT.get(suffix)


def _summarize_tree_children(node, source_bytes: bytes, max_nodes: int) -> List[Dict[str, Any]]:
    children: List[Dict[str, Any]] = []
    for child in node.children:
        if not child.is_named:
            continue
        snippet = source_bytes[child.start_byte : child.end_byte]
        preview = snippet.decode("utf-8", errors="replace").strip()
        if len(preview) > 120:
            preview = preview[:117] + "..."
        children.append(
            {
                "type": child.type,
                "start_line": child.start_point[0] + 1,
                "end_line": child.end_point[0] + 1,
                "preview": preview,
            }
        )
        if len(children) >= max_nodes:
            break
    return children

def write(purpose_for_calling: str, rel_path: str, content: str = "") -> str:
    """
    Write contents to a file at the specified relative path with given content.
    If the file already exists, it will be overwritten.
    """
    try:
        target_path = safe_join(WORKSPACE, rel_path)
        console.print(Markdown("> .....Writing to file `" + target_path + "` " + purpose_for_calling))

        # Ensure parent directories exist (using existing tools)
        if not os.path.exists(os.path.dirname(target_path)):
            os.makedirs(os.path.dirname(target_path))

        with open(target_path, "w", encoding="utf-8") as f:
            f.write(content)
        return "OK: File created/updated"
    except Exception as e:
        log_tool_error(
            "write",
            f"purpose={purpose_for_calling}, rel_path={rel_path}, error={type(e).__name__}: {e}",
        )
        return f"ERROR: {e}"

def create_folder(purpose_for_calling: str, rel_path: str) -> str:
    """
    Create a new folder at the specified relative path.
    If the folder already exists, it will be ignored.
    """
    try:
        target_path = safe_join(WORKSPACE, rel_path)
        console.print(Markdown("> .....Creating folder `" + target_path + "` " + purpose_for_calling))

        os.makedirs(target_path, exist_ok=True)
        return "OK: Folder created/exists"
    except Exception as e:
        log_tool_error(
            "create_folder",
            f"purpose={purpose_for_calling}, rel_path={rel_path}, error={type(e).__name__}: {e}",
        )
        return f"ERROR: {e}"

def lint_check(purpose_for_calling: str, rel_path: str, language: str) -> str:
    """
    Check for syntax errors for a file in the codebase.
    Enhanced: Clearly separate syntax errors from run-time errors.
    """

    console.print(Markdown("> .....Checking `" + rel_path + "` " + purpose_for_calling))

    try:
        target_path = safe_join(WORKSPACE, rel_path)
    except Exception as e:
        log_tool_error(
            "lint_check",
            f"purpose={purpose_for_calling}, rel_path={rel_path}, entry_point_path={entry_point_path}, error={type(e).__name__}: {e}",
        )
        return f"ERROR: {e}"

    try:
        if not os.path.exists(target_path):
            message = f"File or path '{rel_path}' does not exist"
            log_tool_error("lint_check", f"purpose={purpose_for_calling}, error={message}")
            return f"ERROR: {message}"
            
        output: str = None
        if language == "php":

            lint_cmd = f"php -l {target_path}"
            try:
                lint_output = subprocess.check_output(lint_cmd, shell=True, text=True, stderr=subprocess.STDOUT)
            except subprocess.CalledProcessError as le:
                lint_output = le.output

            output = (
                "==== PHP Syntax (Lint) Check Output ====\n"
                + lint_output.strip()
            )

        return output
    except Exception as e:
        log_tool_error(
            "lint_check",
            f"purpose={purpose_for_calling}, rel_path={rel_path}, entry_point_path={entry_point_path}, error={type(e).__name__}: {e}",
        )
        return f"ERROR: {e}"

# ---- Safety helpers (optional but recommended) ----
def safe_join(base_dir: str, user_path: str) -> str:
    """
    Join paths safely to prevent .. escaping base_dir.
    """
    base_dir = os.path.abspath(base_dir)
    joined = os.path.abspath(os.path.join(base_dir, user_path))
    if not (joined == base_dir or joined.startswith(base_dir + os.sep)):
        raise ValueError("Path escapes workspace")
    return joined

def _normalize_similarity_pattern(pattern: str | None) -> str:
    if not pattern:
        return ""
    cleaned = re.sub(r"[\*\?\[\]]", "", pattern)
    return cleaned.lower()


def _similarity_sort_key(normalized_pattern: str, candidate: str) -> tuple[float, int, str]:
    candidate_lower = candidate.lower()
    if not normalized_pattern or not candidate_lower:
        return (0.0, 0, candidate_lower)

    score = difflib.SequenceMatcher(None, normalized_pattern, candidate_lower).ratio()
    # Sort by descending similarity first, then shorter paths, then lexicographically.
    return (-score, len(candidate_lower), candidate_lower)


def _extract_path_from_rg_output(line: str) -> str:
    if not line:
        return ""
    parts = line.split(":", 1)
    return parts[0] if parts else line

# ---- Tool schemas + dispatcher ----

def get_coder_tool_schemas() -> List[Dict[str, Any]]:
    """
    Returns Ollama tool schemas for /api/chat payload "tools".
    """

    return TOOL_DEFINITIONS

def get_tool_dispatcher() -> Dict[str, Callable[..., str]]:
    """
    Maps tool name -> callable that returns a string result.
    """
    return {
        "list_dir": list_dir,
        "file_search": file_search,
        "codebase_search": codebase_search,
        "read_file": read_file,
        "read_lines": read_lines,  
        "parse_code": parse_code,
        # "delete_path": delete_path,
        # "write": write,
        # "create_folder": create_folder,
        # "lint_check": lint_check,
    }

def run_tool_call(
    tool_dispatcher: Dict[str, Callable[..., str]],
    tool_call: Dict[str, Any],
) -> Tuple[str, str]:
    """
    Given one tool_call object from Ollama, execute and return:
      (tool_name, tool_result_string)
    """
    fn = tool_call.get("function", {})
    name = fn.get("name")
    args = fn.get("arguments", {}) or {}

    if name not in tool_dispatcher:
        return (name or "unknown_tool", f"ERROR: Unknown tool '{name}'")

    try:
        result = tool_dispatcher[name](**args)
        return (name, str(result))
    except Exception as e:
        return (name, f"ERROR: {e}")
