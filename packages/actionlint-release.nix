{
  actionlint,
  callPackage,
  go,
  runCommand,
}:
let
  patched = callPackage ./actionlint.nix { };
in
runCommand "actionlint-${actionlint.version}-ubuntu2604-linux-amd64.tar.gz" { } ''
  # Ship the static executable, not the wrapper tied to this nixpkgs closure.
  install -Dm755 ${patched}/bin/.actionlint-wrapped bin/actionlint
  install -Dm644 ${actionlint.src}/LICENSE.txt licenses/actionlint/LICENSE.txt
  tar -xOf ${go.src} go/LICENSE > licenses/go-LICENSE
  (cd ${actionlint.goModules} && find . -iname 'license*' -o -iname 'notice*') |
    while read -r file; do
      install -Dm644 "${actionlint.goModules}/$file" "licenses/$file"
    done
  tar --sort=name --mtime=@1 --owner=0 --group=0 -cf - bin licenses | gzip -n > "$out"

  mkdir unpacked
  tar -xzf "$out" -C unpacked
  unpacked/bin/actionlint -version | grep -Fx '${actionlint.version}'
  unpacked/bin/actionlint - < ${../tests/fixtures/.github/workflows/check.yml}
''
