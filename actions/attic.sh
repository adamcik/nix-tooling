# Shared by both actions before enrolling the runner.
set -eu
export LC_ALL=C

reject() {
  echo "::error::Invalid Attic input: $1"
  exit 1
}

[[ $CLIENT_ID =~ ^[a-zA-Z0-9_-]+$ ]] || reject client-id
[[ $AUDIENCE =~ ^[a-zA-Z0-9._:/+=-]+$ ]] || reject audience
[[ $TAG =~ ^tag:[a-z][a-z0-9-]*$ ]] || reject tag
[[ $ENDPOINT =~ ^https://[a-zA-Z0-9][a-zA-Z0-9.-]*(:[0-9]{1,5})?$ ]] || reject endpoint
[[ $CACHE =~ ^[a-zA-Z0-9][a-zA-Z0-9_-]*$ ]] || reject cache

case $1 in
  setup)
    [[ $PUBLIC_KEY =~ ^[a-zA-Z0-9._-]+:[a-zA-Z0-9+/]{43}=$ ]] || reject public-key
    ;;
  publish)
    while IFS= read -r path; do
      [[ $path =~ ^/nix/store/[0-9abcdfghijklmnpqrsvwxyz]{32}-[a-zA-Z0-9+._?=-]+$ ]] || reject paths
    done <<< "${PATHS%$'\n'}"
    ;;
  *) reject operation ;;
esac
