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
            pkgs.uv
            # local S3-compatible server for dev runs (tests use moto instead)
            pkgs.rustfs
            pkgs.stdenv.cc.cc.lib
            pkgs.zlib
            # opencv wheels (sati[ultralytics]) link against libGL, glib and X client libs
            pkgs.libGL
            pkgs.glib
            pkgs.libxcb
            pkgs.libx11
            pkgs.libxext
          ];

          # compiled wheels (duckdb, pyarrow, opencv, ...) need these on NixOS; the
          # trailing /run/opengl-driver/lib exposes the NVIDIA driver's libcuda.so so
          # the CUDA torch wheel (extras sati, sam2plus) finds the GPU.
          LD_LIBRARY_PATH = "${pkgs.lib.makeLibraryPath [
            pkgs.stdenv.cc.cc.lib
            pkgs.zlib
            pkgs.libGL
            pkgs.glib
            pkgs.libxcb
            pkgs.libx11
            pkgs.libxext
          ]}:/run/opengl-driver/lib";

          # The venv is derived state: `uv sync` (re)creates it to match pyproject.toml
          # and uv.lock on every entry, and is a no-op when nothing changed.
          # Use uv, not pip, in this venv. To start clean: rm -rf .venv && nix develop
          shellHook = ''
            export UV_PYTHON=${python}/bin/python
            export UV_PYTHON_DOWNLOADS=never  # uv-downloaded interpreters break on NixOS
            # all extras: the dev venv carries the GPU flows too (CUDA torch, several GB)
            uv sync --all-extras
            source .venv/bin/activate
            echo "ichthyoflow dev shell (Python $(python --version 2>&1 | cut -d' ' -f2))"
          '';
        };
      }
    );
}
