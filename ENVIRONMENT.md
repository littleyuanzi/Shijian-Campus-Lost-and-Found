# 环境配置与模型下载

[返回项目首页](README.md)

以下命令在 Windows PowerShell 中运行。先将仓库解压或克隆到本地，在含 `app.py` 的项目根目录打开终端。建议使用 64 位 Python 3.12，预留约 12 GB 或更多可用空间。四个图文模型文件合计约 3.83 GB，千问量化模型约 1.93 GB，安装依赖和下载缓存还会占用额外空间。

## 1. 安装 Python 依赖

```powershell
py -3.12 -m venv .venv-ml
.\.venv-ml\Scripts\python.exe -m pip install --upgrade pip
.\.venv-ml\Scripts\python.exe -m pip install -r requirements.txt
.\.venv-ml\Scripts\python.exe -m pip install cn-clip==1.6.0 --no-deps
```

本项目使用 `cn-clip` 官方包读取 `.pt` 权重。它声明的 `lmdb==1.3.0` 在 Windows Python 3.12 上可能无法构建。此处单独安装 `cn-clip`，推理所需的 torch、torchvision、timm、six 等由 [requirements.txt](requirements.txt) 及其依赖提供。此方案不涉及 LMDB 训练数据集。

## 2. 下载初排模型

使用随 Python 环境安装的 ModelScope 命令行工具。四条命令可以分别执行，只下载项目读取的权重与配置。若网络中断，可单独重试对应命令。

```powershell
$ms = ".\.venv-ml\Scripts\modelscope.exe"
& $ms download AI-ModelScope/chinese-clip-vit-base-patch16 clip_cn_vit-b-16.pt --local-dir .\data\model_cache
& $ms download BAAI/bge-m3 config.json config_sentence_transformers.json modules.json 1_Pooling/config.json pytorch_model.bin sentence_bert_config.json sentencepiece.bpe.model special_tokens_map.json tokenizer.json tokenizer_config.json --local-dir .\data\models\bge-m3
& $ms download facebook/dinov2-small config.json model.safetensors preprocessor_config.json --local-dir .\data\models\dinov2-small
& $ms download IDEA-Research/grounding-dino-tiny config.json model.safetensors preprocessor_config.json special_tokens_map.json tokenizer.json tokenizer_config.json vocab.txt --local-dir .\data\models\grounding-dino-tiny
```

| 下载来源 | 关键文件 |
| --- | --- |
| [Chinese-CLIP ViT-B/16](https://www.modelscope.cn/models/AI-ModelScope/chinese-clip-vit-base-patch16) | `data/model_cache/clip_cn_vit-b-16.pt` |
| [BGE-M3](https://www.modelscope.cn/models/BAAI/bge-m3) | `data/models/bge-m3/pytorch_model.bin` 和 `1_Pooling/config.json` |
| [DINOv2 Small](https://www.modelscope.cn/models/facebook/dinov2-small) | `data/models/dinov2-small/model.safetensors` |
| [Grounding DINO Tiny](https://www.modelscope.cn/models/IDEA-Research/grounding-dino-tiny) | `data/models/grounding-dino-tiny/model.safetensors` 及分词器配置 |

下载后保留目录层级。DINOv2 与 Grounding DINO 只读取本地目录。权重可在没有 CUDA 的电脑上使用 CPU 加载。模型的使用和分发请遵守对应发布方的条款。

## 3. 准备千问

安装 [Ollama](https://ollama.com/download/windows)，启动 Ollama 后在新终端执行下列命令。

```powershell
ollama pull qwen3-vl:2b-instruct-q4_K_M
ollama list
```

确认列表中有同名模型。启动脚本和 Python 服务会优先连接正在运行的 `http://127.0.0.1:11434`。如果安装目录不同，直接提前启动 Ollama 即可。命令行方式可在独立窗口运行 `ollama serve` 并保持该窗口开启。服务已经运行时无需再开一个实例。

如果使用原开发机的便携版安装路径 `D:\AI_shixun_tools\ollama\ollama.exe`，启动脚本在本机服务不可用时可自动启动它，模型目录为 `data/models/ollama`。请在实际运行的服务上拉取模型，避免下载到另一份模型目录。

## 4. 启动与核对

双击 [start_demo.cmd](start_demo.cmd)，或在项目根目录执行以下命令。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start_demo.ps1
```

1. 打开 `http://127.0.0.1:8501`。初次加载可能较慢，点「刷新模型状态」，分别查看 Chinese-CLIP、BGE-M3、DINOv2、Grounding DINO 和千问状态。
2. 也可在电脑访问 `http://127.0.0.1:8765/api/health`。`ok` 表示服务可访问，完整模型状态以 `models` 各字段为准。
3. 空库首次启动会生成 10 组本地样例。电脑端进入「智能匹配」，选择一条寻物记录并查找候选。复核完成前显示初排。
4. 手机端只列出用户发布的记录，首次使用时可能为空。连接方式见 [MOBILE_APP.md](MOBILE_APP.md)。

只想核对电脑端的基本流程时，可在独立终端使用下列轻量模式。它使用内置的简单图像和文字特征，不启动共享服务或千问复核，不能用于复现预训练模型的分数。

```powershell
py -3.12 -m venv .venv-preview
.\.venv-preview\Scripts\python.exe -m pip install streamlit==1.67.0 numpy==2.5.5 Pillow==13.0.0
.\.venv-preview\Scripts\python.exe -m streamlit run app.py
```

## 常见问题

- **启动失败**　检查 `.venv-ml\Scripts\python.exe` 是否存在，确认端口没有被另一个项目副本占用。查看 `data/desktop.err.log` 和 `data/mobile.err.log`。
- **主体检测显示中心裁切**　先核对 Grounding DINO 的目录和配置。模型正常但没有检测到合适目标时，也会采用中心裁切。
- **千问未就绪**　检查 `ollama list` 与 `/api/health` 返回的模型名称和服务状态。复核不可用时，可以先查看初排分。
- **本地数据**　数据库位于 `data/lost_found.sqlite3`，照片位于 `data/uploads/`。备份时一起保留，提交源码时不要包含这些文件。
