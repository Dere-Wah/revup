"""
Squash merge a topic and cascade rebase all dependent topics.

This command:
1. Squash merges the specified topic's PR into its base branch
2. For all topics that depend on the merged topic (stacked on top):
   - Fetches the new base (where the topic was merged)
   - Cherry-picks each commit from the dependent topic
   - Force pushes the rebased branch
   - Updates the PR's base branch to point to the correct target
3. Recursively handles the entire dependency tree
"""
import argparse
import configparser
import logging
import subprocess
from typing import Dict, List, Optional, Set, Tuple

from rich import get_console

from revup import git, github, github_utils, topic_stack
from revup.topic_stack import PrStatus, Review, Topic
from revup.types import GitCommitHash, GitConflictException, RevupConflictException


def apply_upload_config_defaults(args: argparse.Namespace, conf: configparser.ConfigParser) -> None:
    """
    Apply config defaults from the [upload] section if not already set.
    This ensures squash-merge uses the same branch naming as upload.
    """
    upload_section = "upload"
    if not conf.has_section(upload_section):
        return

    # Settings that should be shared with upload
    shared_settings = ["uploader", "branch_format"]

    for setting in shared_settings:
        if conf.has_option(upload_section, setting):
            current_value = getattr(args, setting, None)
            # Only apply if not explicitly set (still has default value)
            if current_value is None or (setting == "branch_format" and current_value == "user+branch"):
                config_value = conf.get(upload_section, setting)
                setattr(args, setting, config_value)


async def get_children_topics(
    topics: topic_stack.TopicStack,
    target_topic_name: str,
) -> List[Tuple[str, Topic, str, Review]]:
    """
    Find all reviews that are direct children of the given topic
    (i.e., topics that have this topic as their relative).
    """
    children = []
    for name, topic, base_branch, review in topics.all_reviews_iter():
        if topic.relative_topic and topic.relative_topic.name == target_topic_name:
            children.append((name, topic, base_branch, review))
    return children


async def get_all_dependent_topics(
    topics: topic_stack.TopicStack,
    target_topic_name: str,
) -> List[Tuple[str, Topic, str, Review]]:
    """
    Get all topics that depend on the target topic, in topological order
    (parents before children).
    """
    result = []
    visited: Set[str] = set()

    def collect_dependents(topic_name: str) -> None:
        for name, topic, base_branch, review in topics.all_reviews_iter():
            if name in visited:
                continue
            if topic.relative_topic and topic.relative_topic.name == topic_name:
                visited.add(name)
                result.append((name, topic, base_branch, review))
                # Recursively collect children of this topic
                collect_dependents(name)

    collect_dependents(target_topic_name)
    return result


async def rebase_topic_onto_new_base(
    git_ctx: git.Git,
    topic: Topic,
    new_base_commit: GitCommitHash,
    new_base_description: str,
) -> List[GitCommitHash]:
    """
    Cherry-pick all commits from the topic onto a new base commit.
    Returns the list of new commit hashes.
    """
    new_commits: List[GitCommitHash] = []
    next_parent = new_base_commit

    for commit in topic.original_commits:
        try:
            next_parent = await git_ctx.synthetic_cherry_pick_from_commit(commit, next_parent)
            new_commits.append(next_parent)
        except GitConflictException as exc:
            await git_ctx.dump_conflict(exc)
            raise RevupConflictException(
                commit,
                next_parent,
                f"Conflict while rebasing topic '{topic.name}' after squash merge.",
                f' in topic "{topic.name}"',
                f" onto {new_base_description} ({new_base_commit[:8]})",
            ) from exc

    return new_commits


async def main(
    args: argparse.Namespace,
    git_ctx: git.Git,
    github_ep: Optional[github.GitHubEndpoint] = None,
    repo_info: Optional[github_utils.GitHubRepoInfo] = None,
    fork_info: Optional[github_utils.GitHubRepoInfo] = None,
    conf: Optional[configparser.ConfigParser] = None,
) -> int:
    """
    Handles the "squash-merge" command.

    This command squash-merges a topic's PR and then rebases all dependent topics
    onto the new base.
    """
    # Apply config defaults from [upload] section for shared settings
    if conf:
        apply_upload_config_defaults(args, conf)

    target_topic_name = args.topic

    # Build topic stack to understand the relationships
    topics = topic_stack.TopicStack(
        git_ctx,
        args.base_branch,
        args.relative_branch,
        github_ep,
        repo_info,
        fork_info,
    )

    with get_console().status("Finding topics…"):
        await topics.populate_topics(raise_on_invalid=True)
        await topics.populate_reviews()
        await topics.populate_relative_reviews(
            args.uploader if args.uploader else git_ctx.author,
            branch_format=args.branch_format,
        )

    # Status mode: show all topics and their expected branch names
    if args.status:
        get_console().print("\n[bold]Topics and their expected branches:[/]")
        for name, topic in topics.topics.items():
            for base_branch, review in topic.reviews.items():
                relative_info = ""
                if topic.relative_topic:
                    relative_info = f" [dim](relative to {topic.relative_topic.name})[/]"
                get_console().print(
                    f"  [cyan]{name}[/] → [green]{review.remote_head}[/]{relative_info}"
                )
                get_console().print(f"    [dim]Base: {review.remote_base}[/]")
        return 0

    # Verify the target topic exists
    if not target_topic_name:
        get_console().print(f"[red]Error:[/] No topic specified")
        get_console().print("[yellow]Available topics:[/]")
        for name in topics.topics:
            get_console().print(f"  - {name}")
        get_console().print("\n[dim]Use --status to see expected branch names[/]")
        return 1

    if target_topic_name not in topics.topics:
        get_console().print(f"[red]Error:[/] Topic '{target_topic_name}' not found")
        get_console().print("[yellow]Available topics:[/]")
        for name in topics.topics:
            get_console().print(f"  - {name}")
        return 1

    target_topic = topics.topics[target_topic_name]

    # Query GitHub to get PR info
    with get_console().status("Querying GitHub…"):
        await topics.query_github()

    # Find the review for this topic (using the first base branch if multiple)
    target_review: Optional[Review] = None
    target_base_branch: Optional[str] = None
    for base_branch, review in target_topic.reviews.items():
        target_review = review
        target_base_branch = base_branch
        break

    if not target_review:
        get_console().print(f"[red]Error:[/] No review found for topic '{target_topic_name}'")
        return 1

    if not target_review.pr_info:
        get_console().print(f"[red]Error:[/] No PR found for topic '{target_topic_name}'")
        get_console().print(f"[yellow]Searched for branch:[/] {target_review.remote_head}")
        get_console().print(f"[yellow]Base branch:[/] {target_review.remote_base}")
        get_console().print(
            "\n[dim]Make sure the PR exists and was created with the same branch-format "
            "and uploader settings.[/]"
        )
        get_console().print(
            "[dim]You can try specifying --uploader or --branch-format to match your PR.[/]"
        )
        return 1

    if target_review.pr_info.state == "MERGED":
        get_console().print(
            f"[yellow]Warning:[/] PR for topic '{target_topic_name}' is already merged"
        )
        return 0

    if target_review.pr_info.state != "OPEN":
        get_console().print(
            f"[red]Error:[/] PR for topic '{target_topic_name}' is not open "
            f"(state: {target_review.pr_info.state})"
        )
        return 1

    # Get all dependent topics before merging
    dependent_topics = await get_all_dependent_topics(topics, target_topic_name)

    # Use the actual PR base from GitHub, not the computed one from tags
    # This handles cases where the PR base was updated by a previous squash-merge
    actual_pr_base = target_review.pr_info.baseRef

    get_console().print(f"\n[bold green]Squash merging:[/] {target_topic_name}")
    get_console().print(f"  PR: {target_review.pr_info.url}")
    get_console().print(f"  Base: {actual_pr_base}")

    if dependent_topics:
        get_console().print(f"\n[bold yellow]Dependent topics to rebase:[/]")
        for name, _, _, _ in dependent_topics:
            get_console().print(f"  - {name}")

    # Confirm with user unless --skip-confirm is set
    if not args.skip_confirm:
        if git_ctx.sh.wait_for_confirmation():
            return 1

    # Perform the squash merge
    if not args.dry_run:
        # Extract PR number from URL (e.g., https://github.com/owner/repo/pull/123)
        pr_number = target_review.pr_info.url.rstrip("/").split("/")[-1]
        commit_title = f"{target_review.pr_info.title} (#{pr_number})"

        with get_console().status("Squash merging PR…"):
            merge_commit_oid = await github_utils.squash_merge_pull_request(
                github_ep,
                target_review.pr_info.id,
                commit_headline=commit_title,
            )

            if not merge_commit_oid:
                get_console().print("[red]Error:[/] Failed to squash merge the PR")
                return 1

            get_console().print(f"[green]✓[/] Merged! Commit: {merge_commit_oid[:8]}")

        # Fetch the new state of the base branch (use actual PR base from GitHub)
        with get_console().status("Fetching updated base branch…"):
            await git_ctx.git(
                "fetch",
                git_ctx.remote_name,
                actual_pr_base,
            )
            # Clear caches since remote refs have changed
            git_ctx.clear_cache()

        # Get the new head of the base branch
        new_base_head = await git_ctx.to_commit_hash(
            f"{git_ctx.remote_name}/{actual_pr_base}"
        )
        get_console().print(f"[green]✓[/] New base head: {new_base_head[:8]}")

        # Process dependent topics in order
        if dependent_topics:
            # Track the new head commits for each topic so children can use them
            topic_new_heads: Dict[str, GitCommitHash] = {}
            topic_new_heads[target_topic_name] = new_base_head

            for dep_name, dep_topic, dep_base_branch, dep_review in dependent_topics:
                get_console().print(f"\n[bold cyan]Rebasing:[/] {dep_name}")

                # Determine the new base for this topic
                if dep_topic.relative_topic:
                    parent_name = dep_topic.relative_topic.name
                    if parent_name in topic_new_heads:
                        dep_new_base = topic_new_heads[parent_name]
                    else:
                        # Parent wasn't in our processing list, use the remote base
                        dep_new_base = new_base_head
                else:
                    dep_new_base = new_base_head

                # Describe what we're rebasing onto for error messages
                if dep_topic.relative_topic and dep_topic.relative_topic.name in topic_new_heads:
                    base_description = f"rebased {dep_topic.relative_topic.name}"
                else:
                    base_description = f"merged {target_topic_name}"

                get_console().print(f"  New base: {dep_new_base[:8]}")

                # Cherry-pick commits onto new base
                with get_console().status(f"Rebasing {dep_name}…"):
                    new_commits = await rebase_topic_onto_new_base(
                        git_ctx, dep_topic, dep_new_base, base_description
                    )

                if not new_commits:
                    get_console().print(f"  [yellow]Warning:[/] No commits to rebase")
                    topic_new_heads[dep_name] = dep_new_base
                    continue

                # Store new head for children
                topic_new_heads[dep_name] = new_commits[-1]
                get_console().print(f"  New head: {new_commits[-1][:8]}")

                # Force push the rebased branch
                with get_console().status(f"Force pushing {dep_name}…"):
                    push_args = [
                        "push",
                        "--force",
                        "--no-verify",
                        git_ctx.remote_name,
                        f"{new_commits[-1]}:refs/heads/{dep_review.remote_head}",
                    ]
                    await git_ctx.git(
                        *push_args,
                        stdout=subprocess.STDOUT,
                        stderr=subprocess.STDOUT,
                    )
                get_console().print(f"  [green]✓[/] Pushed {dep_review.remote_head}")

                # Update PR base branch if needed
                if dep_review.pr_info:
                    # Determine new PR base
                    if dep_topic.relative_topic:
                        parent_name = dep_topic.relative_topic.name
                        # If parent was the merged topic, retarget to the actual base branch
                        if parent_name == target_topic_name:
                            new_pr_base = actual_pr_base
                        else:
                            # Keep pointing to parent topic's branch
                            parent_review = dep_topic.relative_topic.reviews.get(dep_base_branch)
                            new_pr_base = parent_review.remote_head if parent_review else actual_pr_base
                    else:
                        new_pr_base = actual_pr_base

                    # Update if different
                    current_base = dep_review.pr_info.baseRef
                    if current_base != new_pr_base:
                        with get_console().status(f"Updating PR base for {dep_name}…"):
                            success = await github_utils.update_pull_request_base(
                                github_ep,
                                dep_review.pr_info.id,
                                new_pr_base,
                            )
                            if success:
                                get_console().print(
                                    f"  [green]✓[/] Updated PR base: {current_base} → {new_pr_base}"
                                )
                            else:
                                get_console().print(
                                    f"  [yellow]Warning:[/] Failed to update PR base"
                                )

        # Delete the merged branch if requested
        if args.delete_branch:
            with get_console().status(f"Deleting branch {target_review.remote_head}…"):
                delete_result = await git_ctx.git(
                    "push",
                    git_ctx.remote_name,
                    "--delete",
                    target_review.remote_head,
                    raiseonerror=False,
                )
                if delete_result[0] == 0:
                    get_console().print(
                        f"[green]✓[/] Deleted branch: {target_review.remote_head}"
                    )
                else:
                    get_console().print(
                        f"[yellow]Warning:[/] Failed to delete branch {target_review.remote_head}"
                    )

        get_console().print(f"\n[bold green]✓ Squash merge complete![/]")
    else:
        get_console().print("\n[yellow]Dry run - no changes made[/]")

    return 0

