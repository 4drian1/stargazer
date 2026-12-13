param([Parameter(Mandatory=$true)][string]$Report)
$ErrorActionPreference = 'Stop'
$reportPath = (Resolve-Path -LiteralPath $Report).Path
$plan = Get-Content -LiteralPath (Join-Path $reportPath 'cleanup_plan.json') -Raw | ConvertFrom-Json
$delivery = Get-Content -LiteralPath (Join-Path $reportPath 'delivery.json') -Raw | ConvertFrom-Json
if (-not $plan.ok -or -not $delivery.ok) { throw '验收或清理计划未通过' }
$release = (Resolve-Path -LiteralPath $plan.release).Path
if ([IO.Path]::GetDirectoryName($release) -ne 'D:\stargazer\output') { throw '交付目录不在指定范围' }
if ((Get-FileHash -LiteralPath $delivery.exe -Algorithm SHA256).Hash.ToLowerInvariant() -ne $delivery.exe_sha256) { throw '交付文件校验失败' }
$roots = @('D:\stargazer\output', 'D:\stargazer\stagazer_r\full_edition\_tmp', 'D:\stargazer\stagazer_r\full_edition_tmp')
$targets = @($plan.targets | ForEach-Object { (Resolve-Path -LiteralPath $_).Path })
foreach ($target in $targets) {
    $parent = [IO.Path]::GetDirectoryName($target)
    $name = [IO.Path]::GetFileName($target)
    if ($target -eq $release -or $parent -notin $roots) { throw "目标越界：$target" }
    if ($parent -eq $roots[0]) {
        if ($name -notmatch '^stargazer_full_trial(?:_\d{8}(?:_r\d+)?)?$') { throw "不是旧测试包：$target" }
    } elseif ($name -notlike 'desktop_trial_build*') { throw "不是打包目录：$target" }
    if ((Get-Item -LiteralPath $target).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "目标为链接：$target" }
    $link = Get-ChildItem -LiteralPath $target -Recurse -Force -Attributes ReparsePoint | Select-Object -First 1
    if ($link) { throw "目录内存在链接：$($link.FullName)" }
}
$processes = Get-CimInstance Win32_Process -Filter "Name = 'StargazerFullTest.exe' OR Name = 'python.exe'"
foreach ($process in $processes) {
    $command = if ($process.CommandLine) { $process.CommandLine.Replace('/', '\') } else { '' }
    foreach ($target in $targets) {
        $prefix = $target + '\'
        if (($process.ExecutablePath -and $process.ExecutablePath.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) -or
            ($command.IndexOf($prefix, [StringComparison]::OrdinalIgnoreCase) -ge 0)) {
            throw "旧包仍在运行，暂不删除：PID $($process.ProcessId)"
        }
    }
}
$freeBefore = (Get-PSDrive -Name D).Free
foreach ($target in $targets) {
    Remove-Item -LiteralPath $target -Recurse -Force
    Write-Output "已清理：$target"
}
$remaining = @(Get-ChildItem -LiteralPath $roots[0] -Directory | Where-Object { $_.Name -match '^stargazer_full_trial(?:_\d{8}(?:_r\d+)?)?$' })
if ($remaining.Count -ne 1 -or $remaining[0].FullName -ne $release) { throw '测试包保留数量校验失败' }
if ((Get-FileHash -LiteralPath $delivery.exe -Algorithm SHA256).Hash.ToLowerInvariant() -ne $delivery.exe_sha256) { throw '清理后交付文件校验失败' }
$freeAfter = (Get-PSDrive -Name D).Free
$result = [ordered]@{ok=$true;release=$release;removed_directories=$targets.Count;removed_logical_bytes=$plan.bytes_to_remove;
    free_before=$freeBefore;free_after=$freeAfter;reclaimed_bytes=($freeAfter-$freeBefore);
    archive=$plan.archive;records_verified=$plan.records_verified;exe_sha256=$delivery.exe_sha256}
$result | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $reportPath 'cleanup_result.json') -Encoding utf8
$result | ConvertTo-Json -Depth 5
