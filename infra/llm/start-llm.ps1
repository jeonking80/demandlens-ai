# 로컬 LLM 서버를 현재 창에서 실행한다. 끝내려면 Ctrl+C를 누른다.
#   router   Qwen3-4B, CPU 전용, 포트 8080
#   coder14b Qwen2.5-Coder-14B, GPU, 포트 8081
#   coder7b  Qwen2.5-Coder-7B, GPU, 포트 8081 (14B와 동시에 띄울 수 없음)
# 예: $env:LOCAL_LLM_HOME = '<로컬 LLM 폴더>'; .\infra\llm\start-llm.ps1 -Profile coder14b -Ctx 8192

param(
    [Parameter(Mandatory)][ValidateSet('router', 'coder14b', 'coder7b')][string]$Profile,
    [Parameter(Mandatory)][ValidateRange(512, 131072)][int]$Ctx
)

$ErrorActionPreference = 'Stop'

$profiles = @{
    router   = @{ Model = 'Qwen/Qwen3-4B-GGUF:Q4_K_M'; Port = 8080; Extra = @('--device', 'none', '-ngl', '0', '-t', '8', '--reasoning', 'off') }
    coder14b = @{ Model = 'Qwen/Qwen2.5-Coder-14B-Instruct-GGUF:Q4_K_M'; Port = 8081; Extra = @('-ngl', '99', '--cache-type-k', 'q8_0', '--cache-type-v', 'q8_0') }
    coder7b  = @{ Model = 'Qwen/Qwen2.5-Coder-7B-Instruct-GGUF:Q4_K_M'; Port = 8081; Extra = @('-ngl', '99') }
}
$p = $profiles[$Profile]

if (-not $env:LOCAL_LLM_HOME) {
    throw 'LOCAL_LLM_HOME 환경변수가 없습니다. 로컬 LLM 폴더 경로를 지정하세요.'
}
$server = Join-Path $env:LOCAL_LLM_HOME 'llama.cpp\llama-server.exe'
if (-not (Test-Path -LiteralPath $server)) {
    throw "llama-server.exe를 찾을 수 없습니다: $server"
}

# 이미 떠 있는 서버는 종료하지 않는다.
$listener = Get-NetTCPConnection -State Listen -LocalPort $p.Port -ErrorAction SilentlyContinue | Select-Object -First 1
if ($listener) {
    throw "포트 $($p.Port)을 다른 프로세스(PID $($listener.OwningProcess))가 쓰고 있습니다. 직접 종료한 뒤 다시 실행하세요."
}

# --offline: 모델 저장소에 접속하거나 모델 폴더를 바꾸지 않는다.
$env:LLAMA_CACHE = Join-Path $env:LOCAL_LLM_HOME 'models'
& $server -hf $p.Model --offline -c $Ctx --parallel 1 --metrics --host 127.0.0.1 --port $p.Port @($p.Extra)
exit $LASTEXITCODE
