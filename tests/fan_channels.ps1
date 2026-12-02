param([Parameter(Mandatory=$true)][string]$Probe)
$ErrorActionPreference = 'Stop'
$assembly = [Reflection.Assembly]::LoadFrom((Resolve-Path -LiteralPath $Probe))
$type = $assembly.GetType('HardwareFans+Channels', $true)
$flags = [Reflection.BindingFlags]'NonPublic, Instance'
$add = $type.GetMethod('Add', $flags)
$resolve = $type.GetMethod('Resolve', $flags)
function Add-Sample($bank, $source, $id, $name, [double]$rpm, [bool]$controller=$true) {
    $null = $add.Invoke($bank, [object[]]@($source, $id, $name, $rpm, $null, $controller))
}
$checks = 0
function Require($condition, $meaning) {
    if (!$condition) { throw $meaning }
    $script:checks++
}
$bank = [Activator]::CreateInstance($type, $true)
Add-Sample $bank 'LibreHardwareMonitor' '/lpc/test/fan/0' 'Fan #1' 1100
Add-Sample $bank 'LibreHardwareMonitor' '/lpc/test/fan/1' 'Fan #2' 1100
Add-Sample $bank 'LibreHardwareMonitor' '/lpc/test/fan/2' 'AIO_PUMP' 3200
Add-Sample $bank 'LibreHardwareMonitor' '/gpu-nvidia/0/fan/0' 'Fan #1' 700 $false
Add-Sample $bank 'LibreHardwareMonitor 内置' '/lpc/test/fan/1' 'SYS_FAN1' 1105
Add-Sample $bank 'LibreHardwareMonitor 内置' '/lpc/test/fan/3' 'SYS_FAN2' 0
Add-Sample $bank 'LibreHardwareMonitor 内置' '/lpc/test/fan/0' 'CPU_FAN' 1105
Add-Sample $bank 'Windows 显卡驱动' 'pci:0.0.0' 'GPU 1' 990 $false
Add-Sample $bank 'LibreHardwareMonitor' '/nvme/0/fan/0' 'Fan #1' 900 $false
Add-Sample $bank 'LibreHardwareMonitor' '/lpc/test/fan/4' 'SYS_FAN2' ([double]::NaN)
$mapped = $resolve.Invoke($bank, [object[]]@($false))
Require ($mapped['board_fan'].Count -eq 2) 'Expected exactly two distinct board headers, with repeated provider IDs deduplicated'
Require ($mapped['board_fan'][1].value -eq 0) 'A physically stopped fan must be selectable'
Require ($mapped['cpu_fan'][0].id -eq '/lpc/test/fan/0') 'CPU and chassis headers must be separate'
Require ($mapped['cpu_pump'][0].value -eq 3200) 'The pump must remain separate from board RPM'
Require ($mapped['gpu_fan'].Count -eq 1) 'GPU must remain independent'
Require ($resolve.Invoke($bank, [object[]]@($true))['gpu_fan'][0].id -eq 'pci:0.0.0') 'A pinned GPU must only use the verified adapter'
$bare = [Activator]::CreateInstance($type,$true)
Add-Sample $bare 'EC' '/board/ec/fan/0' 'Fan #1' 1234
Add-Sample $bare 'EC' '/board/ec/fan/1' 'Fan #2' 1234
$two = $resolve.Invoke($bare,[object[]]@($false))
Require ($two['cpu_fan'].Count -eq 1 -and $two['board_fan'].Count -eq 1) 'Two generically named channels must not collapse'
Require ($two['cpu_fan'][0].id -ne $two['board_fan'][0].id) 'The same channel cannot occupy two roles'
$one = [Activator]::CreateInstance($type,$true)
Add-Sample $one 'EC' '/board/ec/fan/1' 'Fan #2' 0
$single = $resolve.Invoke($one,[object[]]@($false))
Require ($single.Count -eq 0) 'An unidentified zero header alone does not establish that a fan is connected'
$preferences = $type.GetField('preferences',$flags)
$inventory = $type.GetField('available',$flags)
Require ($inventory.GetValue($one).Count -eq 1) 'The zero header remains available for manual binding'
$prefs = $preferences.GetValue($one)
$prefs.bindings = [Collections.Generic.Dictionary[string,string]]::new()
$prefs.bindings.Add('cpu_fan','/board/ec/fan/1')
$manualZero = $resolve.Invoke($one,[object[]]@($false))
Require ($manualZero['cpu_fan'].Count -eq 1 -and $manualZero['cpu_fan'][0].value -eq 0) 'A known stopped CPU fan must deliver true zero'

$five = [Activator]::CreateInstance($type,$true)
$rpm = @(0,2547.2,534.9,0,0)
for ($i=0; $i -lt $rpm.Count; $i++) {
    Add-Sample $five 'EC' "/lpc/test/fan/$i" "Fan #$($i+1)" $rpm[$i]
}
$actual = $resolve.Invoke($five,[object[]]@($false))
Require ($actual.Count -eq 2 -and $inventory.GetValue($five).Count -eq 5) 'Five raw headers with two working fans must produce two roles'
Require ($actual['cpu_fan'][0].value -eq 2547.2 -and $actual['cpu_fan'][0].id -eq '/lpc/test/fan/1') 'CPU must follow the first working physical header, retaining the decimal'
Require ($actual['board_fan'].Count -eq 1 -and $actual['board_fan'][0].value -eq 534.9) 'Chassis fan must retain its independent fractional RPM'
$prefs = $preferences.GetValue($five)
$prefs.observed = [Collections.Generic.Dictionary[string,string]]::new()
$prefs.observed.Add('/lpc/test/fan/1','cpu_fan')
$prefs.observed.Add('/lpc/test/fan/2','board_fan')
Add-Sample $five 'EC' '/lpc/test/fan/1' 'Fan #2' 0
$stopped = $resolve.Invoke($five,[object[]]@($false))
Require ($stopped['cpu_fan'][0].value -eq 0 -and $stopped['board_fan'][0].value -eq 534.9) 'A stop after detection must not interchange CPU and chassis'
$prefs.observed.Clear()
$prefs.bindings = [Collections.Generic.Dictionary[string,string]]::new()
$prefs.bindings.Add('cpu_fan','/lpc/test/fan/9')
$absent = $resolve.Invoke($five,[object[]]@($false))
Require (!$absent.ContainsKey('cpu_fan')) 'A missing manual binding must not silently select a different fan'
$numbered = [Activator]::CreateInstance($type,$true)
Add-Sample $numbered 'EC' '/lpc/test/fan/10' 'Fan #11' 507.6
Add-Sample $numbered 'EC' '/lpc/test/fan/2' 'Fan #3' 2662.8
$numeric = $resolve.Invoke($numbered,[object[]]@($false))
Require ($numeric['cpu_fan'][0].value -eq 2662.8) 'Header order must be numeric across double digits'
"Fan probe verification passed ($checks channel mapping checks)."
