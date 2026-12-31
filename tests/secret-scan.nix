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
    yq -r '.runs.steps[].run' ${../actions/secret-scan/action.yml} > action.sh
    shellcheck --shell=bash action.sh
    python3 ${./secret_scan.py} ${scanner}/bin/secret-scan
    touch "$out"
  ''
