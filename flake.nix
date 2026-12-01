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

          shellHook = ''
            if [ ! -d .venv ]; then
              echo "Creating virtual environment..."
              ${python}/bin/python -m venv .venv
            fi
            source .venv/bin/activate
            if ! python -c "import ichthyoflow, prefect, improv" 2>/dev/null; then
              echo "Installing ichthyoflow[dev] from pyproject.toml..."
              pip install -e '.[dev]' --quiet
            fi
            echo "ichthyoflow dev shell (Python $(python --version 2>&1 | cut -d' ' -f2))"
          '';
        };
      }
    );
}
