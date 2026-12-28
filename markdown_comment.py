"""
markdown_comment.py — format and publish conflict-summary comments to GitHub PRs.
"""

import json
import os
import time
from dataclasses import dataclass

from config import REPO
from github import (
    fetch_authenticated_login,
    fetch_pr_comments,
    post_pr_comment,
    update_pr_comment,
)

BOT_MARKER = "PR_CONFLICT_BOT"
COMMENT_DELAY_SECONDS = 1.5
CACHE_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), ".pr_conflict_cache.json"
)
RISK_BADGES = {
    "low": "🟢",
    "medium": "🟡",
    "high": "🔴",
    "unknown": "⚪",
}


def _group_key(group: dict) -> list[int]:
    """Return a sorted, deduplicated list of PR numbers identifying a conflict group."""
    return sorted(
        {
            pr["number"]
            for pr in group.get("prs", [])
            if pr.get("number") is not None
        }
    )


def _merge_group_keys(
    previous_groups: list[list[int]],
    new_groups: list[list[int]],
    invalidated_prs: set[int] | None = None,
) -> list[list[int]]:
    """Drop prior groups touching invalidated_prs, then merge newly published groups."""
    invalidated = invalidated_prs or set()
    normalized: set[tuple[int, ...]] = set()
    for group in previous_groups:
        key = tuple(sorted(set(group)))
        if key and not (set(key) & invalidated):
            normalized.add(key)
    for group in new_groups:
        key = tuple(sorted(set(group)))
        if key:
            normalized.add(key)
    return [list(k) for k in sorted(normalized)]


def _load_cache(cache_path: str = CACHE_FILE) -> dict:
    """Load the full per-repo conflict-group cache from disk."""
    if not os.path.exists(cache_path):
        return {}
    try:
        with open(cache_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def load_previous_groups(repo: str, cache_path: str = CACHE_FILE) -> list[list[int]]:
    """Return the list of previously published conflict-group PR lists for a repo."""
    groups = _load_cache(cache_path).get(repo, [])
    return groups if isinstance(groups, list) else []


def save_published_groups(
    repo: str, group_keys: list[list[int]], cache_path: str = CACHE_FILE
) -> None:
    """Persist published conflict-group PR lists for a repo to the JSON cache."""
    cache = _load_cache(cache_path)
    cache[repo] = group_keys
    try:
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(cache, f, indent=2)
    except OSError as e:
        print(f"  WARNING: could not save conflict cache to {cache_path}: {e}")


def _as_text(value: object) -> str:
    """Normalize model text fields (including string lists) to stripped text."""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return "; ".join(
            item.strip() for item in value if isinstance(item, str) and item.strip()
        )
    return ""


def format_conflict_comment(
    pr_number: int, group: dict, repo: str = REPO
) -> str:
    """Build a concise Markdown conflict summary for a single PR."""
    analysis = group.get("analysis") or {}
    conflict_type = group.get("group_type", "conflict")
    prs = group.get("prs", [])
    current_pr = next((pr for pr in prs if pr.get("number") == pr_number), {})
    pr_analysis = current_pr.get("analysis") or {}
    risk_raw = str(pr_analysis.get("risk") or "unknown").strip().lower()
    risk_level = risk_raw if risk_raw in RISK_BADGES else "unknown"
    risk_badge = RISK_BADGES[risk_level]

    other_prs = [
        f"[#{pr['number']}](https://github.com/{repo}/pull/{pr['number']})"
        for pr in prs
        if pr.get("number") != pr_number and pr.get("number") is not None
    ]
    others_str = ", ".join(other_prs) if other_prs else "none"
    reason = (
        analysis.get("why_they_conflict")
        or group.get("problem")
        or "Potential overlap detected."
    )
    merge_sequence = _as_text(analysis.get("if_merge_sequence"))
    recommendation = _as_text(analysis.get("recommendation"))

    lines = [
        f"### ⚠️ {BOT_MARKER}",
        "",
        "| Field | Details |",
        "| :--- | :--- |",
        f"| **Conflict** | Yes (`{conflict_type}`) |",
        f"| **Risk** | {risk_badge} **{risk_level}** |",
        f"| **Conflicting PR(s)** | {others_str} |",
        "",
        f"**Reason:** {reason}",
    ]
    if merge_sequence:
        lines.extend(["", f"**Merge order:** {merge_sequence}"])
    if recommendation:
        lines.extend(["", f"> **Recommendation:** {recommendation}"])
    elif not merge_sequence:
        lines.extend(
            ["", "> **Recommendation:** Review overlapping PRs together before merging."]
        )
    return "\n".join(lines)


def find_bot_comment_id(comments: list[dict], author_login: str) -> int | None:
    """Return the ID of the first comment by author_login with BOT_MARKER in its first 30 chars."""
    expected_login = author_login.lower()
    for comment in comments:
        login = ((comment.get("user") or {}).get("login") or "").lower()
        if login != expected_login:
            continue
        body = comment.get("body") or ""
        if BOT_MARKER in body[:30]:
            return comment.get("id")
    return None


def is_group_unchanged(group: dict, previous_groups: list[list[int]]) -> bool:
    """Return True if the exact same set of PRs was already published."""
    key_set = set(_group_key(group))
    if not key_set:
        return False
    return any(key_set == set(prev) for prev in previous_groups if prev)


def partition_conflict_groups(
    conflict_groups: list[dict], previous_groups: list[list[int]]
) -> tuple[list[dict], list[dict]]:
    """Split conflict groups into (active_groups, skipped_groups)."""
    active_groups = []
    skipped_groups = []
    for group in conflict_groups:
        if is_group_unchanged(group, previous_groups):
            skipped_groups.append(group)
        else:
            active_groups.append(group)
    return active_groups, skipped_groups


@dataclass
class _PlannedComment:
    """Resolved comment action for a single PR."""

    pr_number: int
    group: dict
    body: str
    comment_id: int | None


def _build_comment_plan(
    targets: list[tuple[int, dict]],
    repo: str,
    author_login: str,
) -> tuple[list[_PlannedComment], set[tuple[int, ...]], int]:
    """Fetch existing comments once, preview each action, and return the write plan."""
    plan: list[_PlannedComment] = []
    failed_group_keys: set[tuple[int, ...]] = set()
    skipped_fetch_count = 0

    for pr_number, group in targets:
        existing_comments = fetch_pr_comments(pr_number)
        if existing_comments is None:
            print(
                f"  Skipped PR #{pr_number} — could not fetch existing"
                " comments (avoiding duplicate POST)"
            )
            failed_group_keys.add(tuple(_group_key(group)))
            skipped_fetch_count += 1
            continue

        body = format_conflict_comment(pr_number, group, repo=repo)
        comment_id = find_bot_comment_id(existing_comments, author_login=author_login)
        action = (
            f"UPDATE comment {comment_id}"
            if comment_id is not None
            else "POST new comment"
        )
        print(f"\n  Would {action} on PR #{pr_number}:\n{body}")
        plan.append(_PlannedComment(pr_number, group, body, comment_id))

    return plan, failed_group_keys, skipped_fetch_count


def _confirm_publish(
    plan: list[_PlannedComment],
    skipped_group_count: int,
    skipped_pr_count: int,
) -> bool:
    """List planned PR targets and ask the user before writing to GitHub."""
    pr_list = ", ".join(f"#{item.pr_number}" for item in plan)
    skip_note = (
        f" ({skipped_group_count} unchanged group(s) / {skipped_pr_count} PR(s) skipped)"
        if skipped_group_count
        else ""
    )
    print(f"\n  Planned comment targets ({len(plan)}): {pr_list}{skip_note}")
    try:
        answer = input("  Publish comments to GitHub? [y/N]: ").strip().lower()
    except EOFError:
        return False
    return answer in {"y", "yes"}


def _apply_plan(
    plan: list[_PlannedComment],
) -> tuple[int, int, set[tuple[int, ...]], set[int]]:
    """Post or update comments from the previewed plan with pacing between writes."""
    published_count = 0
    failed_count = 0
    failed_group_keys: set[tuple[int, ...]] = set()
    attempted_pr_numbers: set[int] = set()

    for idx, item in enumerate(plan):
        if item.comment_id is not None:
            ok = update_pr_comment(item.comment_id, item.body)
            action = "Updated" if ok else "Failed to update"
        else:
            ok = post_pr_comment(item.pr_number, item.body)
            action = "Posted" if ok else "Failed to post"

        # A timed-out write may still have applied on GitHub, so invalidate before checking ok.
        attempted_pr_numbers.add(item.pr_number)
        if ok:
            published_count += 1
        else:
            failed_group_keys.add(tuple(_group_key(item.group)))
            failed_count += 1

        print(f"  {action} comment on PR #{item.pr_number}")
        if idx < len(plan) - 1:
            time.sleep(COMMENT_DELAY_SECONDS)

    return published_count, failed_count, failed_group_keys, attempted_pr_numbers


def publish_conflict_comments(
    conflict_groups: list[dict],
    cache_path: str = CACHE_FILE,
) -> None:
    """Filter unchanged groups, preview comments, confirm, and post/update on GitHub."""
    previous_groups = load_previous_groups(REPO, cache_path)
    active_groups, skipped_groups = partition_conflict_groups(
        conflict_groups, previous_groups
    )

    total_prs = sum(len(_group_key(g)) for g in conflict_groups)
    skipped_prs = sum(len(_group_key(g)) for g in skipped_groups)
    targets = [
        (pr["number"], group)
        for group in active_groups
        for pr in group.get("prs", [])
        if pr.get("number")
    ]

    def summary(label: str, value: str) -> None:
        print(f"\n  Total conflict groups  : {len(conflict_groups)} ({total_prs} PRs)")
        print(f"  Skipped (unchanged)    : {len(skipped_groups)} group(s) ({skipped_prs} PRs)")
        print(f"  {label:<23}: {value}")

    if not targets:
        print("  No new or changed conflict groups to comment on.")
        summary("Comments published", "0 PR(s)")
        return

    current_user = fetch_authenticated_login()
    if current_user is None:
        print(
            "  ERROR: could not determine authenticated GitHub login —"
            " aborting to avoid matching unrelated comments."
        )
        summary("Comments aborted", f"{len(targets)} PR(s)")
        return

    plan, fetch_failed_keys, fetch_failed_count = _build_comment_plan(
        targets, REPO, current_user
    )
    if not plan:
        summary("Comments published", f"0 PR(s) ({fetch_failed_count} failed/skipped)")
        return

    if not _confirm_publish(plan, len(skipped_groups), skipped_prs):
        print("  Aborted — no comments posted.")
        summary("Comments aborted", f"{len(plan)} PR(s)")
        return

    published_count, apply_failed_count, apply_failed_keys, attempted_pr_numbers = (
        _apply_plan(plan)
    )
    failed_group_keys = fetch_failed_keys | apply_failed_keys
    failed_count = fetch_failed_count + apply_failed_count

    succeeded_active_keys = [
        _group_key(g)
        for g in active_groups
        if _group_key(g) and tuple(_group_key(g)) not in failed_group_keys
    ]
    if succeeded_active_keys or attempted_pr_numbers:
        merged_keys = _merge_group_keys(
            previous_groups,
            succeeded_active_keys,
            invalidated_prs=attempted_pr_numbers,
        )
        if merged_keys != previous_groups:
            save_published_groups(REPO, merged_keys, cache_path)

    result = (
        f"{published_count} PR(s) ({failed_count} failed/skipped)"
        if failed_count
        else f"{published_count} PR(s)"
    )
    summary("Comments published", result)
