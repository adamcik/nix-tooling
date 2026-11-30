{
  description = "Small, composable flake-parts tooling modules";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixpkgs-unstable";
    flake-parts.url = "github:hercules-ci/flake-parts";
    flake-parts.inputs.nixpkgs-lib.follows = "nixpkgs";
    treefmt-nix.url = "github:numtide/treefmt-nix";
    treefmt-nix.inputs.nixpkgs.follows = "nixpkgs";
  };

  outputs =
    inputs@{ flake-parts, treefmt-nix, ... }:
    let
      flakeModules.formatting = {
        common = {
          imports = [
            treefmt-nix.flakeModule
            ./modules/treefmt.nix
          ];
        };
        python = ./modules/python.nix;
        django = ./modules/django.nix;
        go = ./modules/go.nix;
        rust = ./modules/rust.nix;
        web = ./modules/web.nix;
        terraform = ./modules/terraform.nix;
      };
    in
    flake-parts.lib.mkFlake { inherit inputs; } {
      systems = [ "x86_64-linux" ];
      imports = [ flakeModules.formatting.common ];
      flake = { inherit flakeModules; };

      perSystem =
        {
          config,
          pkgs,
          system,
          ...
        }:
        let
          composed = flake-parts.lib.mkFlake { inherit inputs; } {
            systems = [ system ];
            imports = builtins.attrValues flakeModules.formatting;
            perSystem.treefmt.projectRoot = ./tests/fixtures;
          };
        in
        {
          # actionlint 1.7.12 predates GitHub's same-repository reference syntax.
          # https://github.com/rhysd/actionlint/issues/711
          treefmt.settings.formatter.actionlint.options = [
            "-ignore"
            ''^specifying action "\$/actions/(verify-actions-lock|nix-setup|nix-check)" in invalid format because ref is missing\.''
          ];
          checks.modules-format = composed.checks.${system}.treefmt;
          checks.modules-rumdl = composed.checks.${system}.rumdl;
          checks.modules-ruff = composed.checks.${system}.ruff;
          checks.go-toolchain = import ./tests/go-toolchain.nix {
            inherit
              inputs
              flakeModules
              pkgs
              system
              ;
          };
          checks.ruff-source = import ./tests/ruff-source.nix {
            inherit
              inputs
              flakeModules
              pkgs
              system
              ;
          };
          checks.lockfile-version-changes = import ./tests/lockfile-version-changes.nix {
            inherit pkgs;
          };
          checks.nix-setup = import ./tests/nix-setup.nix { inherit pkgs; };
          checks.verify-actions-lock = import ./tests/verify-actions-lock.nix { inherit pkgs; };
          checks.nix-ci = import ./tests/nix-ci.nix { inherit pkgs; };
          checks.actionlint = import ./tests/actionlint.nix {
            inherit pkgs;
            actionlint = config.treefmt.programs.actionlint.package;
          };
          checks.markdown = import ./tests/markdown.nix {
            inherit pkgs;
            formatter = config.treefmt.build.wrapper;
          };
          checks.rumdl-lint = import ./tests/rumdl-lint.nix {
            inherit
              inputs
              flakeModules
              pkgs
              system
              ;
          };
        };
    };
}
