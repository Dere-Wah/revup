#!/bin/bash

# Generate a test stack of commits for testing revup squash-merge
# Usage: ./generate_test_stack.sh [base_branch]
#
# This creates the following structure with random suffixes:
#
# test-XXXX (base branch)
# └── base-XXXX (2 commits)
#     └── mid-XXXX (2 commits)
#         ├── br-a-XXXX (2 commits)
#         │   └── br-a-ch-XXXX (1 commit)
#         └── br-b-XXXX (2 commits)
#             └── br-b-ch-XXXX (1 commit)
#
# Total: 6 topics, 10 commits

set -e

# Generate random 4-char suffix
RAND_SUFFIX=$(cat /dev/urandom | LC_ALL=C tr -dc 'a-z0-9' | fold -w 4 | head -n 1)

# Use provided base branch or generate random one
if [ -n "$1" ]; then
    BASE_BRANCH="$1"
else
    BASE_BRANCH="test-${RAND_SUFFIX}"
fi

# Generate unique topic names
TOPIC_BASE="base-${RAND_SUFFIX}"
TOPIC_MIDDLE="mid-${RAND_SUFFIX}"
TOPIC_BRANCH_A="br-a-${RAND_SUFFIX}"
TOPIC_BRANCH_A_CHILD="br-a-ch-${RAND_SUFFIX}"
TOPIC_BRANCH_B="br-b-${RAND_SUFFIX}"
TOPIC_BRANCH_B_CHILD="br-b-ch-${RAND_SUFFIX}"

TEST_DIR="test_files_${RAND_SUFFIX}"

echo "🚀 Generating test stack on branch: $BASE_BRANCH"

# Colors for output
GREEN='\033[0;32m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

log() {
    echo -e "${GREEN}[+]${NC} $1"
}

info() {
    echo -e "${BLUE}[i]${NC} $1"
}

# Check if we're in a git repo
if ! git rev-parse --is-inside-work-tree > /dev/null 2>&1; then
    echo "Error: Not inside a git repository"
    exit 1
fi

# Check if revup is available
if ! command -v revup &> /dev/null; then
    echo "Error: revup is not installed or not in PATH"
    exit 1
fi

# Create and checkout base branch if it doesn't exist
if git show-ref --verify --quiet "refs/heads/$BASE_BRANCH"; then
    log "Branch '$BASE_BRANCH' exists, checking out..."
    git checkout "$BASE_BRANCH"
else
    log "Creating branch '$BASE_BRANCH'..."
    git checkout -b "$BASE_BRANCH"
fi

# Push the base branch to remote so PRs can target it
log "Pushing '$BASE_BRANCH' to remote..."
git push -u origin "$BASE_BRANCH" 2>/dev/null || {
    # If push fails (e.g., branch already exists), just set upstream
    git branch --set-upstream-to="origin/$BASE_BRANCH" "$BASE_BRANCH" 2>/dev/null || true
}
log "Base branch '$BASE_BRANCH' is ready on remote"

# Create test directory
mkdir -p "$TEST_DIR"

# Helper function to create a commit with revup tags
create_commit() {
    local topic="$1"
    local relative="$2"
    local filename="$3"
    local content="$4"
    local message="$5"
    local branch="$6"

    # Create or append to file
    echo "$content" >> "$TEST_DIR/$filename"
    git add "$TEST_DIR/$filename"

    # Build commit message with tags
    local commit_msg="$message

Topic: $topic"
    
    if [ -n "$relative" ]; then
        commit_msg="$commit_msg
Relative: $relative"
    fi

    if [ -n "$branch" ]; then
        commit_msg="$commit_msg
Branch: $branch"
    fi

    git commit -m "$commit_msg"
}

# Clean up any existing test files (optional - comment out to keep history)
# rm -rf "$TEST_DIR"
# mkdir -p "$TEST_DIR"

log "Creating test commits..."

# ============================================
# Layer 1: base topic (2 commits)
# ============================================
info "Creating $TOPIC_BASE topic (2 commits, targets $BASE_BRANCH)..."

create_commit "$TOPIC_BASE" "" "base.txt" \
    "This is the base layer - commit 1" \
    "feat: initialize base layer" \
    "$BASE_BRANCH"

create_commit "$TOPIC_BASE" "" "base.txt" \
    "Base layer additional content - commit 2" \
    "feat: expand base layer functionality" \
    "$BASE_BRANCH"

# ============================================
# Layer 2: middle topic (2 commits, relative to base)
# ============================================
info "Creating $TOPIC_MIDDLE topic (2 commits, relative to $TOPIC_BASE)..."

create_commit "$TOPIC_MIDDLE" "$TOPIC_BASE" "middle.txt" \
    "Middle layer content - commit 1" \
    "feat: add middle layer"

create_commit "$TOPIC_MIDDLE" "$TOPIC_BASE" "middle.txt" \
    "Middle layer more content - commit 2" \
    "feat: enhance middle layer"

# ============================================
# Layer 3a: branch-a (2 commits, relative to middle)
# ============================================
info "Creating $TOPIC_BRANCH_A topic (2 commits, relative to $TOPIC_MIDDLE)..."

create_commit "$TOPIC_BRANCH_A" "$TOPIC_MIDDLE" "branch_a.txt" \
    "Branch A content - commit 1" \
    "feat: start branch A feature"

create_commit "$TOPIC_BRANCH_A" "$TOPIC_MIDDLE" "branch_a.txt" \
    "Branch A additional content - commit 2" \
    "feat: complete branch A feature"

# ============================================
# Layer 4a: branch-a-child (1 commit, relative to branch-a)
# ============================================
info "Creating $TOPIC_BRANCH_A_CHILD topic (1 commit, relative to $TOPIC_BRANCH_A)..."

create_commit "$TOPIC_BRANCH_A_CHILD" "$TOPIC_BRANCH_A" "branch_a_child.txt" \
    "Branch A child content" \
    "feat: add branch A child feature"

# ============================================
# Layer 3b: branch-b (2 commits, relative to middle)
# ============================================
info "Creating $TOPIC_BRANCH_B topic (2 commits, relative to $TOPIC_MIDDLE)..."

create_commit "$TOPIC_BRANCH_B" "$TOPIC_MIDDLE" "branch_b.txt" \
    "Branch B content - commit 1" \
    "feat: start branch B feature"

create_commit "$TOPIC_BRANCH_B" "$TOPIC_MIDDLE" "branch_b.txt" \
    "Branch B additional content - commit 2" \
    "feat: complete branch B feature"

# ============================================
# Layer 4b: branch-b-child (1 commit, relative to branch-b)
# ============================================
info "Creating $TOPIC_BRANCH_B_CHILD topic (1 commit, relative to $TOPIC_BRANCH_B)..."

create_commit "$TOPIC_BRANCH_B_CHILD" "$TOPIC_BRANCH_B" "branch_b_child.txt" \
    "Branch B child content" \
    "feat: add branch B child feature"

# ============================================
# Summary
# ============================================
echo ""
echo "============================================"
log "Test stack created successfully!"
echo "============================================"
echo ""
echo "Random suffix: $RAND_SUFFIX"
echo ""
echo "Structure created:"
echo ""
echo "  $BASE_BRANCH (base branch)"
echo "  └── $TOPIC_BASE (2 commits)"
echo "      └── $TOPIC_MIDDLE (2 commits)"
echo "          ├── $TOPIC_BRANCH_A (2 commits)"
echo "          │   └── $TOPIC_BRANCH_A_CHILD (1 commit)"
echo "          └── $TOPIC_BRANCH_B (2 commits)"
echo "              └── $TOPIC_BRANCH_B_CHILD (1 commit)"
echo ""
echo "Total: 6 topics, 10 commits"
echo ""
echo "Next steps:"
echo "  1. Upload PRs:          revup upload"
echo "  2. Test squash-merge:   revup squash-merge $TOPIC_BASE"
echo ""
echo "View topics with:         revup squash-merge --status"
echo ""

