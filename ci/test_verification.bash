#!/usr/bin/env bash
# Exercise the real shell coverage gates with controlled subprocess results.
set -euo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
WORK=$(mktemp -d)
trap 'rm -rf -- "$WORK"' EXIT
mkdir -p "$WORK"/{ci,tests,webserver/tests,bin}
cp "$ROOT/ci/coverage_tooling.bash" "$ROOT/ci/verify_javascript.bash" "$ROOT/ci/verify_python.bash" "$WORK/ci/"
cp "$ROOT/tests/coverage_deployment.bash" "$WORK/tests/"
cp "$ROOT/webserver/coverage.bash" "$WORK/webserver/"
touch "$WORK/webserver/tests/example.test.js"
cat > "$WORK/bin/python" <<'PY'
#!/usr/bin/env bash
set -eu
case "$3" in
    erase) :;;
    run)
        if [[ $5 == ci.application_tests ]]; then
            [[ $SCENARIO != application-failure ]] || exit 3
            echo 'PASS: application fixture'
            exit 0
        fi
        case "$SCENARIO" in
            skip) printf 'Ran 2 tests in 0.1s\nOK (skipped=1)\n';;
            empty) printf 'Ran 0 tests in 0.1s\nOK\n';;
            failure) printf 'FAILED\n'; exit 1;;
            *) printf 'Ran 2 tests in 0.1s\nOK\n';;
        esac;;
    report) [[ $SCENARIO != coverage ]] || exit 2;;
    html|xml) :;;
    *) exit 99;;
esac
PY
cat > "$WORK/bin/node" <<'NODE'
#!/usr/bin/env bash
set -eu
if [[ $1 == -e || $1 == -p ]]; then
    [[ $SCENARIO != missing ]]
    exit
fi
[[ $SCENARIO != failure && $SCENARIO != coverage ]] || exit 1
printf '# tests %s\n' "$([[ $SCENARIO == empty ]] && echo 0 || echo 2)"
for label in fail cancelled skipped todo; do
    [[ $SCENARIO != "missing-$label" ]] || continue
    if [[ $SCENARIO == "$label" ]]; then
        printf '# %s 1\n' "$label"
    else
        printf '# %s 0\n' "$label"
    fi
done
NODE
cat > "$WORK/bin/npm" <<'NPM'
#!/usr/bin/env bash
set -eu
case "$1" in
    ci) [[ $SCENARIO != install-failure ]];;
    run) bash coverage.bash;;
    audit) echo '{"metadata":{}}'; [[ $SCENARIO != audit-failure ]];;
    *) exit 99;;
esac
NPM
chmod +x "$WORK/bin/"*
export PATH="$WORK/bin:$PATH" PYTHON="$WORK/bin/python"
check() {
    local expected=$1 scenario=$2 script=$3 status=0
    SCENARIO=$scenario bash "$WORK/$script" > "$WORK/result.log" 2>&1 || status=$?
    if [[ $expected == pass && $status != 0 || $expected == fail && $status == 0 ]]; then
        cat "$WORK/result.log" >&2
        echo "FAIL: $script $scenario (status $status)" >&2
        exit 1
    fi
    printf 'PASS: %s %s (%s)\n' "$script" "$scenario" "$expected"
}
for gate in ci/coverage_tooling.bash tests/coverage_deployment.bash; do
    check pass success "$gate"
    for scenario in skip empty failure coverage; do
        check fail "$scenario" "$gate"
    done
done
check pass success webserver/coverage.bash
for scenario in missing empty failure coverage fail cancelled skipped todo missing-skipped; do
    check fail "$scenario" webserver/coverage.bash
done
check pass success ci/verify_javascript.bash
for scenario in install-failure missing skipped audit-failure; do
    check fail "$scenario" ci/verify_javascript.bash
done
test -s "$WORK/ci-reports/javascript/npm-audit.json"
cat > "$WORK/ci/test_verification.bash" <<'STUB'
#!/usr/bin/env bash
[[ $SCENARIO != shell-failure ]]
STUB
cat > "$WORK/tests/test_deploy_webserver.bash" <<'STUB'
#!/usr/bin/env bash
[[ $SCENARIO != deployment-failure ]]
STUB
check pass success ci/verify_python.bash
for scenario in shell-failure skip coverage deployment-failure application-failure; do
    check fail "$scenario" ci/verify_python.bash
done
test -f "$WORK/ci-reports/verification/application-tests.log"
echo 'PASS: Shell verification gate regression tests'
