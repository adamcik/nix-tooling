{ pkgs }:
pkgs.runCommand "attic-actions-check"
  {
    nativeBuildInputs = [
      pkgs.action-validator
      pkgs.yq-go
      pkgs.shellcheck
    ];
  }
  ''
    shellcheck -s bash ${../actions/attic.sh}
    for role in setup publish; do
      export GITHUB_ACTION_PATH=${../actions}/attic-$role
      cat "$GITHUB_ACTION_PATH/action.yml" > action.yml
      action-validator action.yml
      yq -r '.runs.steps[0].run' action.yml > validate-$role
      yq -r '.runs.steps[-1].run' action.yml > "$role"
      shellcheck -s bash validate-$role "$role"
    done

    export CLIENT_ID=client AUDIENCE=audience TAG=tag:ci CACHE=ci ENDPOINT=https://cache.example
    export PUBLIC_KEY="ci:$(head -c32 /dev/zero | base64)" URL="$ENDPOINT/$CACHE"
    export PATHS=$'${pkgs.bash}\n${pkgs.coreutils}'
    bash validate-setup
    for bad in TAG=tag:a,tag:b ENDPOINT=http://cache.example CACHE=../other PUBLIC_KEY="$PUBLIC_KEY"$'\nfallback = false'; do
      if env "$bad" bash validate-setup > rejected.log; then exit 1; fi
    done
    # Publishing reuses the connection without receiving identity inputs.
    unset CLIENT_ID AUDIENCE TAG
    bash validate-publish
    PATHS="$PATHS"$'\n' bash validate-publish
    for bad in "" $'\n' /nix/store "$PATHS"$'\n--stdin' "$PATHS"$'\n\n'"$PATHS"; do
      if PATHS="$bad" bash validate-publish > rejected.log; then exit 1; fi
    done

    export GITHUB_ENV=$PWD/job-env NIX_CONFIG='cores = 2'
    curl() { return "$status"; }
    export -f curl
    status=1 bash -e setup
    test ! -e job-env
    status=0 bash -e setup
    grep -Fx "$NIX_CONFIG" job-env
    grep -Fx "extra-substituters = $URL" job-env
    grep -Fx "extra-trusted-public-keys = $PUBLIC_KEY" job-env

    # Exercise failure and cleanup without contacting a publisher.
    nix() {
      while [[ $1 != -c ]]; do shift || return 1; done
      config=''${3#XDG_CONFIG_HOME=}
      echo "$config" > config-path
      cat "$config/attic/config.toml" > client
      printf '%s\n' "''${@:4}" > push
      return 42
    }
    export -f nix
    PATHS="$PATHS"$'\n' bash -e publish || result=$?
    test "$result" = 42
    test ! -e "$(cat config-path)"
    printf '[servers.publisher]\nendpoint = "%s/"\n' "$ENDPOINT" | diff - client
    printf '%s\n' attic push publisher:ci "$PATHS" | diff - push
    touch "$out"
  ''
