{ stdenvNoCC, fetchFromGitHub }:

stdenvNoCC.mkDerivation {
  pname = "gf180mcu-klayout-drc";
  version = "f36c789-worker-exit-fix";

  # This is the DRC source used by the project's pinned open_pdks release.
  # Keep this revision aligned with PDK_COMMIT in Makefile.
  src = fetchFromGitHub {
    owner = "fossi-foundation";
    repo = "globalfoundries-pdk-libs-gf180mcu_fd_pv";
    rev = "f36c7890d9f3b512a6743ed4740edcd5e533196f";
    hash = "sha256-FWDBqjrmIAeLr4WM6qqZ8IO8cgPsBhfc47yioFrE/FY=";
  };

  patches = [ ./patches/gf180mcu-worker-exit.patch ];
  dontBuild = true;

  installPhase = ''
    runHook preInstall
    mkdir -p "$out/share/klayout/drc"
    cp klayout/drc/*.rb klayout/drc/gf180mcu.drc "$out/share/klayout/drc/"
    cp -r klayout/drc/rule_decks "$out/share/klayout/drc/"
    cat > "$out/librelane.yaml" <<EOF
    KLAYOUT_DRC_RUNSET: $out/share/klayout/drc/gf180mcu.drc
    KLAYOUT_DENSITY_RUNSET: $out/share/klayout/drc/gf180mcu.drc
    KLAYOUT_ANTENNA_RUNSET: $out/share/klayout/drc/gf180mcu.drc
    EOF
    runHook postInstall
  '';
}
