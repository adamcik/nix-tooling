{ pkgs }:
pkgs.stdenvNoCC.mkDerivation rec {
  pname = "betterleaks";
  version = "2.0.3"; # renovate: datasource=github-releases depName=betterleaks/betterleaks
  src = pkgs.fetchurl {
    url = "https://github.com/betterleaks/betterleaks/releases/download/v${version}/betterleaks_${version}_linux_x64.tar.gz";
    hash = "sha256-CDAJBdnFJqGXEneboFCEpzTtn9zGM9pyqOxKcIproqw=";
  };
  sourceRoot = ".";
  installPhase = ''
    runHook preInstall
    install -Dm755 betterleaks "$out/bin/betterleaks"
    runHook postInstall
  '';
  meta = {
    description = "Secret scanner (pinned upstream release)";
    homepage = "https://github.com/betterleaks/betterleaks";
    license = pkgs.lib.licenses.mit;
    platforms = [ "x86_64-linux" ];
    mainProgram = "betterleaks";
  };
}
