# revup squash-merge

Squash merge a topic's PR and cascade rebase all dependent topics.

## Synopsis

```
revup squash-merge [topic] [options]
```

## Description

The `squash-merge` command performs a squash merge of a topic's pull request via the GitHub API, and then automatically rebases all topics that depend on it (topics that are stacked on top).

This is particularly useful when working with stacked PRs. When you merge the bottom PR in a stack, all PRs above it need to be rebased onto the new base. This command automates that entire process.

## What it does

1. **Squash merges the specified topic's PR** into its base branch using the GitHub GraphQL API
2. **Fetches the updated base branch** to get the new merge commit
3. **For each dependent topic** (in topological order):
   - Cherry-picks all commits onto the new base
   - Force pushes the rebased branch
   - Updates the PR's base branch if needed (e.g., if it was pointing to the merged topic's branch)
4. **Recursively handles the entire dependency tree**, so topics stacked multiple levels deep are also rebased correctly
5. **Optionally deletes the merged branch** with `--delete-branch`

## Options

`topic`
: The name of the topic to squash merge. This is the topic name from your commit tags (e.g., `Topic: my-feature`).

`-b, --base-branch`
: The base branch to use when parsing topics. If not specified, revup will auto-detect it.

`-e, --relative-branch`
: The relative branch to use when parsing topics.

`-s, --skip-confirm`
: Skip the confirmation prompt before merging.

`-d, --dry-run`
: Show what would be done without actually merging or pushing anything.

`-t, --status`
: Show all topics and their expected branch names without performing any actions. Useful for debugging branch name mismatches.

`-D, --delete-branch`
: Delete the merged topic's branch from the remote after squash merging. This is safe because all dependent branches have already been rebased.

`--uploader`
: Override the uploader name used in branch naming.

`--branch-format`
: The branch naming format to use. Options: `user+branch`, `user`, `branch`, `none`. Default: `user+branch`.

## Configuration

The `squash-merge` command automatically inherits `uploader` and `branch_format` settings from the `[upload]` section of your `.revupconfig`. This ensures that branch names match those created by `revup upload`.

Example `.revupconfig`:

```ini
[upload]
uploader = myusername
branch_format = user
```

## Examples

### Basic usage

```bash
# Squash merge a topic called "feature-a"
revup squash-merge feature-a
```

### With confirmation skip

```bash
# Merge without confirmation prompt
revup squash-merge feature-a --skip-confirm
```

### Dry run

```bash
# See what would happen without making changes
revup squash-merge feature-a --dry-run
```

### Check topic status

```bash
# See all topics and their expected branch names
revup squash-merge --status
```

Output:

```
Topics and their expected branches:
  feature-a → myuser/revup/main/feature-a
    Base: main
  feature-b → myuser/revup/main/feature-b (relative to feature-a)
    Base: myuser/revup/main/feature-a
```

### Delete branch after merge

```bash
# Squash merge and delete the merged branch
revup squash-merge feature-a --delete-branch

# Or with short flag
revup squash-merge feature-a -D
```

## Workflow Example

Consider you have a stack of three PRs:

```
main
  └── feature-a (PR #1)
        └── feature-b (PR #2)
              └── feature-c (PR #3)
```

When you run `revup squash-merge feature-a`:

1. PR #1 (`feature-a`) is squash merged into `main`
2. `feature-b` is rebased onto the new `main` head
3. PR #2's base is updated from `feature-a` branch to `main`
4. `feature-c` is rebased onto the new `feature-b` head
5. PR #3's base remains pointing to `feature-b` branch (now rebased)

The result is:

```
main (includes squashed feature-a)
  └── feature-b (PR #2, rebased)
        └── feature-c (PR #3, rebased)
```

### Merging the entire stack

You can continue merging the stack one by one:

```bash
revup squash-merge feature-a -D  # Merge first, delete branch
revup squash-merge feature-b -D  # Merge second, delete branch
revup squash-merge feature-c -D  # Merge third, delete branch
```

Each merge automatically updates the remaining PRs in the stack.

## Troubleshooting

### "No PR found for topic"

This error occurs when the branch name revup is looking for doesn't match the actual PR branch on GitHub. Use `--status` to see what branch names revup expects:

```bash
revup squash-merge --status
```

Common causes:

- PR was created with different `--uploader` or `--branch-format` settings
- PR was created manually with a custom branch name

Solutions:

- Specify the correct settings: `revup squash-merge topic --uploader myname --branch-format user`
- Add settings to your `.revupconfig` under `[upload]` section

### Merge conflicts

If a dependent topic has conflicts when rebasing, you'll see an error like:

```
CONFLICT (content): Merge conflict in file.txt
Failed to cherry-pick commit...
```

To resolve:

1. Manually resolve the conflicts in your local repo
2. Use `revup upload` to push the fixed branches
3. Continue merging remaining topics

## Requirements

- The topic must have an open PR on GitHub
- You must have write access to the repository (ability to merge PRs)
- The PR must be mergeable (no conflicts with base branch)

## See Also

- [upload](upload.md) - Upload topics as PRs
- [restack](restack.md) - Reorder and consolidate commits by topic
