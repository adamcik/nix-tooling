{ pkgs, betterleaks }:
pkgs.runCommand "secret-scan-${betterleaks.version}" { } ''
  mkdir -p "$out/bin"
  substitute ${../actions/secret-scan/scan.py} "$out/bin/secret-scan" \
    --replace-fail '@python@' '${pkgs.python3}/bin/python3' \
    --replace-fail '@betterleaks@' '${betterleaks}/bin/betterleaks' \
    --replace-fail '@git@' '${pkgs.git}/bin/git' \
    --replace-fail '@version@' '${betterleaks.version}' \
    --replace-fail '@seccomp@' '${pkgs.libseccomp.lib}/lib/libseccomp.so.2'
  chmod +x "$out/bin/secret-scan"
''
