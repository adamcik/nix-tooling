{ pkgs }:
# Check composition offline; never install Nix or perform runner cleanup here.
pkgs.runCommand "nix-ci-check"
  {
    nativeBuildInputs = [
      pkgs.action-validator
      pkgs.yq-go
      pkgs.jq
      pkgs.shellcheck
    ];
  }
  ''
    cp ${../actions/nix-check/action.yml} action.yml
    action-validator action.yml
    yq -o=json action.yml > check.json
    chmod u+w action.yml
    cp ${../actions/run-ci/action.yml} action.yml
    action-validator action.yml
    yq -o=json action.yml > ci.json
    yq -o=json ${../actions/nix-setup/action.yml} > setup.json
    yq -o=json ${../.github/workflows/ci.yml} > workflow.json

    jq -e '
      (.jobs.nix.steps | length) == 3 and
      .jobs.nix.steps[1].uses == "$/actions/verify-actions-lock" and
      .jobs.nix.steps[2].uses == "$/actions/run-ci" and
      (.jobs.nix.steps | all(.if == null and .["continue-on-error"] == null)) and
      .jobs.nix.steps[2].with["make-space"] == "\u0024{{ inputs.make-space || \u0027false\u0027 }}"
    ' workflow.json > /dev/null

    jq -e '
      .runs.using == "composite" and
      (.runs.steps | length) == 2 and
      (.runs.steps | all(.shell == "bash" and .if == null and .["continue-on-error"] == null)) and
      .runs.steps[0].run == "nix fmt -- --ci" and
      .runs.steps[1].run == "nix flake check --print-build-logs"
    ' check.json > /dev/null
    jq -e --slurpfile setup setup.json '
      .inputs == $setup[0].inputs and
      .runs.using == "composite" and
      (.runs.steps | length) == 2 and
      (.runs.steps | all(.if == null and .["continue-on-error"] == null)) and
      .runs.steps[0].uses == "$/actions/nix-setup" and
      .runs.steps[0].with == {
        "github-token": "\u0024{{ inputs.github-token }}",
        "make-space": "\u0024{{ inputs.make-space }}",
        "trust-runner-user": "\u0024{{ inputs.trust-runner-user }}",
        "extra-conf": "\u0024{{ inputs.extra-conf }}"
      } and
      .runs.steps[1].uses == "$/actions/nix-check"
    ' ci.json > /dev/null

    # Model the runner's default success gating and bash -e -o pipefail.
    jq -r '.runs.steps[].run' check.json > check.sh
    shellcheck --shell=bash check.sh
    mkdir bin
    cat > bin/nix <<'SH'
    #!${pkgs.runtimeShell}
    set -euo pipefail
    printf '%s\n' "$*" >> "$NIX_TEST_LOG"
    case "$*" in
      'fmt -- --ci') exit "$NIX_TEST_FMT_EXIT" ;;
      'flake check --print-build-logs') exit "$NIX_TEST_CHECK_EXIT" ;;
      *) exit 99 ;;
    esac
    SH
    chmod +x bin/nix
    export PATH="$PWD/bin:$PATH" NIX_TEST_LOG="$PWD/commands.log"
    export NIX_TEST_FMT_EXIT=0 NIX_TEST_CHECK_EXIT=0
    printf 'fmt -- --ci\nflake check --print-build-logs\n' > expected.log
    bash -euo pipefail check.sh
    diff -u expected.log commands.log

    : > commands.log
    export NIX_TEST_FMT_EXIT=17
    status=0
    bash -euo pipefail check.sh || status=$?
    test "$status" -eq 17
    printf 'fmt -- --ci\n' > format-only.log
    diff -u format-only.log commands.log

    : > commands.log
    export NIX_TEST_FMT_EXIT=0 NIX_TEST_CHECK_EXIT=23
    status=0
    bash -euo pipefail check.sh || status=$?
    test "$status" -eq 23
    diff -u expected.log commands.log
    touch "$out"
  ''
