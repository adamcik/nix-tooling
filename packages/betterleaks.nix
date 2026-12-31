{ pkgs }:
pkgs.buildGoModule (finalAttrs: {
  pname = "betterleaks";
  version = "2.0.3"; # renovate: datasource=github-releases depName=betterleaks/betterleaks
  src = pkgs.fetchFromGitHub {
    owner = "betterleaks";
    repo = "betterleaks";
    tag = "v${finalAttrs.version}";
    hash = "sha256-1Y9xWnatnJkayvBwbI9VZcqu8JSJ7GUFty5rz314jYo=";
  };
  vendorHash = "sha256-lpno7O9u27gSlCNjkEmPTXsqDKI8Q0/XdFmI0JAk/Ss=";
  # Upstream skips binary patches and filters paths before reading their content.
  patches = [ ./betterleaks-git.patch ];
  subPackages = [ "." ];
  env.CGO_ENABLED = 0;
  ldflags = [
    "-s"
    "-w"
    "-X=github.com/betterleaks/betterleaks/v2/version.Version=${finalAttrs.version}"
  ];
  meta = {
    description = "Secret scanner";
    homepage = "https://github.com/betterleaks/betterleaks";
    license = pkgs.lib.licenses.mit;
    platforms = [ "x86_64-linux" ];
    mainProgram = "betterleaks";
  };
})
