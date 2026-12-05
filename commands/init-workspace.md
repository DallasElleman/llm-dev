---
description: Initialize a new workspace for multi-project llm-dev management
argument-hint: <workspace-name> [--path PATH]
allowed-tools: Bash(*), run_terminal_command, Read, read_file, Write, Glob, Edit, search_replace
---

# Initialize New Workspace

Create a new workspace structure for managing multiple llm-dev projects.

## Workspace vs Project

- **Workspace**: A root directory containing multiple projects, with shared configuration
- **Project**: An individual codebase with its own archive and settings

## Phase 1: Gather Information

**Workspace name**: $ARGUMENTS (first argument)

If workspace name not provided, ask the user for:
1. Workspace name (e.g., "dev", "work", "research")
2. Workspace description (1-2 sentences, optional)
3. Target path (default: current directory)

## How to Use

Run the init-workspace handler:

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/init-workspace.py "$@"
```

`${CLAUDE_PLUGIN_ROOT}` is the llm-dev plugin's install directory; Claude Code
and Grok substitute its absolute path before you read this file. If a handler
path in this file still begins with a literal `${`, your harness did not
substitute it (e.g. Codex): use `$GROK_PLUGIN_ROOT` or `$CLAUDE_PLUGIN_ROOT`
if set and non-empty in your shell, otherwise the directory above this file's
`commands/` directory (for a Codex migrated skill, three levels above its
`SKILL.md`). Never expand an empty variable or pick a plugin-cache version by
hand.

**Arguments**:
- `<workspace-name>` - Workspace name (or will prompt)
- `--path PATH` - Target directory (default: current directory)
- `--description DESC` - Workspace description (or will prompt)
- `--dry-run` - Preview without making changes

## Execution

The handler implements all 7 phases:

**Phase 2: Locate Template** - Validate .workspace-template exists

**Phase 3: Create Workspace Structure** - Copy template files

**Phase 4: Replace Placeholders** - Replace {{WORKSPACE_NAME}}, {{WORKSPACE_DESCRIPTION}}

**Phase 5: Initialize Git Repository** - Initialize git repo

**Phase 6: Initial Commit** - Create initial commit

Execute:
```bash
python3 ${CLAUDE_PLUGIN_ROOT}/commands/handlers/init-workspace.py "$@"
```

## Phase 7: Summary

Report to user:
- Workspace created at: `$WORKSPACE_PATH`
- Structure overview
- Next steps:
  - Customize CLAUDE.md with workspace-specific guidance
  - Create first project: `/llm-dev:init-project my-project`
  - Run `/llm-dev:init-session` to start tracking conversations
