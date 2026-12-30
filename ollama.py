"""
ollama.py — Ollama interactions with retry hardening
Flow:
  1. group_prs_pass()    — one combined call: all PR walkthroughs + repo context -> groupings
  2. analyse_group()     — deep call per conflict group (all PRs in group together)
  3. analyse_single_pr() — for isolated PRs
"""

import json, re, time
import urllib.request, urllib.error

from config import OLLAMA_URL, OLLAMA_MODEL, repo_name

MAX_RETRIES   = 3
BASE_DELAY    = 2   # seconds, doubles each retry
REQUEST_TIMEOUT = 180  # seconds per attempt


def _escape_stray_quotes(text):
    """Escape quotes/control chars a small local model left unescaped inside JSON
    string values (e.g. `"approach": "adds "quick" validation"`), which otherwise
    breaks the parser with 'Expecting , delimiter'. A closing `"` is only accepted
    as-is if it's followed (after whitespace) by `,` `}` `]` `:` or end of text —
    any other `"` found while inside a string is treated as stray content and escaped."""
    out = []
    in_string = False
    escape = False
    n = len(text)
    for i, c in enumerate(text):
        if in_string:
            if escape:
                out.append(c)
                escape = False
            elif c == "\\":
                out.append(c)
                escape = True
            elif c == '"':
                j = i + 1
                while j < n and text[j] in " \t\r\n":
                    j += 1
                if j >= n or text[j] in ',}]:':
                    out.append(c)
                    in_string = False
                else:
                    out.append('\\"')
            elif c == "\n":
                out.append("\\n")
            elif c == "\r":
                continue
            elif c == "\t":
                out.append("\\t")
            else:
                out.append(c)
        else:
            if c == '"':
                in_string = True
            out.append(c)
    return "".join(out)


def _strip_trailing_commas(text):
    """Remove commas directly before } or ] — but not inside string values."""
    out = []
    in_string = False
    escape = False
    n = len(text)
    for i, c in enumerate(text):
        if in_string:
            out.append(c)
            if escape:
                escape = False
            elif c == "\\":
                escape = True
            elif c == '"':
                in_string = False
        elif c == '"':
            in_string = True
            out.append(c)
        elif c == ",":
            j = i + 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            if j < n and text[j] in "}]":
                continue
            out.append(c)
        else:
            out.append(c)
    return "".join(out)


def _parse_json_lenient(text):
    """Try a straight parse, then progressively repair common LLM JSON mistakes
    (trailing commas, unescaped inner quotes) before giving up."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    no_trailing_commas = _strip_trailing_commas(text)
    try:
        return json.loads(no_trailing_commas)
    except json.JSONDecodeError:
        pass
    return json.loads(_escape_stray_quotes(no_trailing_commas))


def _call(prompt, retries=MAX_RETRIES):
    payload = json.dumps({
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "format": "json",  # makes Ollama return complete, valid JSON (small models drop the closing brace)
        "options": {"temperature": 0.1, "num_predict": 2000}
    }).encode("utf-8")

    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(
                OLLAMA_URL, data=payload,
                headers={"Content-Type": "application/json"}, method="POST"
            )
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
                body = resp.read().decode("utf-8")
                if not body.strip():
                    print(f"    Ollama empty body (attempt {attempt}/{retries})")
                    if attempt < retries:
                        time.sleep(BASE_DELAY * attempt)
                    continue
                raw = json.loads(body).get("response", "").strip()
                if not raw:
                    print(f"    Ollama empty response field (attempt {attempt}/{retries})")
                    if attempt < retries:
                        time.sleep(BASE_DELAY * attempt)
                    continue
                raw = re.sub(r"```json|```", "", raw).strip()
                m = re.search(r"\{.*\}", raw, re.DOTALL)
                return _parse_json_lenient(m.group(0) if m else raw)
        except json.JSONDecodeError as e:
            print(f"    Ollama JSON parse error (attempt {attempt}/{retries}): {e}")
        except urllib.error.URLError as e:
            print(f"    Ollama connection error (attempt {attempt}/{retries}): {e}")
        except TimeoutError:
            print(f"    Ollama timed out after {REQUEST_TIMEOUT}s (attempt {attempt}/{retries})")
        except Exception as e:
            print(f"    Ollama error (attempt {attempt}/{retries}): {e}")
        if attempt < retries:
            delay = BASE_DELAY * attempt
            print(f"    Retrying in {delay}s...")
            time.sleep(delay)
    print(f"    Ollama call failed after {retries} retries")
    return None


def check_ollama():
    try:
        # GET /api/tags on the same base as OLLAMA_URL, so a reverse-proxy prefix is kept.
        base = OLLAMA_URL.rsplit("/api/", 1)[0]
        urllib.request.urlopen(f"{base}/api/tags", timeout=3)
        return True
    except Exception:
        return False


def group_prs_pass(pr_data, repo_context=""):
    """Pass ALL PR walkthroughs + changes in one prompt. Returns Ollama's grouping."""
    context_block = ""
    if repo_context:
        context_block = f"""== REPO CONTEXT ==
{repo_context}
== END CONTEXT ==

"""

    pr_blocks = ""
    for pr in pr_data:
        cr = pr.get("coderabbit") or {}
        wt = cr.get("walkthrough", "not available")
        ch = cr.get("changes", "")
        pr_blocks += f"""
--- PR #{pr['number']} by {pr['author']} ---
Title: {pr['title']}
Files: {', '.join(pr['files'][:15])}
Walkthrough:
{wt}
Changes:
{ch}
"""

    pr_num_list = [pr["number"] for pr in pr_data]
    prompt = f"""{context_block}You are reviewing pull requests for {repo_name()}.

Below are {len(pr_data)} pull requests with their full CodeRabbit walkthroughs and changes.
{pr_blocks}

The ONLY valid PR numbers are: {pr_num_list}
Do NOT use any other PR numbers. Do NOT invent PR numbers.

Your task: group these PRs by the PROBLEM they solve, not by files.
Two PRs belong in the same group if they solve the same problem, even with different approaches.

Respond ONLY with a JSON object. No explanation. No markdown fences.
{{
  "groups": [
    {{
      "problem": "exact problem this group solves, 1 sentence",
      "problem_category": "one of: persistence, mempool, networking, validation, cli, testing, refactor, security, other",
      "pr_numbers": [list of PR numbers],
      "is_conflict": true or false
    }}
  ]
}}

STRICT RULES:
- Every PR number must appear in EXACTLY ONE group. Never repeat a PR number.
- A group with one PR is fine (isolated, is_conflict: false)
- is_conflict = true ONLY if 2 or more PRs are solving the same specific problem with different technical approaches
- Do NOT create multiple groups for the same PR
- Do NOT split a single PR across groups
- Total PR numbers across all groups must equal exactly {len(pr_data)}, no more no less.
"""
    valid_nums = set(pr["number"] for pr in pr_data)
    print("  Running combined grouping pass (all PRs together)...")
    result = _call(prompt)
    if not result or "groups" not in result:
        print("  Grouping failed — falling back to one group per PR")
        return [{"problem": pr["title"], "problem_category": "other",
                 "pr_numbers": [pr["number"]], "is_conflict": False}
                for pr in pr_data]

    cleaned = []
    hallucinated = []
    for g in result["groups"]:
        real = [n for n in g.get("pr_numbers", []) if n in valid_nums]
        fake = [n for n in g.get("pr_numbers", []) if n not in valid_nums]
        if fake:
            hallucinated.extend(fake)
        if real:
            cleaned.append({**g, "pr_numbers": real})

    if hallucinated:
        print(f"  WARNING: Ollama hallucinated PR numbers {hallucinated} — stripped")

    return cleaned


def analyse_group(group_meta, prs_in_group, repo_context=""):
    """Deep analysis of a conflict group — all PRs passed together."""
    context_block = f"Repo context:\n{repo_context[:1000]}\n\n" if repo_context else ""

    pr_blocks = ""
    for pr in prs_in_group:
        cr = pr.get("coderabbit") or {}
        wt = cr.get("walkthrough", "")[:600]
        ch = cr.get("changes", "")[:400]
        pr_blocks += f"""
PR #{pr['number']} by {pr['author']}:
Files: {', '.join(pr['files'][:10])}
Walkthrough: {wt}
Changes: {ch}
"""

    prompt = f"""{context_block}These PRs all solve the same problem: "{group_meta['problem']}"
But they use different approaches. Analyse them together.
{pr_blocks}

Respond ONLY with a JSON object. No explanation. No markdown fences.
{{
  "shared_problem": "precise problem all PRs are solving",
  "shared_goal": "what all approaches agree on",
  "pr_analyses": [
    {{
      "pr_number": <number>,
      "approach": "how this PR solves the problem, 2 sentences",
      "what_changed": "3 key changes separated by |",
      "strengths": "1 sentence",
      "weaknesses": "1 sentence",
      "outcome_if_merged": "1 sentence",
      "open_questions": "questions for reviewer separated by |",
      "risk": "low or medium or high",
      "summary": "one sentence TL;DR"
    }}
  ],
  "why_they_conflict": "why these approaches conflict, 2 sentences",
  "if_merge_sequence": "recommended merge order and why, 2 sentences",
  "recommendation": "which PR to prefer and why, 2 sentences",
  "preferred_pr": "PR number as string, or both, or neither"
}}"""

    result = _call(prompt)

    required_group_fields = (
        "shared_problem", "shared_goal", "why_they_conflict",
        "if_merge_sequence", "recommendation", "preferred_pr"
    )
    required_pr_fields = (
        "approach", "what_changed", "strengths", "weaknesses",
        "outcome_if_merged", "open_questions", "summary"
    )
    valid_risks = {"low", "medium", "high"}

    if (
        not isinstance(result, dict)
        or any(not isinstance(result.get(field), str)
               for field in required_group_fields)
        or not isinstance(result.get("pr_analyses"), list)
    ):
        return None

    validated_analyses = []
    for analysis in result["pr_analyses"]:
        if (
            not isinstance(analysis, dict)
            or not isinstance(analysis.get("pr_number"), int)
            or isinstance(analysis.get("pr_number"), bool)
            or any(not isinstance(analysis.get(field), str)
                   for field in required_pr_fields)
            or not isinstance(analysis.get("risk"), str)
            or analysis["risk"].lower() not in valid_risks
        ):
            return None

        analysis["risk"] = analysis["risk"].lower()
        validated_analyses.append(analysis)

    result["pr_analyses"] = validated_analyses
    return result


def analyse_single_pr(pr, repo_context=""):
    context_block = f"Repo context:\n{repo_context[:800]}\n\n" if repo_context else ""
    cr = pr.get("coderabbit") or {}
    wt = cr.get("walkthrough", "")[:800]
    ch = cr.get("changes", "")[:400]

    prompt = f"""{context_block}Analyse this pull request for {repo_name()}.

PR #{pr['number']}: {pr['title']}
Author: {pr['author']}
Files: {', '.join(pr['files'][:15])}
Walkthrough: {wt}
Changes: {ch}

Respond ONLY with a JSON object. No explanation. No markdown fences.
{{
  "approach": "2 sentences",
  "what_changed": "3 key changes separated by |",
  "strengths": "1 sentence",
  "weaknesses": "1 sentence",
  "outcome_if_merged": "1 sentence",
  "open_questions": "separated by |",
  "risk": "low or medium or high",
  "summary": "one sentence TL;DR"
}}"""

    result = _call(prompt)

    required_fields = (
        "approach", "what_changed", "strengths", "weaknesses",
        "outcome_if_merged", "open_questions", "summary"
    )
    valid_risks = {"low", "medium", "high"}

    if (
        not isinstance(result, dict)
        or any(not isinstance(result.get(field), str) for field in required_fields)
        or not isinstance(result.get("risk"), str)
        or result["risk"].lower() not in valid_risks
    ):
        return {
            "approach": "Could not analyse.",
            "what_changed": pr["title"],
            "strengths": "Unknown",
            "weaknesses": "Unknown",
            "outcome_if_merged": "Unknown",
            "open_questions": "",
            "risk": "medium",
            "summary": f"Analysis unavailable: invalid model response for PR #{pr['number']}."
        }

    result["risk"] = result["risk"].lower()
    return result
