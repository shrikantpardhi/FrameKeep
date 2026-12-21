# One-click GPU setup for FrameKeep on Windows (RTX 5060 8GB + Python 3.12 via uv)
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

Write-Host "=== FrameKeep GPU Environment Setup ===" -ForegroundColor Cyan

# 1. Create Python 3.12 virtual environment using uv
uv venv --python 3.12 .venv
$py = ".\.venv\Scripts\python.exe"

# 2. Install PyTorch with CUDA 12.8 for RTX 5060 (Blackwell sm_120)
uv pip install --python $py torch torchvision --index-url https://download.pytorch.org/whl/cu128

# 3. Install core & AI packages
uv pip install --python $py -r requirements.txt
uv pip install --python $py insightface onnxruntime-gpu reverse_geocoder watchfiles faster-whisper scenedetect

# 4. Pull the 8GB-friendly Ollama Vision model
if (Get-Command ollama -ErrorAction SilentlyContinue) {
    Write-Host "Pulling qwen2.5vl:3b for fast 8GB VRAM vision tagging..." -ForegroundColor Green
    ollama pull qwen2.5vl:3b
}

Write-Host "`nSetup complete! Launch with: .\.venv\Scripts\python.exe run.py" -ForegroundColor Green
