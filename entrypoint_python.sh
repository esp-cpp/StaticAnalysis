#!/bin/bash
# shellcheck disable=SC2155

set -e

# Following variables are declared/defined in parent script
preselected_files=${preselected_files:-""}
print_to_console=${print_to_console:-false}
use_extra_directory=${use_extra_directory:-false}
common_ancestor=${common_ancestor:-""}
files_to_check=()
pylint_args=()

if [ -z "$INPUT_PYTHON_DIRS" ]; then
    debug_print "Error: python_dirs action input is empty! You have to provide directories that contain python files to be checked."
    exit 1
fi

list_files "python"

if [ ${#files_to_check[@]} -eq 0 ]; then
    echo "No files to check"
else
    # Trim newlines
    INPUT_PYLINT_ARGS="${INPUT_PYLINT_ARGS%"${INPUT_PYLINT_ARGS##*[![:space:]]}"}"
    # The arguments are written in the workflow, so the shell may evaluate them, but not the names
    eval "pylint_args=($INPUT_PYLINT_ARGS)"
    pylint "${files_to_check[@]}" --output-format=json:pylint_out.json "${pylint_args[@]}" || true

    cd /
    python3 -m src.static_analysis_python -pl "$GITHUB_WORKSPACE/pylint_out.json" -o "$print_to_console" -fk "$use_extra_directory" --common "$common_ancestor" --head "origin/$GITHUB_HEAD_REF"
fi
