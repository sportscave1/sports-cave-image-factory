param([Parameter(Mandatory)][ValidatePattern('^\d+\.\d+\.\d+(\.\d+)?$')][string]$Version)
# Invoke only a unique, named Reload control in the matching unpacked card.
# Do not restart Edge, use keystrokes, click coordinates, or toggle other extensions.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$edge = Join-Path ${env:ProgramFiles(x86)} 'Microsoft\Edge\Application\msedge.exe'
Start-Process -FilePath $edge -ArgumentList 'edge://extensions/?q=Sports%20Cave%20Companion' -WindowStyle Hidden
$element = [System.Windows.Automation.AutomationElement]
$scope = [System.Windows.Automation.TreeScope]
$all = [System.Windows.Automation.Condition]::TrueCondition
$buttons = [System.Windows.Automation.PropertyCondition]::new(
    $element::ControlTypeProperty,[System.Windows.Automation.ControlType]::Button)
$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
for ($attempt=0; $attempt -lt 10; $attempt++) {
    Start-Sleep -Milliseconds 900
    $matchesFound = @()
    foreach ($window in $element::RootElement.FindAll($scope::Children, $all)) {
        if ($window.Current.Name -notmatch '^Extensions.*Microsoft\W+Edge' -or
            (Get-Process -Id $window.Current.ProcessId -ErrorAction SilentlyContinue).Name -ne 'msedge') {continue}
        foreach ($button in $window.FindAll($scope::Descendants,$buttons)) {
            if ($button.Current.Name -notmatch '^Reload( extension)?( Sports Cave Companion)?$' -or
                -not $button.Current.IsEnabled) {continue}
            $parent = $button
            for ($i=0; $i -lt 5; $i++) {
                $parent = $walker.GetParent($parent)
                if ($null -eq $parent) {break}
                $children = $parent.FindAll($scope::Descendants,$all)
                $names = @($children | ForEach-Object { $_.Current.Name })
                $reloads = @($names | Where-Object { $_ -match '^Reload' })
                if ($reloads.Count -gt 1) {break}
                if ($names -contains 'Sports Cave Companion' -and $names -contains $Version -and
                    $names -contains 'cakljpcnjfimphkifglkhhilafmkpnmc' -and
                    $reloads.Count -eq 1 -and @($names | Where-Object { $_ -eq 'Details' }).Count -eq 1) {
                    $matchesFound += $button
                    break
                }
            }
        }
    }
    if ($matchesFound.Count -eq 1) {
        $matchesFound[0].GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
        exit 0
    }
    if ($matchesFound.Count -gt 1) {break}
}
throw 'A unique Sports Cave Companion reload control could not be confirmed.'
