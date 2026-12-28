{ pkgs }:
pkgs.runCommand "verify-uv-lock-check"
  {
    nativeBuildInputs = [
      pkgs.action-validator
      pkgs.python3
      pkgs.ruff
    ];
  }
  ''
    mkdir -p actions tests
    cp -r ${../actions/verify-uv-lock} actions/verify-uv-lock
    cp ${./test_verify_uv_lock.py} tests/test_verify_uv_lock.py
    action-validator actions/verify-uv-lock/action.yml
    ruff check --no-cache --target-version py311 --select E,F,I,S --ignore E501,S101 actions tests
    python3 -IS tests/test_verify_uv_lock.py
    touch "$out"
  ''
