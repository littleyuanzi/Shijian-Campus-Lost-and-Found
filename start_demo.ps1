param([switch]$NoBrowser, [switch]$Restart)

$ErrorActionPreference = "Stop"
$projectRoot = $PSScriptRoot
$pythonPath = Join-Path $projectRoot ".venv-ml\Scripts\python.exe"
$demoUrl = "http://127.0.0.1:8501"
$mobileUrl = "http://127.0.0.1:8765"
$ollamaPath = "D:\AI_shixun_tools\ollama\ollama.exe"
$ollamaModelDirectory = Join-Path $projectRoot "data\models\ollama"
$ollamaOutLog = Join-Path $projectRoot "data\ollama-server.out.log"
$ollamaErrorLog = Join-Path $projectRoot "data\ollama-server.err.log"

function Test-Service([string]$url) {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 2
        return $response.StatusCode -eq 200
    } catch {
        return $false
    }
}

function Start-ProjectService(
    [string]$name, [string]$healthUrl, [string[]]$arguments, [string]$commandMarker
) {
    $pidFile = Join-Path $projectRoot "data\${name}.pid"
    if ($Restart -and (Test-Path -LiteralPath $pidFile)) {
        $servicePid = [int](Get-Content -LiteralPath $pidFile)
        $process = Get-CimInstance Win32_Process -Filter "ProcessId = $servicePid" -ErrorAction SilentlyContinue
        if ($process -and $process.ExecutablePath -eq $pythonPath -and $process.CommandLine.Contains($commandMarker)) {
            Get-CimInstance Win32_Process -Filter "ParentProcessId = $servicePid" |
                Where-Object { $_.CommandLine -and $_.CommandLine.Contains($commandMarker) } |
                ForEach-Object { Stop-Process -Id $_.ProcessId -ErrorAction SilentlyContinue }
            Stop-Process -Id $servicePid -ErrorAction SilentlyContinue
        }
    }
    if (Test-Service $healthUrl) { return }
    $logs = Join-Path $projectRoot "data"
    $process = Start-Process -FilePath $pythonPath -ArgumentList $arguments -WorkingDirectory $projectRoot `
        -RedirectStandardOutput (Join-Path $logs "${name}.out.log") `
        -RedirectStandardError (Join-Path $logs "${name}.err.log") -WindowStyle Hidden -PassThru
    $process.Id | Set-Content -LiteralPath $pidFile
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        if (Test-Service $healthUrl) { return }
        $process.Refresh()
        if ($process.HasExited) { break }
        Start-Sleep -Milliseconds 500
    }
    throw "$name failed to start. See data\${name}.err.log."
}

if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw "Project Python environment not found. See ENVIRONMENT.md."
}

New-Item -ItemType Directory -Path $ollamaModelDirectory -Force | Out-Null
if (Test-Path -LiteralPath $ollamaPath) {
    if (-not (Test-Service "http://127.0.0.1:11434/api/version")) {
        $ollamaEnvironment = @{
            OLLAMA_HOST = "127.0.0.1:11434"
            OLLAMA_MODELS = (Resolve-Path -LiteralPath $ollamaModelDirectory).Path
            OLLAMA_NUM_PARALLEL = "1"
            OLLAMA_MAX_QUEUE = "8"
        }
        $previousOllamaHost = $env:OLLAMA_HOST
        $previousOllamaModels = $env:OLLAMA_MODELS
        $previousOllamaParallel = $env:OLLAMA_NUM_PARALLEL
        $previousOllamaQueue = $env:OLLAMA_MAX_QUEUE
        $env:OLLAMA_HOST = $ollamaEnvironment.OLLAMA_HOST
        $env:OLLAMA_MODELS = $ollamaEnvironment.OLLAMA_MODELS
        $env:OLLAMA_NUM_PARALLEL = $ollamaEnvironment.OLLAMA_NUM_PARALLEL
        $env:OLLAMA_MAX_QUEUE = $ollamaEnvironment.OLLAMA_MAX_QUEUE
        $process = Start-Process -FilePath $ollamaPath -ArgumentList @("serve") -WorkingDirectory (Split-Path -Parent $ollamaPath) -RedirectStandardOutput $ollamaOutLog -RedirectStandardError $ollamaErrorLog -WindowStyle Hidden -PassThru
        $env:OLLAMA_HOST = $previousOllamaHost
        $env:OLLAMA_MODELS = $previousOllamaModels
        $env:OLLAMA_NUM_PARALLEL = $previousOllamaParallel
        $env:OLLAMA_MAX_QUEUE = $previousOllamaQueue
        for ($attempt = 0; $attempt -lt 20; $attempt++) {
            if (Test-Service "http://127.0.0.1:11434/api/version") { break }
            $process.Refresh()
            if ($process.HasExited) { break }
            Start-Sleep -Milliseconds 500
        }
    }
    $env:OLLAMA_HOST = "127.0.0.1:11434"
    $env:OLLAMA_MODELS = (Resolve-Path -LiteralPath $ollamaModelDirectory).Path
}

Start-ProjectService "mobile" "$mobileUrl/api/health" @("mobile_server.py") "mobile_server.py"
$env:SHIJIAN_SHARED_SERVICE = "1"
Start-ProjectService "desktop" "$demoUrl/_stcore/health" @("-m", "streamlit", "run", "app.py") "streamlit run app.py"

Write-Host "Desktop: $demoUrl"
$addresses = [System.Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces() |
    Where-Object {
        $_.OperationalStatus -eq "Up" -and $_.NetworkInterfaceType -in @("Wireless80211", "Ethernet") -and
        $_.GetIPProperties().GatewayAddresses.Count -gt 0
    } |
    ForEach-Object {
        $adapter = $_
        $_.GetIPProperties().UnicastAddresses |
            Where-Object { $_.Address.AddressFamily -eq "InterNetwork" -and $_.Address -notlike "169.254.*" } |
            ForEach-Object { "Mobile ($($adapter.Name)): http://$($_.Address):8765" }
    }
if ($addresses) { $addresses | ForEach-Object { Write-Host $_ } }
else { Write-Host "Mobile: connect the computer to the same Wi-Fi as the phone." }
if (-not $NoBrowser) { Start-Process $demoUrl }
