param([Parameter(Mandatory)][ValidatePattern('^\d+\.\d+\.\d+(\.\d+)?$')][string]$Version,
      [switch]$CheckOnly)
# Invoke only a unique, named Reload control in the matching unpacked card.
# Do not restart Edge, use keystrokes, click coordinates, or toggle other extensions.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$edge = Join-Path ${env:ProgramFiles(x86)} 'Microsoft\Edge\Application\msedge.exe'
$element = [System.Windows.Automation.AutomationElement]
$scope = [System.Windows.Automation.TreeScope]
$all = [System.Windows.Automation.Condition]::TrueCondition
$buttons = [System.Windows.Automation.PropertyCondition]::new(
    $element::ControlTypeProperty,[System.Windows.Automation.ControlType]::Button)
$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
$address = [System.Windows.Automation.PropertyCondition]::new($element::AutomationIdProperty,'view_1017')
function Open-ExtensionManager {
    # Reuse an existing manager tab, including when it is in the background.
    # Selecting a tab never authorizes a reload. The address and card checks
    # below run again against the selected page.
    $tabId = [System.Windows.Automation.PropertyCondition]::new($element::AutomationIdProperty,'view_24')
    foreach ($window in $element::RootElement.FindAll($scope::Children,$all)) {
        if ($window.Current.Name -notmatch 'Microsoft\W+Edge$' -or
            (Get-Process -Id $window.Current.ProcessId -ErrorAction SilentlyContinue).Path -ne $edge) {continue}
        foreach ($candidate in $window.FindAll($scope::Descendants,$tabId)) {
            if ($candidate.Current.Name -notmatch '^Extensions( - Memory usage - .*)?$' -or
                $candidate.Current.ControlType -ne [System.Windows.Automation.ControlType]::TabItem) {continue}
            $candidate.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select()
            return
        }
    }
    # Edge drops internal URLs on its command line. Use only browser chrome
    # in a fresh window so a background upload or user draft stays untouched.
    $before = @($element::RootElement.FindAll($scope::Children, $all) | ForEach-Object { $_.Current.NativeWindowHandle })
    Start-Process -FilePath $edge -ArgumentList '--new-window','about:blank' -WindowStyle Hidden
    $toolbar = [System.Windows.Automation.PropertyCondition]::new($element::AutomationIdProperty,'view_1010')
    $manage = [System.Windows.Automation.PropertyCondition]::new($element::AutomationIdProperty,'view_42')
    for ($n=0; $n -lt 15; $n++) {
        Start-Sleep -Milliseconds 400
        $fresh = @($element::RootElement.FindAll($scope::Children,$all) | Where-Object {
            $_.Current.NativeWindowHandle -notin $before -and
            $_.Current.Name -match '^(New tab|about:blank|Blank page) - .*Microsoft\W+Edge$' -and
            (Get-Process -Id $_.Current.ProcessId -ErrorAction SilentlyContinue).Path -eq $edge
        })
        if ($fresh.Count -ne 1) {continue}
        $tab = $fresh[0]
        $control = $tab.FindFirst($scope::Descendants,$toolbar)
        if (!$control -or $control.Current.Name -ne 'Extensions') {continue}
        # The toolbar is exposed before Edge finishes enabling its menu.
        if ($n -lt 3 -or !$control.Current.IsEnabled) {continue}
        $pattern = $null
        if ($control.TryGetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern,[ref]$pattern)) {
            try {$pattern.Expand()} catch [System.Runtime.InteropServices.COMException] {
                # Some builds report E_FAIL even when the popup appears.
                # Only a confirmed Manage extensions control can proceed.
            }
        } elseif ($control.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern,[ref]$pattern)) {
            $pattern.Invoke()
        } else {
            throw 'No supported Edge Extensions menu action.'
        }
        for ($j=0; $j -lt 12; $j++) {
            Start-Sleep -Milliseconds 250
            $item = $tab.FindFirst($scope::Descendants,$manage)
            if ($item -and $item.Current.Name -eq 'Manage extensions') {
                $item.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
                return
            }
        }
        throw 'Edge Manage extensions command unavailable.'
    }
    throw 'A fresh Edge manager window could not be confirmed.'
}
for ($attempt=0; $attempt -lt 10; $attempt++) {
    if ($attempt) {Start-Sleep -Milliseconds 900}
    $matchesFound = @()
    $manager = $false
    foreach ($window in $element::RootElement.FindAll($scope::Children, $all)) {
        if ($window.Current.Name -notmatch '^Extensions.*Microsoft\W+Edge' -or
            (Get-Process -Id $window.Current.ProcessId -ErrorAction SilentlyContinue).Path -ne $edge) {continue}
        $bar = $window.FindFirst($scope::Descendants,$address)
        if (!$bar -or $bar.Current.Name -ne 'Address and search bar' -or
            $bar.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value -notmatch '^edge://extensions/?(\?.*)?$') {continue}
        $document = $window.FindFirst($scope::Descendants,[System.Windows.Automation.PropertyCondition]::new(
            $element::ControlTypeProperty,[System.Windows.Automation.ControlType]::Document))
        if (!$document -or $document.Current.Name -ne 'Extensions') {continue}
        $manager = $true
        foreach ($button in $document.FindAll($scope::Descendants,$buttons)) {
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
        $reload = $matchesFound[0].GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
        if ($CheckOnly) {Write-Output "Confirmed Sports Cave Companion $Version"; exit 0}
        $reload.Invoke()
        exit 0
    }
    if ($matchesFound.Count -gt 1) {break}
    if (!$manager -and !$attempt) {
        Open-ExtensionManager
    }
}
throw 'A unique Sports Cave Companion reload control could not be confirmed.'
