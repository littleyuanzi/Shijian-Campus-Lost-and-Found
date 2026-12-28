from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import subprocess
import threading
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

import database
import matching


OLLAMA_URL = "http://127.0.0.1:11434"
MODEL_TAG = os.environ.get("SHIJIAN_QWEN_MODEL", "qwen3-vl:2b-instruct-q4_K_M")
PROMPT_VERSION = "shijian-qwen3vl-v1"
PREPROCESS_VERSION = "rgb-exif-thumb768-jpeg90-v1"
REQUEST_TIMEOUT_SECONDS = 240
GRADE_POINTS = {"高": 10, "中": 6, "低": 3}
MODEL_BINARY = Path(os.environ.get("SHIJIAN_OLLAMA_EXE", r"D:\AI_shixun_tools\ollama\ollama.exe"))
_STATUS_LOCK = threading.Lock()
_STATUS_CACHE: dict[str, Any] | None = None
_STATUS_CACHE_TIME = 0.0


EXTRACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "color": {"type": "string"},
        "distinctive": {"type": "string"},
        "description": {"type": "string"},
        "brand": {"type": "string"},
        "model": {"type": "string"},
        "shape": {"type": "string"},
        "material": {"type": "string"},
        "accessories": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
        "image_type": {"type": "string", "enum": ["实物照片", "商品图片", "无法判断"]},
        "unknowns": {"type": "array", "items": {"type": "string"}, "maxItems": 4},
    },
    "required": [
        "title", "color", "distinctive", "description", "brand", "model",
        "shape", "material", "accessories", "image_type", "unknowns",
    ],
    "additionalProperties": False,
}

REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "grade": {"type": "string", "enum": ["高", "中", "低"]},
        "agreements": {"type": "array", "items": {"type": "string"}, "maxItems": 4},
        "conflicts": {"type": "array", "items": {"type": "string"}, "maxItems": 4},
        "unknowns": {"type": "array", "items": {"type": "string"}, "maxItems": 4},
        "summary": {"type": "string"},
    },
    "required": ["grade", "agreements", "conflicts", "unknowns", "summary"],
    "additionalProperties": False,
}

EXTRACTION_PROMPT = """根据这张照片登记物品特征，使用简体中文，保持简短。只描述能看到的物品，不猜所有者，不读取证件上的文字。看不清的字段填空字符串，只列最多3条无法判断项。物品名称、主要颜色、显著细节、外观描述、品牌型号需区分填写。输出必须符合指定 JSON Schema。"""

REVIEW_PROMPT = """你正在独立复核一对校园失物记录。以下信息按“失主遗失记录”和“拾获者记录”提供。只依据这两条记录中给出的原始照片及已填写事实。先比较可见的主体、形状、结构、颜色、品牌标识、保护壳、配件和个体痕迹，再考虑描述、地点、校区与时间是否相容。区分商品图片只能说明款式、不能证明同一件实物的情况。光照、角度、背景、遮挡和可拆配件可能造成外观差异。没有看到的细节填写 unknowns，不能把缺失信息写成冲突。只有明确可核验的矛盾才写 conflicts。不得声称已确认物品归属，不得编造证据。每条结论用简短中文说明依据。

档位标准：
高：照片或记录中至少有两项可区分个体的具体细节相互吻合，且没有明确的关键矛盾。
中：品类、款式或主要外观基本相容，但相同款式不足以证明是同一件，或个体细节受遮挡、缺图、宣传图等限制。
低：双方在可核验的物品类别、固定结构、颜色或明确个体特征上存在关键矛盾。信息不足本身不能判低。

分数由程序确定，不要输出分值。按 JSON Schema 输出 grade、agreements、conflicts、unknowns 和 summary。"""


def _post_json(path: str, payload: dict[str, Any], timeout: int = 5) -> dict[str, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        f"{OLLAMA_URL}{path}",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read())


def _get_json(path: str, timeout: int = 3) -> dict[str, Any]:
    request = urllib.request.Request(f"{OLLAMA_URL}{path}")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read())


def _normalized_image(image_bytes: bytes) -> tuple[bytes, str]:
    with Image.open(io.BytesIO(image_bytes)) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
    image.thumbnail((768, 768), Image.Resampling.LANCZOS)
    output = io.BytesIO()
    image.save(output, format="JPEG", quality=90, optimize=True)
    normalized = output.getvalue()
    return normalized, hashlib.sha256(normalized).hexdigest()


def _safe_text(value: Any, maximum: int = 220) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip()[:maximum]


def _string_list(value: Any, maximum_items: int = 8) -> list[str]:
    if not isinstance(value, list):
        return []
    return [text for item in value if (text := _safe_text(item, 180))][:maximum_items]


def _validated_extraction(value: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": _safe_text(value.get("title"), 80),
        "color": _safe_text(value.get("color"), 60),
        "distinctive": _safe_text(value.get("distinctive"), 120),
        "description": _safe_text(value.get("description"), 240),
        "brand": _safe_text(value.get("brand"), 60),
        "model": _safe_text(value.get("model"), 60),
        "shape": _safe_text(value.get("shape"), 80),
        "material": _safe_text(value.get("material"), 80),
        "accessories": _string_list(value.get("accessories"), 5),
        "image_type": value.get("image_type") if value.get("image_type") in {"实物照片", "商品图片", "无法判断"} else "无法判断",
        "unknowns": _string_list(value.get("unknowns"), 4),
    }


def _chat(prompt: str, images: list[bytes], schema: dict[str, Any]) -> dict[str, Any]:
    encoded = [base64.b64encode(image).decode("ascii") for image in images]
    request_payload = {
        "model": MODEL_TAG,
        "messages": [{"role": "user", "content": prompt, "images": encoded}],
        "stream": False,
        "format": schema,
        "options": {"temperature": 0, "num_predict": 400, "num_ctx": 4096},
        "keep_alive": "30m",
    }
    response = _post_json("/api/chat", request_payload, timeout=REQUEST_TIMEOUT_SECONDS)
    content = response.get("message", {}).get("content", "")
    parsed = json.loads(content)
    if not isinstance(parsed, dict):
        raise ValueError("模型返回的内容不是 JSON 对象")
    return parsed


def extract_features(image_bytes: bytes) -> dict[str, Any]:
    image, image_digest = _normalized_image(image_bytes)
    last_error: Exception | None = None
    for _ in range(2):
        try:
            suggestions = _validated_extraction(_chat(EXTRACTION_PROMPT, [image], EXTRACTION_SCHEMA))
            if not suggestions["title"] and not suggestions["color"] and not suggestions["description"]:
                raise ValueError("模型未识别出可用的物品特征")
            return {
                "extraction_id": uuid.uuid4().hex,
                "image_digest": image_digest,
                "model_tag": MODEL_TAG,
                "prompt_version": PROMPT_VERSION,
                "suggestions": suggestions,
            }
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            last_error = exc
        if not isinstance(last_error, json.JSONDecodeError):
            break
    raise RuntimeError(f"AI 图片识别失败：{last_error}") from last_error


def _record_facts(record: dict[str, Any], side: str) -> str:
    fields = {
        "记录类型": "遗失" if side == "lost" else "拾获",
        "物品名称": _safe_text(record.get("title"), 100),
        "主要颜色": _safe_text(record.get("color"), 80),
        "显著特征": _safe_text(record.get("distinctive"), 150),
        "描述": _safe_text(record.get("description"), 260),
        "校区": _safe_text(record.get("campus"), 80),
        "具体地点": _safe_text(record.get("location"), 120),
        "时间": _safe_text(record.get("happened_at"), 40),
    }
    return "\n".join(f"{name}：{value or '未提供'}" for name, value in fields.items())


def pair_review_identity(
    first: dict[str, Any], second: dict[str, Any]
) -> tuple[str, str, int, int]:
    lost = first if first.get("direction") == "lost" else second
    found = second if lost is first else first
    if lost.get("direction") != "lost" or found.get("direction") != "found":
        raise ValueError("视觉复核需要一条遗失记录和一条拾获记录")
    hashes: dict[int, str] = {}
    for record in (lost, found):
        data = database.ROOT.joinpath(record["image_path"]).read_bytes() if record.get("image_path") else b""
        hashes[int(record["id"])] = hashlib.sha256(data).hexdigest() if data else ""
    facts = {
        "lost": _record_facts(lost, "lost"),
        "found": _record_facts(found, "found"),
        "lost_image": hashes[int(lost["id"])],
        "found_image": hashes[int(found["id"])],
        "model": MODEL_TAG,
        "prompt": PROMPT_VERSION,
        "preprocess": PREPROCESS_VERSION,
    }
    input_digest = hashlib.sha256(
        json.dumps(facts, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    review_key = hashlib.sha256(
        f"{lost['id']}:{found['id']}:{input_digest}".encode("utf-8")
    ).hexdigest()
    return review_key, input_digest, int(lost["id"]), int(found["id"])


def review_records(lost: dict[str, Any], found: dict[str, Any]) -> dict[str, Any]:
    if lost.get("direction") != "lost" or found.get("direction") != "found":
        raise ValueError("视觉复核输入顺序必须是遗失记录、拾获记录")
    prompt = (
        f"{REVIEW_PROMPT}\n\n"
        f"失主遗失记录：\n{_record_facts(lost, 'lost')}\n\n"
        f"拾获者记录：\n{_record_facts(found, 'found')}"
    )
    images: list[bytes] = []
    for record in (lost, found):
        path = database.ROOT / record["image_path"] if record.get("image_path") else None
        if path and path.is_file():
            image, _ = _normalized_image(path.read_bytes())
            images.append(image)
    last_error: Exception | None = None
    for _ in range(2):
        try:
            raw_review = _chat(prompt, images, REVIEW_SCHEMA)
            grade = raw_review.get("grade")
            agreements = _string_list(raw_review.get("agreements"), 6)
            conflicts = _string_list(raw_review.get("conflicts"), 6)
            unknowns = _string_list(raw_review.get("unknowns"), 4)
            if grade not in GRADE_POINTS or not (agreements or conflicts or unknowns):
                raise ValueError("模型复核缺少有效档位、依据或总结")
            left_color = matching._color_family(lost.get("color", ""))
            right_color = matching._color_family(found.get("color", ""))
            if left_color and right_color and left_color != right_color:
                conflicts = [item for item in conflicts if "颜色" not in item]
                conflicts.append("失物记录与拾获记录填写的颜色不同")
            elif left_color and right_color and left_color == right_color:
                conflicts = [item for item in conflicts if "颜色" not in item]

            left_feature = matching._meaningful_text(lost.get("distinctive"))
            right_feature = matching._meaningful_text(found.get("distinctive"))
            feature_relation = matching._compare_distinctive(left_feature, right_feature)
            if feature_relation == "match":
                conflicts = [item for item in conflicts if "特征" not in item]
                if len(agreements) < 2:
                    agreements.append("双方填写的显著特征一致")
            elif feature_relation == "conflict":
                conflicts = [item for item in conflicts if "特征" not in item]
                conflicts.append("双方填写的显著特征不同")
            else:
                conflicts = [item for item in conflicts if "特征" not in item]
                unknowns.append("当前记录缺少共同的显著特征")

            if grade == "高" and (conflicts or feature_relation != "match"):
                grade = "中"
                unknowns.append("现有证据不足以确认相同个体")
            if grade == "低" and not conflicts:
                grade = "中"
                unknowns.append("未发现明确的可核验冲突")
            if not (agreements or conflicts or unknowns):
                raise ValueError("模型复核缺少有效依据")
            unknowns = _string_list(unknowns, 4)
            summary = {
                "高": "失物与拾获记录的主要特征及显著个体细节相符，仍需双方确认归属。",
                "中": "部分特征相符，但现有证据不足以判断是否为同一件物品。",
                "低": "记录中存在可核验的关键冲突，建议人工核实。",
            }[grade]
            return {
                "grade": grade,
                "bonus_points": GRADE_POINTS[grade],
                "agreements": agreements,
                "conflicts": conflicts,
                "unknowns": unknowns,
                "summary": summary,
            }
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            last_error = exc
    raise RuntimeError(f"AI 匹配复核失败：{last_error}") from last_error


def model_status(force: bool = False) -> dict[str, Any]:
    global _STATUS_CACHE, _STATUS_CACHE_TIME
    with _STATUS_LOCK:
        if _STATUS_CACHE is not None and not force and time.monotonic() - _STATUS_CACHE_TIME < 2:
            return dict(_STATUS_CACHE)
    status: dict[str, Any] = {
        "available": False,
        "url": OLLAMA_URL,
        "model": MODEL_TAG,
        "state": "offline",
        "version": "",
        "error": "",
    }
    try:
        version = _get_json("/api/version", timeout=2)
        status["version"] = str(version.get("version", ""))
        tags = _get_json("/api/tags", timeout=4)
        available_models = [item.get("name", "") for item in tags.get("models", [])]
        status["available"] = any(
            name == MODEL_TAG or name.startswith(MODEL_TAG + "-")
            for name in available_models
        )
        status["state"] = "ready" if status["available"] else "model_missing"
        if not status["available"]:
            status["error"] = f"模型尚未下载，请执行 ollama pull {MODEL_TAG}"
    except (OSError, ValueError, KeyError, TypeError):
        status["error"] = "无法连接本机 Ollama"
    with _STATUS_LOCK:
        _STATUS_CACHE = dict(status)
        _STATUS_CACHE_TIME = time.monotonic()
    return status


def start_ollama() -> dict[str, Any]:
    status = model_status()
    if status["state"] != "offline":
        return status
    if not MODEL_BINARY.is_file():
        status["error"] = f"未找到 Ollama 程序：{MODEL_BINARY}"
        status["state"] = "binary_missing"
        return status
    model_directory = database.DATA_DIR / "models" / "ollama"
    model_directory.mkdir(parents=True, exist_ok=True)
    environment = os.environ.copy()
    environment["OLLAMA_HOST"] = "127.0.0.1:11434"
    environment["OLLAMA_MODELS"] = str(model_directory.resolve())
    environment["OLLAMA_NUM_PARALLEL"] = "1"
    environment["OLLAMA_MAX_QUEUE"] = "8"
    log_path = database.DATA_DIR / "ollama.log"
    log_stream = log_path.open("ab")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        subprocess.Popen(
            [str(MODEL_BINARY), "serve"],
            cwd=MODEL_BINARY.parent,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=log_stream,
            stderr=subprocess.STDOUT,
            creationflags=flags,
        )
    finally:
        log_stream.close()
    for _ in range(20):
        time.sleep(0.5)
        status = model_status(force=True)
        if status["state"] != "offline":
            if status["state"] == "model_missing":
                status["state"] = "downloading_required"
            return status
    status["error"] = f"Ollama 未在本机 {OLLAMA_URL} 启动"
    return status

