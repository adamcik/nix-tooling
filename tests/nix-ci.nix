{ pkgs }:
# Check composition offline; never install Nix or perform runner cleanup here.
pkgs.runCommand "nix-ci-check"
  {
    nativeBuildInputs = [
      pkgs.action-validator
      pkgs.actionlint
      pkgs.yq-go
      pkgs.jq
      pkgs.shellcheck
    ];
  }
  ''
    # actionlint discovers repository configuration from a .git directory.
    mkdir -p .git .github/workflows
    cp ${../.github/actionlint.yaml} .github/actionlint.yaml
    cp ${../.github/workflows/ci.yml} .github/workflows/ci.yml
    chmod u+w .github/workflows/ci.yml
    actionlint .github/workflows/ci.yml

    # Keep missing remote refs and unlisted self references visible.
    for action in actions/checkout '$/actions/unlisted'; do
      sed "s|\$/actions/nix-check|$action|" ${../.github/workflows/ci.yml} > .github/workflows/ci.yml
      if actionlint .github/workflows/ci.yml > rejected.log 2>&1; then
        echo "Suppressed invalid action reference: $action" >&2
        exit 1
      fi
      grep -F 'ref is missing' rejected.log
    done

    cp ${../actions/nix-check/action.yml} action.yml
    action-validator action.yml
    yq -o=json action.yml > check.json
    yq -o=json ${../.github/workflows/ci.yml} > workflow.json

    jq -e '
      (.jobs.nix.steps | length) == 6 and
      .jobs.nix.steps[1].uses == "$/actions/verify-actions-lock" and
      .jobs.nix.steps[2].uses == "$/actions/nix-setup" and
      .jobs.nix.steps[3].uses == "$/actions/secret-scan" and
      .jobs.nix.steps[4].uses == "$/actions/nix-check" and
      .jobs.nix.steps[0].with["fetch-depth"] == 0 and
      .jobs.nix.steps[3].with.mode == "\u0024{{ github.event_name == \u0027pull_request\u0027 && \u0027changes\u0027 || \u0027full\u0027 }}" and
      .jobs.nix.steps[3].with.base == "\u0024{{ github.event.pull_request.base.sha || \u0027\u0027 }}" and
      .jobs.nix.steps[3].with.head == "\u0024{{ github.event.pull_request.head.sha || \u0027\u0027 }}" and
      (.jobs.nix.steps[0:5] | all(.if == null)) and
      (.jobs.nix.steps | all(.["continue-on-error"] == null)) and
      .jobs.nix.steps[5].name == "Publish scanner runtime closure" and
      .jobs.nix.steps[5].if == "github.event_name == \u0027push\u0027 && github.ref == \u0027refs/heads/main\u0027 && github.repository == \u0027adamcik/nix-tooling\u0027" and
      (.jobs.nix.steps | map(select(.env.CACHIX_AUTH_TOKEN != null)) | length) == 1 and
      .jobs.nix.steps[5].env.CACHIX_AUTH_TOKEN == "\u0024{{ secrets.CACHIX_AUTH_TOKEN }}" and
      .jobs.nix.steps[2].with["make-space"] == "\u0024{{ inputs.make-space || \u0027false\u0027 }}"
    ' workflow.json > /dev/null

    jq -e '
      .runs.using == "composite" and
      (.runs.steps | length) == 2 and
      (.runs.steps | all(.shell == "bash" and .if == null and .["continue-on-error"] == null)) and
      .runs.steps[0].run == "nix fmt -- --ci" and
      .runs.steps[1].run == "nix flake check --print-build-logs"
    ' check.json > /dev/null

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
