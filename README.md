# nix-tooling

nix-tooling provides shared formatting and lint checks for repositories that use Nix
flakes and `flake-parts`. Import `common` and the language modules you need, then run
`nix fmt` to format your files and `nix flake check` to check them.

You choose the modules explicitly. They do not detect languages, build applications,
manage dependencies, or add development shells. A separate
[GitHub Actions setup action](#github-actions) installs Nix without choosing what your
CI runs; an optional check action provides formatting validation and flake checks.

## Setup

Add these inputs to your existing `flake.nix`:

```nix
inputs.nix-tooling.url = "github:adamcik/nix-tooling";
inputs.nix-tooling.inputs.nixpkgs.follows = "nixpkgs";
```

Import `common` alongside your language modules inside `flake-parts.lib.mkFlake`. You do
not need a separate treefmt-nix input: the `common` module imports it for you.

For a Python project with Django templates:

```nix
outputs = inputs@{ flake-parts, ... }:
  flake-parts.lib.mkFlake { inherit inputs; } {
    systems = [ "x86_64-linux" ];
    imports = [
      inputs.nix-tooling.flakeModules.formatting.common
      inputs.nix-tooling.flakeModules.formatting.python
      inputs.nix-tooling.flakeModules.formatting.django
    ];
  };
```

For Go, use these imports instead:

```nix
imports = [
  inputs.nix-tooling.flakeModules.formatting.common
  inputs.nix-tooling.flakeModules.formatting.go
];
```

Always include `common`; the language modules depend on it. When migrating, remove
previous flake formatter assignments and Alejandra configuration. All Nix files use
**nixfmt**.

## Choose Modules

All modules below are exported under `flakeModules.formatting`. They configure
formatting and related checks, not development shells or application builds.

| Module      | Tools and files                                                        |
| ----------- | ---------------------------------------------------------------------- |
| `common`    | nixfmt, rumdl for Markdown, dprint for JSON/JSONC/TOML, and actionlint |
| `python`    | Ruff formatting and a separate, non-fixing `checks.ruff`               |
| `django`    | djlint for `*.html`, `*.jinja`, `*.jinja2`, and `*.j2`                 |
| `go`        | gofmt, followed by goimports                                           |
| `rust`      | rustfmt (upstream defaults to edition 2024)                            |
| `web`       | oxfmt for JS/TS, CSS/SCSS, Vue, GraphQL, MDX, and YAML                 |
| `terraform` | OpenTofu `fmt` for Terraform configuration                             |

Markdown prose wraps at about 88 columns. Tables keep aligned columns even when they
exceed that width.

The `web` module leaves standalone HTML to djlint and Markdown, JSON, JSONC, and TOML to
rumdl and dprint. This prevents those formatters from processing the same files. Add
other formatters explicitly if your project needs file types not listed here.

## Format and Check

Run these commands from your repository:

```sh
nix fmt
nix flake check
```

`nix fmt` runs the treefmt wrapper to format files with the tools you selected. It also
runs actionlint to check GitHub Actions workflows. Markdown uses `rumdl fmt`, including
automatic fixes for enabled rules. Prose reflows at 88 columns; code blocks and tables
are exempt from the line-length rule. Remaining lint diagnostics are reported, but
`rumdl fmt` does not fail solely for unfixable lint issues. The common module also adds
a separate, read-only `checks.rumdl` so those issues fail `nix flake check`.

The common module uses stock nixpkgs actionlint so Nix can reuse binaries from
`cache.nixos.org`. Update the nix-tooling flake input, not just the setup action, and
remove any override that forces stock actionlint.

The formatter ignores unknown-label errors for `ubuntu-26.04` and `ubuntu-26.04-arm`
without overriding repository actionlint settings. OS conflict checks for these two
labels require a version of actionlint that recognizes them.

`nix flake check` automatically includes `checks.treefmt`. That check fails if files
need formatting or actionlint reports errors. `checks.rumdl` checks Markdown lint rules
without changing files, using the same rule settings as formatting. It scans the project
root using rumdl's configuration and exclusions, not treefmt exclusions. The `python`
module also adds `checks.ruff`, which checks Python lint rules without changing files.
Ruff linting runs separately from formatting, so `nix fmt` does not apply Ruff lint
fixes.

Flake checks use the Nix source snapshot. For Git-based flakes, add new files to Git
before checking them. dprint plugins come from nixpkgs; checks do not download them
inside the build sandbox.

## Customize Settings

Use treefmt-nix options in `perSystem`. Lists merge with the module defaults; use
`lib.mkForce` when you want to replace a list:

```nix
perSystem = { lib, ... }: {
  treefmt.programs.djlint.excludes = [ "vendor/*" "generated/*" ];
  treefmt.programs.djlint.includes = lib.mkForce [ "templates/*.html" ];
  treefmt.programs.rustfmt.edition = "2021";
};
```

Select a template profile in your djlint project configuration.

rumdl reads your project configuration. The common module passes its prose-wrapping and
table-alignment settings as inline overrides, which take precedence over that
configuration. To replace them, use
`treefmt.settings.formatter.rumdl-format.options = lib.mkForce [ ... ];` and include
`"fmt"` and `"--no-cache"` in the replacement list.

Ruff reads your `pyproject.toml` or Ruff configuration. Its lint check does not use
treefmt exclusions. To exclude files from Ruff linting, set `extend-exclude` under
`[tool.ruff]` in `pyproject.toml`, or use the equivalent Ruff configuration.

To improve lint-check cache reuse, optionally set `nix-tooling.ruff.source` to a
filtered source. It defaults to `treefmt.projectRoot`; interactive formatting and
`checks.treefmt` remain unchanged. For example, exclude a documentation directory that
contains no Python files, executable examples, or Ruff configuration:

```nix
perSystem = { lib, ... }: {
  nix-tooling.ruff.source = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.difference (lib.fileset.gitTracked ./.) ./docs;
  };
};
```

This keeps new tracked files included by default. For a deliberately narrower source,
use `lib.fileset.unions [ ./src ./tests ./pyproject.toml ]` instead. Preserve relative
paths and include every configuration file Ruff reads, including nested configuration,
files referenced by `extend`, and files used to infer the Python version. Omitting a
configuration file can silently change lint rules or configuration discovery. Filtering
does not replace Ruff's own file exclusions.

Additional checks are opt-in. Enable treefmt-nix's `zizmor`, `shellcheck`, `shfmt`,
`deadnix`, or `statix` programs in your repository if you need them.

## GitHub Actions

Use `actions/nix-setup` to install upstream Nix on a GitHub-hosted x86_64 Ubuntu runner.
The action is independent of the flake modules; your repository does not need to use
flake-parts to call it.

```yaml
permissions:
  contents: read

jobs:
  check:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7
        with:
          persist-credentials: false
      - uses: adamcik/nix-tooling/actions/nix-setup@COMMIT_SHA
      # Add repository-specific cache setup here, if needed.
      - run: nix flake check
```

Replace `COMMIT_SHA` with the full commit SHA of the nix-tooling version you want to
use. This pin is separate from your flake input. Add your own workflow triggers.

The action uses Cachix's Nix installer, but does not configure Cachix, Attic, or any
other additional cache. It does not check out code, update locks, format files, or run
builds. You choose the commands: for example, `nix flake check --no-build` for
evaluation only, `nix flake check` to build declared checks, or a selected `nix build`
target. The installer enables flakes and uses the job's GitHub token for Nix fetches by
default.

### Formatting and Flake Checks

Use four explicit steps to check out code, verify action dependencies, set up Nix, and
validate formatting and flake checks:

```yaml
- uses: actions/checkout@main
  with:
    persist-credentials: false
- uses: adamcik/nix-tooling/actions/verify-actions-lock@main
- uses: adamcik/nix-tooling/actions/nix-setup@main
# Add repository-specific cache setup here, if needed.
- uses: adamcik/nix-tooling/actions/nix-check@main
```

Use these branch references with a generated `.github/workflows/actions.lock`, as
described below. The lockfile also covers the setup action's transitive dependencies.

`nix-check` requires Nix with flakes enabled and a formatter that accepts treefmt's
`--ci` flag. It does not install Nix, check out code, or verify the Actions lockfile. It
runs `nix fmt -- --ci`, then `nix flake check --print-build-logs`, stopping on failure.
Treefmt's CI mode disables its cache and fails if formatting changes are needed; it can
rewrite checkout files before failing, so this is not a read-only check. Neither action
commits changes or updates dependency locks explicitly. Flake checking has no `--ci`
mode; normal Nix parallelism settings apply without a forced `--max-jobs` limit.

### Secret Scanning

After `nix-setup`, use `actions/secret-scan` to run the source-built, pinned Betterleaks
release on x86_64 Linux. Check out complete history with `fetch-depth: 0` and
`persist-credentials: false`. The action builds its scanner from its own Nix flake; the
caller does not need a flake input or formatting modules.

```yaml
- uses: adamcik/nix-tooling/actions/secret-scan@COMMIT_SHA
  with:
    mode: changes
    base: ${{ github.event.pull_request.base.sha }}
    head: ${{ github.event.pull_request.head.sha }}
```

Run that range only on pull requests. `changes` scans commits reachable from `head` but
not `base`, including merge patches and commit messages. For a full scan, omit all
inputs: it scans all locally available history, merge patches, commit and tag messages,
notes, and stored blobs. It does not fetch refs, scan untracked working files, or
recover objects absent from the checkout. Shallow and partial clones fail.

Scanner execution uses bubblewrap with an isolated network namespace, read-only
repository and Nix-store mounts, and private temporary storage. It explicitly disables
credential validation and analysis. Build-time dependency downloads happen before that
restriction. Output contains only scan status and finding path, line, and rule; raw
reports and diagnostics are private temporary files, not uploaded artifacts. Findings,
coverage warnings, errors, and incomplete scans fail CI. Repository config, ignore
files, inherited scanner environment, and inline allow markers cannot silently suppress
findings; this initial interface has no exception or baseline mechanism.

The action downloads signed builds from the public
[`nix-tooling` Cachix cache](https://nix-tooling.cachix.org), using the pinned public
key below. Missing builds are built from pinned source. Consumers need no publishing
token. With a Nix daemon, the runner must be trusted to add this cache; `nix-setup` does
this by default. Set `cache: 'false'` to leave cache configuration entirely to the
caller.

```text
nix-tooling.cachix.org-1:q3dyJkdaJoBbqdEyBGjlRxSNPw51xiSM/28Q43fwK+8=
```

Only successful pushes to this repository's `main` branch publish the scanner runtime
closure to Cachix. Publishing uses a cache-scoped write token in the repository's
`CACHIX_AUTH_TOKEN` Actions secret; PR and consumer steps never receive it. Repository
snapshots, checks, scan reports, and the whole Nix store are not published. Forks do not
run the publisher. Changing the cache's signing key requires reviewing this pin.

Bubblewrap requires unprivileged user namespaces. On restricted GitHub-hosted Linux
runners, the action loads an AppArmor permission for the exact pinned bubblewrap
executable using passwordless sudo; it does not disable the restriction globally. Other
hosts must provide the required namespace permission themselves. Isolation failures fail
the scan without an unsandboxed fallback. Run this action before `nix-check` when the
repository's flake checks also exercise the sandbox.

### Actions Dependency Lockfiles

`actions/verify-actions-lock` installs the pinned gh-actions-lock release and runs
`gh actions-lock --verify` in one step. It defaults to the caller's job token; pass
`github-token` only when action dependencies need another read token.

```yaml
permissions:
  contents: read

steps:
  - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7
    with:
      persist-credentials: false
  - uses: adamcik/nix-tooling/actions/verify-actions-lock@COMMIT_SHA
```

Pin the action to a full commit SHA and run it on pull requests and the default branch.
The runner must have `gh` and Bash installed; GitHub-hosted Ubuntu runners provide both.
Verification needs network access and read access to the action repositories, so keep it
outside `nix flake check`.

Generate `.github/workflows/actions.lock` after adding the action call, using
`gh actions-lock --no-interactive --no-narrow` to preserve existing SHA pins and version
comments. This action only verifies: it does not generate locks, accept moved pins, or
ignore local actions. Use `$/` references for same-repository actions so their
dependencies can be locked. Remote reusable workflow calls are not covered.

### Lockfile Version Changes

`actions/lockfile-version-changes` compares the resolved package versions in root-level
`mise.lock`, `mise.<environment>.lock`, `uv.lock`, `Cargo.lock`, `package-lock.json`,
and `pnpm-lock.yaml` files. It emits a Markdown table that labels major, minor, patch,
prerelease, and build-only changes, and identifies direct and transitive application
dependencies. It does not currently parse `flake.lock`.

Check out the complete history so the action can find the branch's merge base. A later
step can publish the action's `message` output as a sticky pull-request comment:

```yaml
permissions:
  contents: read
  pull-requests: write

steps:
  - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7
    with:
      fetch-depth: 0
      persist-credentials: false
  - id: lockfile-changes
    uses: adamcik/nix-tooling/actions/lockfile-version-changes@COMMIT_SHA
    with:
      base: ${{ github.event.pull_request.base.sha }}
      head: ${{ github.event.pull_request.head.sha }}
  - uses: step-security/sticky-pull-request-comment@3f74a8f2b4dc745810ded9bbfd887679bccd13c2 # v3.0.5
    with:
      header: lockfile-version-changes
      message: ${{ steps.lockfile-changes.outputs.message }}
```

Run these steps only for `pull_request` events. The action reads lockfiles and writes
the summary output; it does not create or update comments itself.

### Private Flake Inputs

To fetch inputs from other private GitHub repositories, pass a token with read access to
those repositories. The job's default token is scoped to the caller repository.

```yaml
- uses: adamcik/nix-tooling/actions/nix-setup@COMMIT_SHA
  with:
    github-token: ${{ secrets.NIX_GITHUB_TOKEN }}
```

You can also pass a token generated by a preceding GitHub App step. The installer writes
`access-tokens = github.com=<token>` to `/etc/nix/nix.conf`; it does not set the
`NIX_CONFIG` environment variable. Later Nix commands use that configuration. Do not
print the configuration or pass a privileged token to jobs running untrusted
pull-request code.

### Optional Disk Cleanup

Set `make-space: "true"` to run
[Nothing but Nix](https://github.com/wimpysworld/nothing-but-nix) before installing Nix:

```yaml
- uses: adamcik/nix-tooling/actions/nix-setup@COMMIT_SHA
  with:
    make-space: "true"
```

The default is `"false"`. When enabled, cleanup uses upstream's `cleave` mode and waits
for completion. It removes preinstalled software, including Docker, tool caches,
language SDKs, and `/usr/local`, then combines disk space into a Btrfs volume for
`/nix`. It reserves 2 GiB on `/` and 1 GiB on `/mnt` using upstream defaults. Run it
before installing other job tools, and do not enable it if later steps need the removed
software. Cleanup requires Nix not to be installed already.

Only the exact strings `"true"` and `"false"` are accepted. Self-hosted, ARM, macOS, and
Windows runners are rejected before cleanup or installation.

### Nix Trust and Configuration

The runner user is trusted by default, matching the underlying installer. Set
`trust-runner-user: "false"` when the job must not override daemon security settings.
Pass additional daemon settings through `extra-conf`:

```yaml
- uses: adamcik/nix-tooling/actions/nix-setup@COMMIT_SHA
  with:
    trust-runner-user: "false"
    extra-conf: |
      accept-flake-config = false
```

`trust-runner-user` accepts only `"true"` or `"false"`. `extra-conf` is appended to
`/etc/nix/nix.conf`, not exported as `NIX_CONFIG`. Avoid printing that file because it
also contains the GitHub access token. Explicit `extra-conf` settings can override
installer defaults; keep them under the workflow author's control.

## Development

Before submitting changes, run `nix fmt` and `nix flake check`. This repository uses its
own `common` module. Its checks also combine all exported modules and run them against
small sample files. The `nix-setup` check validates the action and workflow schemas and
tests the setup guards without installing Nix or deleting runner software. The
`verify-actions-lock` check validates the composite action and tests command ordering
and failure propagation with a fake `gh`, without network access. It does not substitute
for upstream provenance verification in consumer CI. The `nix-ci` check validates the
check action schema, workflow step order, command order, and failure propagation with a
fake `nix`.

The GitHub CI workflow uses `$/` references to verify its Actions lockfile, set up Nix,
run checks, and scan secrets at the workflow's commit. Pull requests scan their commit
range; pushes and manual runs scan all local history and stored blobs. The `secret-scan`
check tests detection, metadata-only output, network and filesystem isolation, and
failure handling using disposable credentials and repositories. The workflow's manual
trigger can enable `make-space` to exercise cleanup on a disposable runner; normal push
and pull-request runs leave cleanup disabled.

This repository tests `x86_64-linux` only. Your repository chooses its own systems; the
exported modules do not set them.

## License

Licensed under the [Apache License 2.0](LICENSE).
