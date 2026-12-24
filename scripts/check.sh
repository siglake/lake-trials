#!/usr/bin/env bash
# bash scripts/check.sh: every check of this repository that needs only a clone, Python and node.
# It uses no network, builds nothing, installs nothing and leaves the clone as it was. It runs all
# its checks, then says which failed, and ends 0 only when none did.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 2
export PYTHONDONTWRITEBYTECODE=1

failed=()
missed=()
passed=0

check() {
    local name=$1
    shift
    printf '\n==> %s\n' "$name"
    if "$@"; then
        passed=$((passed + 1))
    else
        failed+=("$name")
    fi
}

shell_syntax() {
    local file rc=0 seen=0
    while IFS= read -r -d '' file; do
        bash -n "$file" || rc=1
        seen=$((seen + 1))
    done < <(find trials lake-trials web bench scripts -name '*.sh' -type f -print0)
    printf '%d shell scripts\n' "$seen"
    (( seen > 0 )) && return "$rc"
}

python_syntax() {
    python3 - <<'PY'
import pathlib
import sys
files = sorted(path for top in ("trials", "lake-trials", "web", "bench") for path in pathlib.Path(top).rglob("*.py"))
bad = 0
for path in files:
    try:
        compile(path.read_bytes(), str(path), "exec")
    except SyntaxError as error:
        bad += 1
        print("%s: %s" % (path, error))
print("%d Python files" % len(files))
sys.exit(bool(bad) or not files)
PY
}

check "shell scripts can be read" shell_syntax
check "Python files can be read" python_syntax
check "benchmarks site: the data files are what the records give" python3 web/scripts/build_data.py --check
check "benchmarks site: the questions' text is the tests' own" python3 web/scripts/collect_questions.py --check
check "benchmarks site: the engines' queries are the tests' own" python3 web/scripts/collect_engine_queries.py --trials trials --check
check "benchmarks site: importer's tests" python3 -m unittest discover -s web/tests
check "Lake Trials page: Siglake's figures from its request samples" python3 lake-trials/scripts/siglake-samples.py
check "Lake Trials page: importers' tests" python3 -m unittest discover -s lake-trials/tests
if command -v node > /dev/null; then
    check "benchmarks site: page's tests" node --test web/tests/page.test.mjs
    check "Lake Trials page: page's tests" node --test lake-trials/tests/page.test.mjs
else
    missed+=("both pages' tests (web/tests/page.test.mjs, lake-trials/tests/page.test.mjs): node is not on this machine")
fi
missed+=("lake-trials/scripts/import-trials.py --check: it reads Limnion's run records and a checkout of siglake, which are not in this repository")
missed+=("lake-trials/scripts/import-published-field.py --check: it fetches SearchBench's files; run it by hand where there is a network")
missed+=("the runs themselves: each needs an engine, a corpus and the machine its README names")

printf '\nNot checked here:\n'
printf -- '- %s\n' "${missed[@]}"
if (( ${#failed[@]} > 0 )); then
    printf '\nFAILED: %d of %d\n' "${#failed[@]}" "$((passed + ${#failed[@]}))"
    printf -- '- %s\n' "${failed[@]}"
    exit 1
fi
printf '\nPASSED: all %d checks\n' "$passed"
