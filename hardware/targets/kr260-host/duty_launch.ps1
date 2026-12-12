param([Parameter(Mandatory=$true)][string]$SharedDirectory,
      [Parameter(Mandatory=$true)][string]$RunTag)
$ErrorActionPreference='Stop'
if($RunTag -notmatch '^[a-zA-Z0-9_-]+$'){throw 'RunTag must be a plain directory name'}
$local=Join-Path 'C:\work' $RunTag
if(Test-Path $local){throw "Fresh Windows output required: $local"}
$inputDir=Join-Path $local 'input'
$outputDir=Join-Path $local 'output'
New-Item -ItemType Directory -Path $local,$outputDir | Out-Null
Copy-Item (Join-Path $SharedDirectory 'input') $inputDir -Recurse
$manifest=Get-Content (Join-Path $inputDir 'prepare-manifest.json') -Raw | ConvertFrom-Json
$hashes=[ordered]@{}
foreach($item in $manifest.generated.PSObject.Properties){
    $digest=(Get-FileHash (Join-Path $inputDir $item.Name) -Algorithm SHA256).Hash.ToLower()
    if($digest -ne $item.Value){throw "VM input hash mismatch: $($item.Name)"}
    $hashes[$item.Name]=$digest
}
[IO.File]::WriteAllText((Join-Path $outputDir 'vm-copy-hashes.json'),($hashes|ConvertTo-Json))
$started=[DateTime]::UtcNow.ToString('o')
Push-Location $local
$ErrorActionPreference='Continue'
$replay=$manifest.implementation_parent
if($replay){
    $parentProject=$replay.windows_project
    $parentDcp=Join-Path $parentProject 'output\project\host_link.runs\impl_1\kr260_link_test_top_routed.dcp'
    $parentHash=(Get-FileHash $parentDcp -Algorithm SHA256).Hash.ToLower()
    $replayScript=Join-Path $PSScriptRoot 'duty_replay.tcl'
    & 'C:\AMDDesignTools\2025.2.1\Vivado\bin\vivado.bat' -mode batch -notrace -source $replayScript -log (Join-Path $outputDir 'report-replay.log') -journal (Join-Path $outputDir 'vivado.jou') -tclargs $inputDir $outputDir 1 $parentProject
}else{
    & 'C:\AMDDesignTools\2025.2.1\Vivado\bin\vivado.bat' -mode batch -notrace -source (Join-Path $inputDir 'kr260.tcl') -log (Join-Path $outputDir 'vivado.log') -journal (Join-Path $outputDir 'vivado.jou') -tclargs $inputDir $outputDir 1
}
$code=$LASTEXITCODE
Pop-Location
$ErrorActionPreference='Stop'
if($replay){
    if((Get-FileHash $parentDcp -Algorithm SHA256).Hash.ToLower() -ne $parentHash){throw 'Parent routed checkpoint changed'}
    Copy-Item $parentDcp (Join-Path $outputDir 'parent-impl.dcp')
    Copy-Item (Join-Path $parentProject 'output\vivado.log') (Join-Path $outputDir 'implementation.log')
    $combined="# ORIGINAL IMPLEMENTATION LOG`n"+[IO.File]::ReadAllText((Join-Path $outputDir 'implementation.log'))+"`n# REPORT-ONLY REPLAY LOG`n"+[IO.File]::ReadAllText((Join-Path $outputDir 'report-replay.log'))
    [IO.File]::WriteAllText((Join-Path $outputDir 'vivado.log'),$combined)
    $synth=Join-Path $parentProject 'output\synth-run-used.tcl'
}else{$synth=Join-Path $outputDir 'project\host_link.runs\synth_1\kr260_link_test_top.tcl'}
if(Test-Path $synth){Copy-Item $synth (Join-Path $outputDir 'synth-run-used.tcl')}
$record=[ordered]@{quarter_cycles=1;started_utc=$started;finished_utc=[DateTime]::UtcNow.ToString('o');exit_code=$code;local_project=$local;input_hashes=$hashes;launcher_sha256=(Get-FileHash $PSCommandPath -Algorithm SHA256).Hash.ToLower();programmed=$false}
if($replay){$record['mode']='REPORT_ONLY_REPLAY';$record['parent_impl_dcp']=$parentDcp;$record['parent_impl_dcp_sha256']=$parentHash;$record['replay_script_sha256']=(Get-FileHash $replayScript -Algorithm SHA256).Hash.ToLower()}
[IO.File]::WriteAllText((Join-Path $outputDir 'vm-build.json'),($record|ConvertTo-Json -Depth 4))
Get-ChildItem $outputDir -File | Copy-Item -Destination $SharedDirectory
exit $code
