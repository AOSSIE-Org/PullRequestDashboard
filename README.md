<div align="center">
<h1>PR Dashboard</h1>
<h3>See which open pull requests overlap, and what order to merge them in</h3>
</div>

**PR Dashboard** is a command-line tool that helps maintainers work through a backlog of pull requests on any GitHub repository.

* **Why:** when several PRs solve the same problem or touch the same code, maintainers often find out only after merging one of them.
* **Who:** maintainers of any GitHub repository with more than a handful of open PRs.
* **What:** it fetches the PRs with the GitHub CLI, groups the ones that solve the same problem, and asks a local model to explain each group and suggest a merge order. It writes two HTML reports and opens them in your browser.
* **How:** `python main.py your-org/your-repo`. It needs `gh` and Ollama; nothing else.

Everything runs on your machine: no API fees, and no code is sent anywhere except the `gh` calls to GitHub.

**Example:** [AOSSIE's example output](https://aossie-org.github.io/PullRequestDashboard/) shows the two reports for a real repository.

---

## 🚀 Key Features

* **PR Grouping**: Embeds each PR's title and review summary with sentence-transformers (`all-MiniLM-L6-v2`) and groups the ones that solve the same problem. No model call is needed for grouping.
* **Conflict Graph**: `conflicts_tree.html` shows each group of overlapping PRs, with a local model's explanation of why they conflict, which PR to prefer, a suggested merge order, and each PR's risk.
* **Isolated PRs**: `isolated_prs.html` lists PRs that didn't join a group. Grouping compares what PRs do (title and review summary), not which files they change, so two isolated PRs can still edit the same file: check for overlapping files before merging.
* **Project-Aware**: The model is given a short summary of your project, taken from the repository's `AGENTS.md` or `README.md`, or from your own `context.md`.
* **Fully Local**: Grouping and analysis run on your machine through Ollama.

---

## 💻 Tech Stack

* **GitHub access**: GitHub CLI (`gh`)
* **Embeddings & Grouping**: sentence-transformers (`all-MiniLM-L6-v2`)
* **Local Model Server**: Ollama (default `llama3.2`)
* **Programming Language**: Python 3.10+
* **Reports**: static HTML

---

## 🏁 Getting Started

### 1. Get the code

Click **Use this template** at the top of this page to make your own copy, or clone this repository directly:

```bash
git clone https://github.com/AOSSIE-Org/PullRequestDashboard.git
cd PullRequestDashboard
```

### 2. Install

* **Python 3.10+**
* **[Ollama](https://ollama.com/download)**, then pull a model: `ollama pull llama3.2`
* **[GitHub CLI](https://cli.github.com/)**, logged in with `gh auth login`. The account needs read access to the repository you analyse.

```bash
python -m venv venv
source venv/bin/activate        # Windows (PowerShell): .\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

The first run downloads the embedding model (about 90 MB).

### 3. Run

```bash
python main.py your-org/your-repo
```

The two reports open in your browser when the run finishes:

* `conflicts_tree.html`: groups of PRs that solve the same problem, with a suggested merge order.
* `isolated_prs.html`: PRs that didn't join any group. They can still touch the same files as other PRs.

Each group and each isolated PR is one call to the local model, so a run over 20 PRs takes a few minutes on an ordinary computer.

#### Optional: post conflict comments on GitHub

If you'd rather see conflict warnings right on the pull requests instead of switching to the HTML report, PR Dashboard can leave a short comment on each conflicting PR (isolated PRs are left alone):

```bash
python main.py your-org/your-repo --post-comments   # or -pc
```

It prints a preview of each comment first (and whether it will post a new comment or update an existing one), then asks for confirmation (`[y/N]`) before touching GitHub. If a PR already has one of your comments from an earlier run, it updates that comment instead of leaving a duplicate. It also remembers which groups you've already commented on in `.pr_conflict_cache.json`, so re-running won't spam PRs whose conflicts haven't grown (even if one of the PRs gets closed). You'll just need a `gh` login with permission to comment on the repo.

### Optional settings

To avoid typing the repository every time, copy `.env.example` to `.env` and set `TARGET_REPO`. Other settings:

| Setting | Default | What it does |
|---|---|---|
| `PR_STATE` | `open` | Which PRs to analyse: `open`, `closed` or `all`. |
| `PR_LIMIT` | `20` | How many of the most recently updated PRs to analyse (up to 100). |
| `OLLAMA_MODEL` | `llama3.2:latest` | Local model used to explain groups and PRs. |
| `OLLAMA_URL` | `http://localhost:11434/api/generate` | Where Ollama runs. |

Grouping sensitivity is set by `THRESHOLD` and `MIN_SIZE` at the top of [`grouping.py`](./grouping.py).

### Getting better results

* **Use an AI reviewer such as [CodeRabbit](https://coderabbit.ai).** PR Dashboard groups PRs by the summary it posts on each PR. Without one, it groups by PR title alone, which is much less accurate.
* **Give the model a short project summary.** It reads the first 1,000 characters of your repository's `AGENTS.md`, or `README.md` if there is no `AGENTS.md`. If those don't start with a clear description, put a short `context.md` (what the project is and how its code is organized) next to `main.py`; it is used instead.

---

## 🛠️ Development

Before committing, make sure your code passes the linting and style checks. We use `pre-commit` to validate code formatting and hygiene:

```bash
# Install pre-commit
pip install pre-commit
pre-commit install

# Run checks on all files
pre-commit run --all-files
```

Code style:

* **PEP 8 Compliance**: Follow the PEP 8 style guide for formatting and conventions.
* **Formatting**: We use `black` style formatting (enforced via pre-commit hooks).
* **Type Hints**: Use type hints where applicable (e.g., `def load_context() -> str`).
* **Docstrings**: Write descriptive docstrings for functions, methods, and classes explaining their input parameters and return types.
* Remove `print` statements and debugging logs before committing; use the standard Python logger or appropriate UI printouts instead.

---

## 🙌 Contributing

Contributions are welcome. See the [Contribution Guidelines](./CONTRIBUTING.md), and post your PR and issue updates in the [project's Discord channel](https://discord.com/channels/1022871757289422898/1458764598562783323).

---

## 📍 License

This project is licensed under the GNU General Public License v3.0. See the [LICENSE](LICENSE) file for details.
