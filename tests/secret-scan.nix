{ pkgs, scanner }:
pkgs.runCommand "secret-scan-check"
  {
    nativeBuildInputs = [
      pkgs.python3
      pkgs.git
      pkgs.action-validator
      pkgs.actionlint
      pkgs.yq-go
      pkgs.shellcheck
    ];
  }
  ''
    export HOME="$TMPDIR/home"
    mkdir -p "$HOME"
    cp ${../actions/secret-scan/action.yml} action.yml
    action-validator action.yml
    yq -o=json action.yml > action.json
    yq -o=json ${../.github/workflows/ci.yml} > workflow.json
    python3 ${./secret_scan.py} ${scanner}/bin/secret-scan action.json workflow.json
    touch "$out"
  ''
