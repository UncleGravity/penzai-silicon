@echo off
setlocal
cd /d "%~dp0"
call "C:\AMDDesignTools\2025.2.1\Vivado\settings64.bat"
if errorlevel 1 exit /b 1
for %%P in (bringup centered) do (
  pushd %%P
  call vivado -mode batch -source ../program.tcl -tclargs %%P
  if errorlevel 1 exit /b 1
  if not exist shohin-%%P.bit exit /b 2
  call bootgen -arch zynqmp -image bit.bif -process_bitstream bin -w on
  if errorlevel 1 exit /b 3
  if not exist shohin-%%P.bit.bin exit /b 4
  powershell.exe -NoProfile -NonInteractive -Command "Get-FileHash -Algorithm SHA256 shohin-%%P.bit,shohin-%%P.bit.bin | ForEach-Object { $_.Hash.ToLowerInvariant() + '  ' + (Split-Path -Leaf $_.Path) }" > images.sha256
  if errorlevel 1 exit /b 5
  popd
)
echo Shohin images done
