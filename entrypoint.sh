#!/bin/bash
# shellcheck disable=SC1091

set -e

export TERM=xterm-color

debug_print() {
    if [ "$INPUT_VERBOSE" = "true" ]; then
        echo -e "\u001b[32m $1 \u001b[0m"
    fi
}

# Put the files to check into the array files_to_check. Their names are chosen by whoever wrote the
# code, and with [pull_request_target] that can be anyone. So only ever pass them on as arguments
# ("${files_to_check[@]}"), and never let the shell evaluate them.
list_files() {
    local args=(-dir="$GITHUB_WORKSPACE" -preselected="$preselected_files" -lang="$1")
    if [ -n "$INPUT_EXCLUDE_DIR" ]; then
        args+=(-exclude="$GITHUB_WORKSPACE/$INPUT_EXCLUDE_DIR")
    fi

    debug_print "Running: python3 /src/get_files_to_check.py ${args[*]}"
    local list
    list=$(mktemp)
    python3 /src/get_files_to_check.py "${args[@]}" >"$list"
    mapfile -d '' -t files_to_check <"$list"
    rm "$list"
    debug_print "Files to check = ${files_to_check[*]}"
}

if [ "$RUNNER_DEBUG" = "1" ]; then
    export INPUT_VERBOSE="true"
    debug_print "Runner is running in debug mode - enabling verbose output"
fi

print_to_console=${INPUT_FORCE_CONSOLE_PRINT}
check_cpp=$( [ "${INPUT_LANGUAGE,,}" = "c++" ] && echo "true" || echo "false" )
check_python=$( [ "${INPUT_LANGUAGE,,}" = "python" ] && echo "true" || echo "false" )

# Some debug info
debug_print "Print to console = $print_to_console"
debug_print "Using ESP-IDF Version = $INPUT_ESP_IDF_VERSION"

if [ "$print_to_console" = true ]; then
    echo "The 'force_console_print' option is enabled. Printing output to console."
elif [ -z "$INPUT_PR_NUM" ]; then
    echo "Pull request number input (pr_num) is not present. Printing output to console."
    print_to_console=true
else
    debug_print "Pull request number: ${INPUT_PR_NUM}"
fi

if [ -n "$INPUT_APT_PCKGS" ]; then
    apt-get update && eval apt-get install -y "$INPUT_APT_PCKGS"
fi

debug_print "Repo = ${INPUT_PR_REPO}  PR_HEAD = ${INPUT_PR_HEAD} event name = ${GITHUB_EVENT_NAME}"

use_extra_directory=false
from_fork=false
original_root_dir="$GITHUB_WORKSPACE"

if [ "$GITHUB_EVENT_NAME" = "pull_request_target" ] && [ "$INPUT_PR_REPO" != "$INPUT_REPO" ]; then
    from_fork=true

    # [pull_request_target] has the token and the secrets of this repository. CMake runs what the
    # checked code says, and so does pylint with the configuration in it
    if [ "$check_cpp" = false ] || [ "$INPUT_USE_CMAKE" = true ]; then
        echo "::error::This would run code of a fork with the rights of this repository. Use the [pull_request] event, or for C++ the option 'use_cmake: false'."
        exit 1
    fi
fi

# This is useful when running this Action from fork (together with [pull_request_target])
if [ "$GITHUB_EVENT_NAME" = "pull_request_target" ] && [ -n "$INPUT_PR_REPO" ]; then
    debug_print "Running in [pull_request_target] event! Cloning the Head repo ..."
    [ ! -d 'pr_tree' ] && git clone "https://www.github.com/$INPUT_PR_REPO" pr_tree
    cd pr_tree || exit
    git checkout "$INPUT_PR_HEAD"
    use_extra_directory=true

    # Override commit SHA, in order to get the correct code snippet
    NEW_GITHUB_SHA=$(git rev-parse HEAD)

    export GITHUB_SHA=$NEW_GITHUB_SHA
    pwd=$(pwd)
    export GITHUB_WORKSPACE=$pwd

    # What is in there would be in the way of the results, or a link to somewhere else
    rm -rf build
fi

preselected_files=""
common_ancestor=""
if [ "$INPUT_REPORT_PR_CHANGES_ONLY" = true ]; then
    echo "The 'report_pr_changes_only' option is enabled. Running SA only on modified files."
    git config --global --add safe.directory /github/workspace
    git fetch origin
    common_ancestor=$(git merge-base origin/"$GITHUB_BASE_REF" "origin/$GITHUB_HEAD_REF")
    debug_print "Common ancestor: $common_ancestor"
    if [ "$check_cpp" = "true" ]; then
        preselected_files="$(git diff --name-only "$common_ancestor" "origin/$GITHUB_HEAD_REF" | grep -E '\.(c|cpp|h|hpp)$')" || true
        output_string="No (C/C++) files changed in the PR! Only files ending with .c, .cpp, .h, or .hpp are considered."
    fi

    if [ "$check_python" = "true" ]; then
        preselected_files="$(git diff --name-only "$common_ancestor" "origin/$GITHUB_HEAD_REF" | grep -E '\.(py)$')" || true
        output_string="No Python files changed in the PR! Only files ending with .py are considered."
    fi

    if [ -z "$preselected_files" ]; then
        debug_print "$output_string"
    else
        debug_print "Preselected files: \n$preselected_files"
    fi
fi

debug_print "GITHUB_WORKSPACE = ${GITHUB_WORKSPACE} INPUT_EXCLUDE_DIR = ${INPUT_EXCLUDE_DIR} use_extra_directory = ${use_extra_directory} from_fork = ${from_fork}"

mkdir -p build

if [ -n "$INPUT_INIT_SCRIPT" ]; then
    # Use $original_root_dir here, just in case we're running in pull_request_target
    chmod +x "$original_root_dir/$INPUT_INIT_SCRIPT"
    # shellcheck source=/dev/null
    source "$original_root_dir/$INPUT_INIT_SCRIPT" "$GITHUB_WORKSPACE" "$GITHUB_WORKSPACE/build"
fi

if [ "${INPUT_LANGUAGE,,}" = "c++" ]; then
    debug_print "Running checks on c++ code"
    source "/src/entrypoint_cpp.sh"
else # assume python
    debug_print "Running checks on Python code"
    source "/src/entrypoint_python.sh"
fi
