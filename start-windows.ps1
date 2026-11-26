$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$launchArguments = @($args)
$runtime = Join-Path $root '.runtime\windows-x64'
$localPython = Join-Path $runtime 'python.exe'
$runtimeReady = Join-Path $runtime '.ready'
$pythonUrl = 'https://github.com/astral-sh/python-build-standalone/releases/download/20261124/cpython-3.12.16%2B20261124-x86_64-pc-windows-msvc-install_only_stripped.tar.gz'
$pythonSha256 = '96694b50dcfde13d56e40346ddaa552a9cd650290e9b933cecf83c1d82226960'
Add-Type -AssemblyName System.Windows.Forms

function Show-Error([string]$Message) {
    [void][Windows.Forms.MessageBox]::Show($Message, 'Penless Chart', 'OK', 'Error')
}

function Confirm-Download {
    $message = '此电脑缺少适用的 Python 3.12。是否联网下载约 21 MB 的便携运行环境？它只解压到当前文件夹。'
    return [Windows.Forms.MessageBox]::Show($message, 'Penless Chart', 'YesNo', 'Question') -eq 'Yes'
}

function Read-PythonPath([string]$Command, [string[]]$Arguments) {
    if (-not $Command -or -not (Test-Path -LiteralPath $Command -PathType Leaf)) { return }
    if ($Command.StartsWith((Join-Path $env:LOCALAPPDATA 'Microsoft\WindowsApps\'), [StringComparison]::OrdinalIgnoreCase)) {
        return
    }
    try {
        $code = "import ensurepip,sys,sysconfig,venv; print(sys.executable) if sys.version_info[:2] == (3,12) and sysconfig.get_platform() == 'win-amd64' else sys.exit(1)"
        $lines = @(& $Command @Arguments -I -c $code 2>$null)
        if ($LASTEXITCODE -eq 0 -and $lines.Count -eq 1 -and (Test-Path -LiteralPath $lines[0])) {
            return $lines[0]
        }
    } catch {
        return
    }
}

function Find-PortablePython {
    if (Test-Path -LiteralPath $runtimeReady -PathType Leaf) {
        Read-PythonPath $localPython @()
    }
}

function Find-Python {
    $portable = Find-PortablePython
    if ($portable) { return $portable }
    $launcher = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    $onPath = Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    $candidates = @(
        @{path=$launcher.Source; options=@('-3.12')},
        @{path=(Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'); options=@()},
        @{path=$onPath.Source; options=@()}
    )
    foreach ($item in $candidates) {
        $path = Read-PythonPath $item.path $item.options
        if ($path) { return $path }
    }
}

function Install-Python {
    $baseDir = Split-Path -Parent $runtime
    [void][IO.Directory]::CreateDirectory($baseDir)
    try {
        $lock = [IO.File]::Open((Join-Path $baseDir '.install-lock'), 'OpenOrCreate', 'ReadWrite', 'None')
    } catch [IO.IOException] {
        Show-Error '另一个窗口正在准备 Python。请等它完成后再打开。'
        return $false
    }
    $stage = $null
    try {
        if (Find-PortablePython) { return $true }
        $stage = Join-Path $baseDir ('.download-' + [Guid]::NewGuid().ToString('N'))
        [void][IO.Directory]::CreateDirectory($stage)
        $archive = Join-Path $stage 'python.tar.gz'
        Write-Host 'Downloading portable Python, then opening Penless Chart...'
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        $ProgressPreference = 'SilentlyContinue'
        Invoke-WebRequest -UseBasicParsing -Uri $pythonUrl -OutFile $archive -TimeoutSec 300
        $hash = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash
        if ($hash -ne $pythonSha256) { throw 'Python archive checksum did not match.' }
        if (Test-Path -LiteralPath $runtime) {
            Remove-Item -LiteralPath $runtime -Recurse -Force
        }
        [void][IO.Directory]::CreateDirectory($runtime)
        & (Join-Path $env:SystemRoot 'System32\tar.exe') -xzf $archive -C $runtime --strip-components 1
        if ($LASTEXITCODE -ne 0) { throw 'Could not extract Python.' }
        if (-not (Read-PythonPath $localPython @())) { throw 'The downloaded Python could not start.' }
        [IO.File]::WriteAllText($runtimeReady, '3.12.16')
        return $true
    } finally {
        $lock.Dispose()
        if ($stage -and (Test-Path -LiteralPath $stage)) {
            Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}

try {
    if ($env:PROCESSOR_ARCHITECTURE -notin ('AMD64','ARM64') -and $env:PROCESSOR_ARCHITEW6432 -notin ('AMD64','ARM64')) {
        Show-Error '此版本需要能运行 x64 应用的 64 位 Windows。'
        exit 1
    }
    if (-not (Test-Path (Join-Path $root 'wheelhouse\windows-x64')) -or -not (Test-Path (Join-Path $root 'wheelhouse\common'))) {
        Show-Error '请完整解压发布页的离线 ZIP，再打开启动脚本。'
        exit 1
    }
    $python = Find-Python
    if (-not $python) {
        if (-not (Confirm-Download)) { exit 0 }
        if (-not (Install-Python)) { exit 0 }
        $python = $localPython
    }
    & $python -I (Join-Path $root 'launch.py') @launchArguments
    exit $LASTEXITCODE
} catch {
    Write-Host $_.Exception.Message
    Show-Error '准备工作台失败。请检查网络、磁盘空间和此文件夹的写入权限，再重试。'
    exit 1
}
