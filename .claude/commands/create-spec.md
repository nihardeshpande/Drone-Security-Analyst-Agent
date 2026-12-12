---
description: Create an implementation-ready spec for one feature (works on new or existing projects)
argument-hint: "<feature_number> <feature_name>"
---

# Feature Spec Generator

Arguments: `$1` = feature number, `$2` = feature name. Example: `/spec 3 expense-analytics`

## 0. Pre-flight

Run these in order. Warn and continue where noted; stop only where noted.

```bash
# Git repo? If not, skip all branch steps and continue.
git rev-parse --is-inside-work-tree 2>/dev/null || echo "NO_GIT"

# Dirty tree? STOP and tell the user to commit or stash.
git diff --quiet && git diff --cached --quiet || echo "DIRTY"

# Slug and zero-padded number
slug=$(echo "$2" | tr '[:upper:]' '[:lower:]' | sed 's/[^a-z0-9]/-/g;s/--*/-/g;s/^-//;s/-$//')
num=$(printf "%02d" "$1")

# Base branch: main, else master, else current
base=$(git show-ref --verify --quiet refs/heads/main && echo main || (git show-ref --verify --quiet refs/heads/master && echo master || git branch --show-current))
git checkout "$base"
# Pull only if a remote exists
git remote | grep -q . && git pull origin "$base"

# Unique branch name (-02, -03 if taken)
branch="feature/$num-$slug"; n=1; orig="$branch"
while git show-ref --verify --quiet "refs/heads/$branch"; do n=$((n+1)); branch="$orig-$(printf '%02d' $n)"; done
git checkout -b "$branch"
```

## 1. Understand the project

- If source code exists: read the structure, the files relevant to this feature, models/schema, existing conventions, and anything this feature touches. Do not assume the architecture; verify it.
- If the project is new or empty: read `CLAUDE.md`, `architecture.md`, `features.md`, or the README, whichever exist. The spec must follow those and say which parts are not built yet.
- Read specs already in `.claude/specs/` so this one stays consistent with them and states its dependencies on them.
- Read `.claude/specs/features.md` and locate feature number `$1` (`$2`). That entry is the source of truth for this spec: its description, **Consists of**, **Deps** and **Acceptance** lines must drive this spec's Scope, Functional requirements, Testing requirements and Acceptance checklist. If the feature is not listed there, STOP and tell the user. If any **Deps** feature has no spec yet, mark it as an unbuilt dependency in the spec's Scope.

## 2. Analyse the feature

Identify the problem solved, the inputs and outputs, the user or system flow, edge cases, dependencies on existing features, and failure modes. Prefer reusing existing patterns. Avoid unnecessary complexity.

## 3. Write the spec

Create `.claude/specs/<NN>-<slug>.md` (create the folder if needed).

Always include:
- **Overview**: feature number, name, purpose, problem, expected outcome
- **Scope**: included, excluded, constraints, dependencies on other features
- **User stories** with acceptance criteria (users can be people or other system components)
- **Functional requirements**: numbered FR-1, FR-2, ..., each testable and unambiguous
- **Non-functional requirements**: only those that matter here (performance, reliability, cost, security, maintainability)
- **Flow**: from trigger to final outcome
- **Edge cases and error handling**
- **Testing requirements**: unit, integration and edge-case tests, with concrete example inputs and expected outputs
- **Implementation plan**: small ordered phases, each independently verifiable
- **Acceptance checklist**: measurable done-conditions

Include only when relevant, otherwise write one line "Not applicable: <reason>":
- UI/UX (screens, states: loading, empty, error, success; responsive behaviour)
- Backend / API contract (method, route, auth, request, response, errors)
- Data model (tables, fields, constraints, indexes, migrations)
- Security considerations
- External services and cost/rate limits (free-tier limits, caching, fallbacks)

## 4. Quality bar

- Grounded in the actual codebase or project docs; nothing invented that is unrelated to the feature
- Specific enough for a coding agent to implement without asking questions
- Requirements are clearly separated from suggestions (label suggestions "Optional")
- No overengineering; consider backward compatibility with existing features

## 5. Output

Create the spec file only. Do not implement the feature, modify source code, change the database or create migrations. Do not commit.

Then print: the spec path, the branch name, the feature's number, name and tier from `features.md`, a 3-line summary, the list of FRs, and the implementation phases. If the spec can't be created, explain why.