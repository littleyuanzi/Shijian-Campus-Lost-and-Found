# Environment

The project environment is `.venv-ml`, created with Python 3.12.10. Install the pinned dependencies with:

```powershell
py -3.12 -m venv .venv-ml
.\.venv-ml\Scripts\python.exe -m pip install --upgrade pip
.\.venv-ml\Scripts\python.exe -m pip install -r requirements.txt
.\.venv-ml\Scripts\python.exe -m pip install cn-clip==1.6.0 --no-deps
powershell -ExecutionPolicy Bypass -File .\start_demo.ps1
```

The validated environment uses CPU-only PyTorch. Core imports for PyTorch, Streamlit, Transformers, Sentence Transformers, OpenCV, scikit-learn, pandas, and the Transformers Chinese-CLIP classes succeeded.

CUDA is not enabled in this environment. The machine has an NVIDIA GeForce RTX 3060 with 6 GB of VRAM. The CUDA-enabled PyTorch wheel download stalled, so GPU inference still needs a separate CUDA installation and verification.

Configured model repositories:

- `OFA-Sys/chinese-clip-vit-base-patch16`
- `BAAI/bge-m3`

The local demo address is `http://127.0.0.1:8501`, also saved in `demo.url`. Double-click `start_demo.cmd` to start Streamlit and the shared matching service. The shared service loads local checkpoints at startup. Chinese-CLIP is in `data/model_cache`, BGE-M3 is in `data/models/bge-m3`, DINOv2 is in `data/models/dinov2-small`, and Grounding DINO is in `data/models/grounding-dino-tiny`. See [mobile and desktop instructions](MOBILE_APP.md).

Qwen is served by the official Ollama Windows runtime at `D:\AI_shixun_tools\ollama\ollama.exe`. The project model directory is `data/models/ollama`. The installed model is `qwen3-vl:2b-instruct-q4_K_M`, with Q4_K_M quantization and vision capability. The application uses Ollama at `127.0.0.1:11434`. The startup script starts Ollama before the shared Python service when the port is unavailable.

The Chinese-CLIP checkpoint `clip_cn_vit-b-16.pt` is cached under `data/model_cache`. Its official `.pt` format is loaded with the official `cn-clip` package. Install it with `pip install cn-clip==1.6.0 --no-deps`. The package's pinned optional `lmdb==1.3.0` source build is incompatible with this Python 3.12 Windows environment, but LMDB is not used for inference. Six and timm are pinned in `requirements.txt`.

BGE-M3 is cached under `data/models/bge-m3`, downloaded from ModelScope's `BAAI/bge-m3` repository. The main checkpoint is approximately 2.27 GB. ModelScope SDK is pinned in `requirements.txt` for repeat downloads.

Both models loaded and produced embeddings locally on CPU on 2026-11-25. Chinese-CLIP returned 512-dimensional image features and BGE-M3 returned 1024-dimensional text features. An end-to-end sample match ranked the known pair first with image similarity 0.985, text similarity 1.000, and fused score 0.991. These are results for the generated demo pair, not an evaluation on real campus objects.

The installed PyTorch package is CPU-only, so CUDA inference is not enabled. `pip check` reports cn-clip's optional pinned LMDB dependency as missing, which does not affect the verified inference path.
