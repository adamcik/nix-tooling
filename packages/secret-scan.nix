{ pkgs, betterleaks }:
(pkgs.writers.makeScriptWriter
  {
    interpreter = "${pkgs.python3.interpreter} -I";
  }
  "/bin/secret-scan"
  (
    pkgs.replaceVars ../actions/secret-scan/scan.py {
      betterleaks = "${betterleaks}/bin/betterleaks";
      config = ../actions/secret-scan/betterleaks.toml;
      git = "${pkgs.git}/bin/git";
      version = betterleaks.version;
      bubblewrap = "${pkgs.bubblewrap}/bin/bwrap";
    }
  )
).overrideAttrs
  (_: {
    passthru.bubblewrap = pkgs.bubblewrap;
  })
