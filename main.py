"""
main.py — entry point

Flow:
  1. Load project context (local context.md, else the repo's AGENTS.md / README.md)
  2. Fetch PRs + extract CodeRabbit walkthrough + changes only
  3. Group PRs that solve the same problem (sentence-transformers embeddings)
  4. Deep Ollama analysis per conflict group (all PRs in group together)
  5. Single Ollama analysis per isolated PR
  6. Render two HTML files and open in browser

Run: python main.py owner/repo      (or set TARGET_REPO in .env)
Requires: gh (authenticated), ollama running on localhost:11434
"""

import os, sys, time, webbrowser
from config   import REPO, PR_STATE, OLLAMA_URL
from github   import fetch_prs, fetch_pr_files, fetch_coderabbit_sections, check_gh_auth, fetch_repo_context
from ollama   import check_ollama
from render   import build_conflict_html, build_isolated_html
from markdown_comment import publish_conflict_comments

OUT_DIR = os.path.dirname(os.path.abspath(__file__))


def _build_fallback_pr(raw):
    """Build a minimal PR dict when fetching fails — keeps the pipeline alive."""
    num = raw.get("number", 0)
    return {
        "number":     num,
        "title":      raw.get("title", f"PR #{num}"),
        "author":     raw.get("user", {}).get("login", "unknown"),
        "created_at": raw.get("created_at", ""),
        "body":       raw.get("body", "") or "",
        "files":      [],
        "coderabbit": None,
    }


def _build_pr_data(raw):
    """Fetch full data for one PR. Returns dict or raises on complete failure."""
    num    = raw["number"]
    author = raw["user"]["login"]
    title  = raw.get("title", "")[:55]

    files_error = False
    cr_error    = False

    try:
        files = fetch_pr_files(num)
    except Exception:
        files = []
        files_error = True

    try:
        coderabbit = fetch_coderabbit_sections(num)
    except Exception:
        coderabbit = None
        cr_error = True

    if files_error or cr_error:
        diagnostics = []
        if files_error:
            diagnostics.append("file fetch failed")
        if cr_error:
            diagnostics.append("CodeRabbit fetch failed")
        print(f"  WARNING PR #{num}: {', '.join(diagnostics)} — using partial data")

    return {
        "number":     num,
        "title":      raw.get("title", ""),
        "author":     author,
        "created_at": raw.get("created_at", ""),
        "body":       raw.get("body", "") or "",
        "files":      files,
        "coderabbit": coderabbit,
        "_incomplete": files_error or cr_error,
    }

def main():
    if {"-h", "--help"} & set(sys.argv[1:]) or not REPO or REPO.count("/") != 1:
        print(
            "Usage: python main.py owner/repo [-pc|--post-comments]"
            "   (or set TARGET_REPO=owner/repo in .env)"
        )
        return

    publish_comments = bool(
        {"-pc", "--post-comments"} & set(sys.argv[1:])
    )

    if not check_gh_auth():
        print("ERROR: gh not authenticated. Run: gh auth login")
        return

    if not check_ollama():
        print(f"ERROR: Ollama not reachable at {OLLAMA_URL}")
        return

    print(f"\nLoading project context for {REPO}...")
    repo_context, source = fetch_repo_context()
    print(f"  {'Using ' + source if source else 'No context.md, AGENTS.md or README.md found — running without context'}")

    print(f"\nFetching {PR_STATE} PRs for {REPO}...")
    raw_prs = fetch_prs()
    if not raw_prs:
        print(f"No {PR_STATE} PRs found (or {REPO} is not accessible with your gh login).")
        return

    print(f"Found {len(raw_prs)} PRs. Fetching walkthroughs...\n")

    # Per-PR error isolation: a single failing PR won't kill the whole run
    pr_data = []
    failed = 0
    for raw in raw_prs:
        num = raw["number"]
        print(f"  PR #{num} — {raw.get('title', '')[:55]}")
        try:
            pr = _build_pr_data(raw)
            pr_data.append(pr)
            if pr.get("_incomplete"):
                failed += 1
        except Exception as e:
            print(f"  ERROR PR #{num}: {e} — using fallback placeholder")
            pr_data.append(_build_fallback_pr(raw))
            failed += 1

    if failed:
        print(f"\n  {failed} PR(s) had fetch errors — results may be incomplete")

    if not pr_data:
        print("No PR data to analyse.")
        return

    # ── Step 2: Semantic clustering + deep analysis ──────────────────────────
    print(f"\nClustering {len(pr_data)} PRs by semantic similarity...")
    from grouping import resolve_groups  # slow import (torch); only once the checks have passed
    conflict_groups, isolated = resolve_groups(pr_data, repo_context)

    if publish_comments:
        print("\nPublishing comments to GitHub...")
        publish_conflict_comments(conflict_groups)

    print(f"\n  Conflict groups : {len(conflict_groups)}")
    print(f"  Isolated PRs    : {len(isolated)}")

    # ── Render ────────────────────────────────────────────────────────────────
    tree_path = os.path.join(OUT_DIR, "conflicts_tree.html")
    iso_path  = os.path.join(OUT_DIR, "isolated_prs.html")

    with open(tree_path, "w", encoding="utf-8") as f:
        f.write(build_conflict_html(conflict_groups))
    with open(iso_path, "w", encoding="utf-8") as f:
        f.write(build_isolated_html(isolated))

    print(f"\nOpening conflict tree -> {tree_path}")
    webbrowser.open(f"file:///{tree_path}")
    time.sleep(1)
    print(f"Opening isolated PRs  -> {iso_path}")
    webbrowser.open(f"file:///{iso_path}")
    print("\nDone.")


if __name__ == "__main__":
    main()
