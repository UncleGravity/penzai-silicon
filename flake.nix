{
  nixConfig = {
    extra-substituters = [
      "https://nix-cache.fossi-foundation.org"
    ];
    extra-trusted-public-keys = [
      "nix-cache.fossi-foundation.org:3+K59iFwXqKsL7BNu6Guy0v+uTlwsxYQxjspXzqLYQs="
    ];
  };

  inputs = {
    # Match wafer.space project-template 1.6.3; do not follow a moving branch.
    librelane.url = "github:librelane/librelane/3.1.0rc1";
  };

  outputs =
    {
      self,
      librelane,
      ...
    }:
    let
      nix-eda = librelane.inputs.nix-eda;
      devshell = librelane.inputs.devshell;
      nixpkgs = nix-eda.inputs.nixpkgs;
    in
    {
      # Outputs
      legacyPackages = nix-eda.forAllSystems (
        system:
        import nixpkgs {
          inherit system;
          overlays = [
            nix-eda.overlays.default
            devshell.overlays.default
            librelane.overlays.default
            (final: prev: {
              klayout = prev.klayout.overrideAttrs (old: {
                patches = (old.patches or [ ]) ++ [ ./nix/patches/rdb-merge-value-tags.patch ];
              });
            })
          ];
        }
      );

      packages = nix-eda.forAllSystems (system: {
        gf180mcu-klayout-drc = self.legacyPackages.${system}.callPackage ./nix/gf180mcu-klayout-drc.nix { };
        klayout-fixed = self.legacyPackages.${system}.klayout;
      });

      checks = nix-eda.forAllSystems (
        system:
        let
          pkgs = self.legacyPackages.${system};
          runset = self.packages.${system}.gf180mcu-klayout-drc;
        in
        {
          klayout-parallel = pkgs.runCommand "klayout-parallel-regression" { } ''
            ${pkgs.python3}/bin/python3 ${./nix/tests}/run.py \
              --klayout ${self.packages.${system}.klayout-fixed}/bin/klayout \
              --original-runset ${runset.src}/klayout/drc \
              --patched-runset ${runset}/share/klayout/drc \
              --fixtures ${runset.src}/klayout/drc/testing/unit \
              --output "$out"
          '';
        }
      );

      devShells = nix-eda.forAllSystems (
        system:
        let
          pkgs = self.legacyPackages.${system};
        in
        {
          core = pkgs.mkShell {
            shellHook = ''
              export PATH="$PWD/cli:$PATH"
              export PYTHONPATH="$PWD/runtime/python:$PWD''${PYTHONPATH:+:$PYTHONPATH}"
            '';
            packages = with pkgs; [
              gnumake
              cmake
              uv
              iverilog
              verilator
              yosys
              yosys-sby
              bitwuzla
              (python3.withPackages (ps: with ps; [ cocotb numpy pytest scipy ]))
            ];
          };

          accord = pkgs.mkShell {
            inputsFrom = [ self.devShells.${system}.core ];
            packages = [ pkgs.lean4 ];
          };

          memory-link = pkgs.mkShell {
            packages = with pkgs; [ gnumake (python3.withPackages (ps: [ ps.numpy ps.scipy ])) ngspice magic netgen ];
          };

          default = pkgs.librelane-shell.override ({
            extra-env = [
              {
                name = "LIBRELANE_RUNSET_CONFIG";
                value = "${self.packages.${system}.gf180mcu-klayout-drc}/librelane.yaml";
              }
            ];

            extra-packages = with pkgs; [
              # Utilities
              gnumake
              gnugrep
              gawk
              ngspice

              # Simulation
              iverilog
              verilator
              bitwuzla

              # Waveform viewing
              gtkwave
              surfer
            ];

            extra-python-packages =
              ps: with ps; [
                # Verification
                cocotb
                pytest

                # For KLayout Python DRC runner
                docopt

                # For logo generation
                pillow
                qrcode
                numpy
                scipy
              ];
          });
        }
      );
    };
}
