{
  description = "Ichthyoflow pipeline contracts and Prefect workflows";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    flake-utils.url = "github:numtide/flake-utils";
  };

  outputs = { self, nixpkgs, flake-utils }:
    flake-utils.lib.eachDefaultSystem (system:
      let
        pkgs = nixpkgs.legacyPackages.${system};
        # 3.12 so sati (detection) can run in-process later
        python = pkgs.python312;
      in {
        devShells.default = pkgs.mkShell {
          packages = [
            python
            pkgs.git
            # local S3-compatible server for dev runs (tests use moto instead)
            pkgs.rustfs
            pkgs.stdenv.cc.cc.lib
            pkgs.zlib
          ];

          # compiled wheels (duckdb, pyarrow, ...) need libstdc++ and zlib on NixOS
          LD_LIBRARY_PATH = pkgs.lib.makeLibraryPath [
            pkgs.stdenv.cc.cc.lib
            pkgs.zlib
          ];

          # The venv is derived state: nix develop (re)creates it to match flake.nix
          # and pyproject.toml. Don't pip-install by hand; edit pyproject.toml and
          # re-enter the shell. To start clean: rm -rf .venv && nix develop
          shellHook = ''
            # Recreate the venv if it was built from a different Python than this flake's.
            if [ -d .venv ] && ! grep -q "^home = ${python}/bin$" .venv/pyvenv.cfg 2>/dev/null; then
              echo "Python changed; recreating .venv..."
              rm -rf .venv
            fi
            if [ ! -d .venv ]; then
              echo "Creating virtual environment..."
              ${python}/bin/python -m venv .venv
            fi
            source .venv/bin/activate

            # Reinstall whenever pyproject.toml changes. The stamp is written only after
            # a successful install, so an interrupted install is retried on next entry.
            stamp=.venv/.pyproject.sha256
            want=$(sha256sum pyproject.toml | cut -d' ' -f1)
            if [ "$(cat "$stamp" 2>/dev/null)" != "$want" ]; then
              echo "pyproject.toml changed; installing ichthyoflow[dev]..."
              if pip install -e '.[dev]' --quiet; then
                echo "$want" > "$stamp"
              else
                echo "pip install failed; fix pyproject.toml and re-enter the shell" >&2
              fi
            fi
            echo "ichthyoflow dev shell (Python $(python --version 2>&1 | cut -d' ' -f2))"
          '';
        };
      }
    );
}
