$ErrorActionPreference = 'Stop'
$aiDir = Join-Path $PSScriptRoot '..\treaty-ai'
New-Item -ItemType Directory -Force $aiDir | Out-Null

function Get-VerifiedFile($url, $name, $sha256) {
    $target = Join-Path $aiDir $name
    if (Test-Path $target) {
        if ((Get-FileHash $target -Algorithm SHA256).Hash -eq $sha256) { return }
        throw "Unexpected existing file: $target. Move it before installing."
    }
    $part = "$target.part"
    curl.exe --fail --location --retry 2 --output $part $url
    if ($LASTEXITCODE -or (Get-FileHash $part -Algorithm SHA256).Hash -ne $sha256) {
        throw "Download or checksum failed: $name"
    }
    Move-Item $part $target
}

Get-VerifiedFile 'https://github.com/ggml-org/llama.cpp/releases/download/b13468/llama-b13468-bin-win-vulkan-x64.zip' 'llama.zip' 'c735ad82548d49a98ea5f43cc486fba2e73c4e9077bf6bb7db9234c6c4cd50d3'
Get-VerifiedFile 'https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/a06e946bb6b655725eafa393f4a9745d460374c9/Qwen3-4B-Instruct-2507-Q4_K_M.gguf?download=true' 'qwen.gguf' '3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597'
if (!(Test-Path "$aiDir\llama-server.exe")) {
    tar -xf "$aiDir\llama.zip" -C $aiDir
    if ($LASTEXITCODE) { throw 'Cannot extract llama.cpp' }
}
& "$aiDir\llama-server.exe" --list-devices
if ($LASTEXITCODE) { throw 'Check Vulkan support and GPU drivers' }
New-Item -ItemType File -Force "$aiDir\qwen.ready" | Out-Null
Write-Host 'Qwen3 4B is ready. Start Treaty with start-local.ps1.'
