---
name: fix-snipsnap-report
description: "Apply the findings of a snipsnap JSON report (dead code, test-only code, duplicate functions) to a Python codebase: verify each finding, delete or merge the code, clean up imports, and confirm with tests, linters and a re-scan. Use when the user provides a snipsnap report.json, says 'fix the snipsnap report', 'remove the dead code snipsnap found', 'clean up snipsnap findings', or asks to run snipsnap and fix what it finds."
---

# Fixing a snipsnap report

snipsnap finds dead code, code only used by tests, and duplicate functions. This skill turns its `report.json` into code changes. The report is **name-based and static**, so every finding is a _candidate_: verify before you delete.

## Every finding gets a terminal outcome

A finding that is neither fixed nor ignored is reported again on the next run, where it is verified again and skipped again: the same cost, forever. So each finding must end in exactly one of two **terminal outcomes**:

- **FIXED**: the code is deleted or merged.
- **IGNORED**: its `hash` is in `ignore-findings` in `[tool.snipsnap]` (or passed as `--ignore-finding`), with a `#` comment giving the concrete evidence.

"Skipped", "left for later" and "unsure" are not outcomes. Ignoring is for findings where you can **argue against the change**:

- _false positive_: used through something the scan cannot see (framework hook, entry point, plugin registry, string or `getattr` lookup, serialization, an external consumer);
- _the change would break or alter something_: public API of a published package, differing behaviour between `similar` duplicates (name the difference), an import cycle or coupling a merge would introduce;
- _intentionally kept_: a deliberate duplicate or a documented extension point.

It is **not** for work you chose not to do: the fix is laborious, spans many files, needs awkward test changes, or you are merely unsure. Unsure means investigate (grep, read callers and tests) until you can name the evidence either way. The ignore comment states that evidence (e.g. `# registered in plugins.py:12 and loaded by name`), never a generic "not sure" or "skipped".

Work through the report finding by finding and account for every `hash`. If you have a user to ask, they decide the ambiguous cases, and their decision is again FIXED or IGNORED. If you are running non-interactively (the prompt says so, or says nobody can answer), you decide: do the work or ignore with evidence. Finish with a scan that reports nothing (step 6).

## 1. Get and check the report

- If the user gave a report path, use it. Otherwise produce one (`--with-source` makes stale-report checks easy):
  - `snipsnap scan --with-source -o report.json <dirs>`
  - If `snipsnap` is not on PATH, this file lives in the snipsnap checkout: resolve its real path (it is usually symlinked into `~/.claude/skills`), and run `uv run --project <checkout> snipsnap scan ...` or install it with `uv tool install --editable <checkout>`.
  - Pass **every** Python directory including tests, or the test-only analysis is empty.
  - snipsnap reads an optional `[tool.snipsnap]` table in the nearest `pyproject.toml` (`include`, `exclude`, `ignore`, ...). **Don't assume it exists.** Check for it first (`grep -n 'tool.snipsnap' pyproject.toml`, also in parent directories of the scan root). If it is there, a plain `scan` honours it, so don't pass flags that undo it. If it is missing, snipsnap runs with built-in defaults that know nothing about this project's migrations, generated or vendored code, or entry points: tell the user, and ask which paths to `--ignore` (analyzed, not reported) or `--exclude` (not analyzed) before scanning. Pass those as command line flags; don't create the config table unless asked.
  - A report the user hands you doesn't record which config produced it. Ask how it was generated, or re-scan with the setup above.
  - Exit code 2 means a config or argument error: fix that, don't ignore it.
  - Files in `.gitignore` are skipped automatically.
- Require `version == 1`; stop and tell the user otherwise.
- All finding `path`s are relative to the report's `root`, not the cwd. Resolve them against `root`, and refuse to touch files outside it.
- If the report is older than the files it points at, or a finding's `source` no longer matches the file at `path:line-end_line`, the line numbers are stale. Re-scan instead of guessing.

List findings per file, **highest line first** (deleting bottom-up keeps earlier line numbers valid):

```sh
jq -r '[.dead_code[]|{id,kind,path,line,end_line,qualname}] | group_by(.path)[]
       | sort_by(-.line)[] | "\(.path):\(.line)-\(.end_line) \(.kind) \(.qualname) \(.id)"' report.json
```

## 2. Prepare

- Run `git status` and note the current branch. If the tree has unrelated uncommitted changes, tell the user and work only on the files in the report; never stage those files later.
- Find the project's check commands: CI config (`.github/workflows`), `pyproject.toml`, README, Makefile/justfile. You need four: **formatter**, **linter**, **type checker** (if the project has one) and **tests** (e.g. `ruff format`, `ruff check`, `ty check`/`mypy`, `pytest`; prefix with `uv run` in uv projects). Prefer exactly what CI runs.
- Establish a baseline by running them all before editing. Record what already fails so you don't blame yourself for it.

## 3. Dead code (`dead_code`)

Apply automatically once each finding passes verification. For every finding:

1. **Verify it is really unused.** Grep the whole repo (not just `.py`) for the bare `name`: configs, YAML/TOML, templates, docs, CLI entry points, `getattr`/string lookups, plugin registries, serialization (pydantic/ORM field and hook names), framework conventions (Django, pytest fixtures, Click commands, Lambda handlers, `__all__`). Same-name definitions elsewhere hide each other in snipsnap, so a hit on an unrelated same-named thing does not make it used, but a dynamic reference does.
2. **Library or public API?** If the project is a published package and the item is exported (in `__init__.py`, `__all__`, or documented), do not delete it: IGNORE it (comment: public API).
3. **Delete it** with Edit, not sed:
   - function/method/class: remove lines `line`..`end_line`, plus a directly preceding comment that belongs to it, and collapse the extra blank lines so spacing stays PEP 8.
   - if removing leaves an empty body (a class with only that method, an `if`/`else` branch), put `pass` or `...` there rather than leaving invalid code.
   - `import`: remove only the unused _name_. For `import a, b` or `from x import a, b` keep the others; drop the whole statement only if nothing remains. Do not remove imports with `# noqa`, imports inside `try/except ImportError`, or imports that exist for side effects: IGNORE them (comment: the side effect or reason).
   - `variable`: remove the assignment statement (`line`..`end_line`). For chained assignments (`a = b = 1`) remove only the reported name. If the right-hand side has side effects (a call that registers, writes or connects), keep it as a bare expression statement instead (if the scan still reports that statement, IGNORE it). Do not remove variables that settings loaders, templates or plugins read by name (e.g. Django `settings.py`): IGNORE them.

4. **Clean up the fallout.** Deleting code can orphan imports. Run the linter's unused-import fix (`ruff check --select F401 --fix <files>`) or remove them by hand.

If a finding is a false positive because the code is invoked from outside the scanned code (migrations, framework entry points, scripts), do not delete it: IGNORE it by putting its `hash` in `ignore-findings`, with a comment naming what invokes it. If `[tool.snipsnap]` does not exist, ask the user before creating it, unless they already approved ignoring findings or you are running non-interactively with that approval. When many findings share one cause (e.g. a whole directory of migrations), suggest an `ignore` glob (analyzed, not reported; its calls still count as usage) or, for code that should not be analyzed at all, `exclude`, instead of dozens of hashes; until the user agrees, ignore by hash. Each is available in `[tool.snipsnap]` or as an `--ignore`/`--exclude`/`--ignore-finding` flag.

Deleting code can make _more_ code dead (callees of the removed code). That is expected: after finishing the pass, re-scan and repeat until no new dead-code findings appear (cap at 5 rounds, and say so if you hit it).

## 4. Test-only code (`test_only`)

These have no production callers, only tests. Removing them means **deleting tests too**, so do not do this silently.

- Show the user the list (`qualname`, `tested_by`) and ask which to remove, unless they already said to remove all or you are running non-interactively. Items the user wants to keep are IGNORED.
- For each item to remove: delete the definition, then delete only the test functions/fixtures/imports that exist to exercise it. Remove a whole test file only if nothing else is left in it. A test that also covers other code stays; just drop the part that used the removed item.
- Anything that is intentional public API is IGNORED (comment: public API, or what consumes it).

## 5. Duplicates (`duplicates`)

Merge only after showing the user the plan, unless they said to merge everything or you are running non-interactively. Each group ends FIXED (merged) or IGNORED (the group's `hash`, with the reason it must stay duplicated).

- **`similar` groups are not equivalent.** Read the differences. If they are incidental (naming, ordering, a literal every caller can pass as a parameter) and a merge keeps behaviour identical, merge them. If the differences are meaningful, IGNORE the group and name the difference in the comment. With a user, show the differences and let them decide.
- **`exact` groups** are equal after ignoring function names, docstrings, annotations, decorators and parameter/local names. Before merging check what that normalization hides:
  - callers passing **keyword arguments** that use a different parameter name;
  - **decorators** that differ (`@staticmethod`, `@lru_cache`, `@property`, framework decorators);
  - methods in different classes: they depend on `self`/`cls` state, so do not hoist them blindly. Merge when it is straightforward (a shared helper taking the state as arguments, or a common base class that already exists); otherwise IGNORE the group and say which state or hierarchy prevents it.
- Pick one canonical copy: prefer the one with the best name, docstring and annotations, living in the module the others can import without creating an import cycle. Delete the others, update their callers and imports to use the canonical one, and keep the canonical copy's docstring and types.
- If the callers are in many files, do it one duplicate at a time and run the tests between merges.

## 6. Verify

1. Run the formatter (apply it, only to the files you changed), then the linter, type checker and tests, the same ones as the baseline. Any new failure is yours: fix it or revert that edit. Do not proceed to step 7 while anything is newly red.
2. Re-run snipsnap with the same arguments plus `--strict`. The result must be **empty** (exit code 0): fixed findings are gone and ignored hashes no longer appear. Anything still reported has no terminal outcome. Resolve it (FIXED or IGNORED) and re-scan; new findings are cascades from your deletions, so handle them the same way. Cap at 5 rounds and say so if you hit it.
   Also check that every `hash` in the original report is accounted for: FIXED, or in `ignore-findings` with a comment. Each ignore comment must name concrete evidence, so reread them and replace any that just say "unsure" or "skipped" by doing the work.
3. `git diff --stat` to confirm only intended files changed.

## 7. Report back, then offer to ship

Short summary: counts removed or merged per category, each finding **ignored with the reason** (public API, dynamic use found, `similar` duplicates that differ), and baseline vs. final status of format, lint, types and tests. There is no "skipped" list: every finding was fixed or ignored. The one exception is an interactive session where the user has not yet answered a question; list those as awaiting their decision.

Then, only if everything in step 6 passed, ask the user whether to commit and push / open a PR. Don't commit, push or open a PR before they agree, and a yes covers only what they agreed to.

- **Commit:** stage the changed files by name (never `git add -A`, never unrelated pre-existing changes), and commit with a message summarizing what was removed or merged, following the repo's message style. If the current branch is the default branch (`main`/`master`), create a branch first (e.g. `snipsnap/cleanup-<date>`) unless the user says otherwise. Never skip hooks; if a hook fails, fix the cause and make a new commit.
- **Push / PR:** push the branch with `-u`, never force-push. Open the PR with `gh pr create` if asked: the body lists counts per category, what was ignored and why, and the check results. Return the PR URL.
- If checks fail and you can't fix them, don't offer to ship; report the failures instead.

## Rules of thumb

- When unsure whether something is used, investigate until you know. A false deletion costs more than a missed one, so if a plausible use remains that you cannot rule out, IGNORE the finding and name that use in the comment. Never just leave it: an unresolved finding is re-verified on every run.
- Edit files with the Edit tool, bottom-up per file; never regenerate whole files.
- Never commit, push or open a PR without the user's agreement (step 7).
- Don't "improve" surrounding code. Only change what the report calls for plus the direct cleanup it causes.
