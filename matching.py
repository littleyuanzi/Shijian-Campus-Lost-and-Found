from __future__ import annotations

import hashlib
import io
import json
import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageOps

import database


CLIP_MODEL_ID = "OFA-Sys/chinese-clip-vit-base-patch16"
TEXT_MODEL_ID = "BAAI/bge-m3"
DINO_MODEL_ID = "facebook/dinov2-small"
DETECTOR_MODEL_ID = "IDEA-Research/grounding-dino-tiny"
SCORE_WEIGHTS = {"image": 0.40, "text": 0.40, "color": 0.10, "context": 0.10}
IMAGE_COMPONENT_WEIGHTS = {"original_clip": 0.10, "subject_clip": 0.40, "subject_dino": 0.50}
TEXT_COMPONENT_WEIGHTS = {"item": 0.50, "detail": 0.50}
CONTEXT_COMPONENT_WEIGHTS = {"campus": 0.40, "location": 0.30, "time": 0.30}
DETAIL_TEXT_MINIMUM = 0.60
MINIMUM_CANDIDATE_SCORE = 0.30
WEAK_EVIDENCE_THRESHOLD = 0.54
WEAK_EVIDENCE_LABEL = "匹配证据较弱"
LOCATION_MATCH_SCORE = 0.45
DISTINCTIVE_MATCH_SCORE = 0.35


@dataclass
class ModelState:
    mode: str = "演示模式"
    status: str = "轻量特征已就绪"
    clip: Any = None
    clip_image_transform: Any = None
    clip_tokenize: Any = None
    text_encoder: Any = None
    dino_processor: Any = None
    dino_model: Any = None
    detector_processor: Any = None
    detector: Any = None
    device: str = "cpu"
    error: str = ""


STATE = ModelState()


def load_pretrained_models() -> tuple[bool, str]:
    """Load available pretrained encoders independently, preserving partial success."""
    if all(model is not None for model in (STATE.clip, STATE.text_encoder, STATE.dino_model, STATE.detector)):
        return True, STATE.status
    STATE.status = "正在加载预训练模型"
    STATE.error = ""
    errors: list[str] = []
    model_dtype = None
    try:
        model_cache = database.DATA_DIR / "model_cache"
        model_cache.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("HF_HOME", str(model_cache.resolve()))

        import torch
        STATE.device = "cuda" if torch.cuda.is_available() else "cpu"
        model_dtype = torch.float16 if STATE.device == "cuda" else torch.float32
        from cn_clip.clip import load_from_name, tokenize

        clip_checkpoints = sorted(
            (model_cache / "models--OFA-Sys--chinese-clip-vit-base-patch16" / "snapshots").glob("*/clip_cn_vit-b-16.pt"),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        clip_checkpoint = clip_checkpoints[0] if clip_checkpoints else None
        if clip_checkpoint is not None:
            STATE.clip, STATE.clip_image_transform = load_from_name(
                str(clip_checkpoint),
                device=STATE.device,
                vision_model_name="ViT-B-16",
                text_model_name="RoBERTa-wwm-ext-base-chinese",
                input_resolution=224,
            )
        else:
            STATE.clip, STATE.clip_image_transform = load_from_name(
                "ViT-B-16",
                device=STATE.device,
                download_root=str(model_cache),
            )
        STATE.clip.eval()
        STATE.clip_tokenize = tokenize
    except Exception as exc:
        STATE.clip = None
        STATE.clip_image_transform = None
        STATE.clip_tokenize = None
        errors.append(f"Chinese-CLIP: {type(exc).__name__}: {exc}")

    try:
        if model_dtype is None:
            import torch

            STATE.device = "cuda" if torch.cuda.is_available() else "cpu"
            model_dtype = torch.float16 if STATE.device == "cuda" else torch.float32
        from sentence_transformers import SentenceTransformer

        model_cache = database.DATA_DIR / "model_cache"
        bge_local_dir = database.DATA_DIR / "models" / "bge-m3"
        bge_has_weights = any(
            any(bge_local_dir.glob(pattern))
            for pattern in ("model.safetensors", "pytorch_model.bin", "model.safetensors.index.json")
        )
        bge_source = str(bge_local_dir) if bge_has_weights else TEXT_MODEL_ID
        STATE.text_encoder = SentenceTransformer(
            bge_source,
            device=STATE.device,
            cache_folder=str(model_cache),
            model_kwargs={"torch_dtype": model_dtype},
        )
    except Exception as exc:
        STATE.text_encoder = None
        errors.append(f"BGE-M3: {type(exc).__name__}: {exc}")

    # DINOv2 is an optional fine-grained visual signal. The existing CLIP path
    # remains available when its checkpoint is unavailable.
    try:
        from transformers import AutoImageProcessor, AutoModel

        model_dir = database.DATA_DIR / "models" / "dinov2-small"
        STATE.dino_processor = AutoImageProcessor.from_pretrained(model_dir, local_files_only=True)
        STATE.dino_model = AutoModel.from_pretrained(model_dir, local_files_only=True).to(STATE.device)
        STATE.dino_model.eval()
    except Exception as exc:
        STATE.dino_processor = None
        STATE.dino_model = None
        errors.append(f"DINOv2: {type(exc).__name__}: {exc}")

    try:
        from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor

        model_dir = database.DATA_DIR / "models" / "grounding-dino-tiny"
        STATE.detector_processor = AutoProcessor.from_pretrained(model_dir, local_files_only=True)
        STATE.detector = AutoModelForZeroShotObjectDetection.from_pretrained(
            model_dir, local_files_only=True
        ).to(STATE.device).eval()
    except Exception as exc:
        STATE.detector_processor = STATE.detector = None
        errors.append(f"Grounding DINO: {type(exc).__name__}: {exc}")

    loaded_models = []
    if STATE.clip is not None:
        loaded_models.append("Chinese-CLIP")
    if STATE.text_encoder is not None:
        loaded_models.append("BGE-M3")
    if len(loaded_models) == 2:
        STATE.mode = "预训练模型"
        STATE.status = f"Chinese-CLIP + BGE-M3 已加载 · {STATE.device.upper()}"
    elif loaded_models:
        STATE.mode = "部分预训练模型"
        STATE.status = f"{loaded_models[0]} 已加载，另一模型使用演示特征 · {STATE.device.upper()}"
    else:
        STATE.mode = "演示模式"
        STATE.status = "预训练模型未能加载，当前使用轻量演示特征"
    STATE.error = "\n".join(errors)
    return len(loaded_models) == 2, STATE.status if not errors else STATE.error


def _text_for(record: dict[str, Any]) -> str:
    fields = [record.get("category"), record.get("title"), record.get("description")]
    return "，".join(value for value in (_meaningful_text(field) for field in fields) if value)


def _item_text_for(record: dict[str, Any]) -> str:
    fields = [record.get("category"), record.get("title")]
    return "，".join(value for value in (_meaningful_text(field) for field in fields) if value)


# Only unambiguous names can rule out a pair. Descriptions may mention accessories.
ITEM_FAMILIES = {
    "耳机": ("耳机", "耳麦", "耳塞", "airpods", "earbuds"),
    "水杯": ("水杯", "保温杯", "杯子", "水瓶", "水壶", "随行杯", "马克杯", "玻璃杯", "咖啡杯"),
    "校园卡": ("校园卡", "饭卡", "学生卡", "一卡通", "校卡"),
    "钥匙": ("钥匙",),
    "手机": ("手机", "iphone"),
    "雨伞": ("雨伞", "折叠伞", "遮阳伞", "太阳伞", "晴雨伞", "长柄伞"),
    "充电宝": ("充电宝", "移动电源"),
    "鼠标": ("鼠标",),
    "钱包": ("钱包", "皮夹", "钱夹"),
    "眼镜": ("眼镜", "墨镜"),
    "手表": ("手表", "腕表", "手环"),
    "书包": ("书包", "背包", "双肩包"),
    "笔": ("钢笔", "铅笔", "中性笔", "圆珠笔", "签字笔", "水性笔"),
    "电脑": ("电脑", "笔电", "macbook", "ipad"),
}


def _item_family(item_text: str) -> str | None:
    name = "".join(item_text.casefold().split())
    if name in {"伞", "杯", "笔"}:
        return {"伞": "雨伞", "杯": "水杯", "笔": "笔"}[name]
    families = [
        family for family, aliases in ITEM_FAMILIES.items()
        if any(alias in name for alias in aliases)
    ]
    return families[0] if len(families) == 1 else None


def _detail_text_for(record: dict[str, Any]) -> str:
    fields = [record.get("description"), record.get("distinctive")]
    return "，".join(value for value in (_meaningful_text(field) for field in fields) if value)


def _meaningful_text(value: Any) -> str:
    if not value:
        return ""
    text = str(value).strip()
    compact = text.lower().replace(" ", "")
    if compact in {"无", "暂无", "未知", "不详", "不清楚", "不知道", "不知道什么品牌", "没有"}:
        return ""
    return text


def _image_bytes(record: dict[str, Any]) -> bytes | None:
    path = record.get("image_path")
    if not path:
        return None
    try:
        data = (database.ROOT / path).read_bytes()
        with Image.open(io.BytesIO(data)) as image:
            image.verify()
        return data
    except (OSError, ValueError):
        return None


OBJECT_PROMPTS = {
    "耳机": "earphones or earbuds charging case", "校园卡": "student id card",
    "钥匙": "key or keychain", "手机": "mobile phone", "伞": "umbrella",
    "水杯": "water bottle or cup", "充电宝": "power bank", "鼠标": "computer mouse",
    "笔": "pen or pencil", "书包": "backpack", "钱包": "wallet",
    "眼镜": "eyeglasses", "手表": "wristwatch", "手环": "wristband",
}


def _subject_box(image: Image.Image, prompt: str) -> tuple[tuple[int, int, int, int], str]:
    width, height = image.size
    box = (int(width * 0.10), int(height * 0.10), width - int(width * 0.10), height - int(height * 0.10))
    method = "中心裁切"
    if STATE.detector is not None:
        import torch

        processor = STATE.detector_processor
        inputs = processor(images=image, text=prompt + ".", return_tensors="pt").to(STATE.device)
        with torch.inference_mode():
            outputs = STATE.detector(**inputs)
        detections = processor.post_process_grounded_object_detection(
            outputs, inputs.input_ids, threshold=0.25, text_threshold=0.20, target_sizes=[(height, width)]
        )[0]
        for index in detections["scores"].argsort(descending=True).tolist():
            left, top, right, bottom = detections["boxes"][index].tolist()
            area = (right - left) * (bottom - top) / (width * height)
            if 0.015 <= area <= 0.90:
                pad_x, pad_y = (right - left) * 0.12, (bottom - top) * 0.12
                box = (max(0, int(left - pad_x)), max(0, int(top - pad_y)),
                       min(width, int(right + pad_x + 1)), min(height, int(bottom + pad_y + 1)))
                method = "Grounding DINO"
                break
    return box, method


def _subject_features(record: dict[str, Any], data: bytes) -> tuple[np.ndarray, np.ndarray | None, str]:
    title = str(record.get("category") or "") + str(record.get("title") or "")
    prompt = next((value for keyword, value in OBJECT_PROMPTS.items() if keyword in title), "lost personal object")
    record_id = record.get("id")
    digest = hashlib.sha256(data + prompt.encode()).hexdigest()
    crop_key = "subject-box-v1" if STATE.detector is not None else "subject-center-box-v1"
    cached = database.get_cached_embedding(record_id, crop_key, digest) if record_id else None
    image = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    if cached:
        box, method = json.loads(cached)
    else:
        box, method = _subject_box(image, prompt)
        if record_id:
            database.cache_embedding(record_id, crop_key, json.dumps([box, method]).encode(), digest)
    output = io.BytesIO()
    image.crop(box).save(output, format="JPEG", quality=94)
    crop = output.getvalue()
    return _encode_image(crop, record_id, subject=True), _encode_dino(crop, record_id), method


def _normalize(vector: np.ndarray) -> np.ndarray:
    vector = np.asarray(vector, dtype=np.float32).reshape(-1)
    norm = np.linalg.norm(vector)
    return vector / norm if norm else vector


def _demo_text_embedding(text: str) -> np.ndarray:
    """A transparent lexical baseline for offline demonstration, not a learned model."""
    import re

    normalized = re.sub(r"\s+", "", text.lower())
    features: dict[str, float] = {}
    for n in (1, 2, 3):
        for index in range(max(0, len(normalized) - n + 1)):
            token = normalized[index:index + n]
            features[token] = features.get(token, 0.0) + 1.0 / n
    if not features:
        return np.zeros(1, dtype=np.float32)
    tokens = sorted(features)
    seed = np.zeros(768, dtype=np.float32)
    for token in tokens:
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        number = int.from_bytes(digest, "little")
        index = number % seed.size
        sign = 1 if number & 1 else -1
        seed[index] += sign * features[token]
    return _normalize(seed)


def _demo_image_embedding(data: bytes) -> np.ndarray:
    image = Image.open(io.BytesIO(data)).convert("RGB")
    width, height = image.size
    left, top = int(width * 0.26), int(height * 0.2)
    right, bottom = int(width * 0.74), int(height * 0.82)
    foreground = image.crop((left, top, right, bottom)).resize((24, 28))
    pixels = np.asarray(foreground, dtype=np.float32) / 255.0
    centered = pixels - pixels.mean(axis=(0, 1), keepdims=True)
    color = pixels.mean(axis=(0, 1))
    return _normalize(np.concatenate((centered.reshape(-1), color)))


def _encode_text(text: str, cache_id: int | None = None, kind: str = "generic") -> np.ndarray:
    key = ("bge-m3" if STATE.text_encoder is not None else "demo-text-v1") + f"-{kind}"
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if cache_id is not None:
        cached = database.get_cached_embedding(cache_id, key, digest)
        if cached:
            return np.frombuffer(cached, dtype=np.float32).copy()
    if STATE.text_encoder is not None:
        vector = STATE.text_encoder.encode(text, normalize_embeddings=True, convert_to_numpy=True)
    else:
        vector = _demo_text_embedding(text)
    vector = _normalize(np.asarray(vector, dtype=np.float32))
    if cache_id is not None:
        database.cache_embedding(cache_id, key, vector.tobytes(), digest)
    return vector


def _encode_image(data: bytes, cache_id: int | None = None, *, subject: bool = False) -> np.ndarray:
    key = "chinese-clip-image" if STATE.clip is not None else "demo-image-v2"
    if subject:
        key += "-subject"
    digest = hashlib.sha256(data).hexdigest()
    if cache_id is not None:
        cached = database.get_cached_embedding(cache_id, key, digest)
        if cached:
            return np.frombuffer(cached, dtype=np.float32).copy()
    if STATE.clip is not None:
        import torch

        image = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
        inputs = STATE.clip_image_transform(image).unsqueeze(0).to(STATE.device)
        with torch.inference_mode():
            vector = STATE.clip.encode_image(inputs).float().cpu().numpy()[0]
    else:
        vector = _demo_image_embedding(data)
    vector = _normalize(np.asarray(vector, dtype=np.float32))
    if cache_id is not None:
        database.cache_embedding(cache_id, key, vector.tobytes(), digest)
    return vector


def _encode_dino(data: bytes, cache_id: int | None = None) -> np.ndarray | None:
    if STATE.dino_model is None or STATE.dino_processor is None:
        return None
    digest = hashlib.sha256(data).hexdigest()
    key = "dinov2-subject-v1"
    if cache_id is not None:
        cached = database.get_cached_embedding(cache_id, key, digest)
        if cached:
            return np.frombuffer(cached, dtype=np.float32).copy()
    import torch

    image = Image.open(io.BytesIO(data)).convert("RGB")
    inputs = STATE.dino_processor(images=image, return_tensors="pt")
    inputs = {key: value.to(STATE.device) for key, value in inputs.items()}
    with torch.inference_mode():
        vector = STATE.dino_model(**inputs).last_hidden_state[:, 0].float().cpu().numpy()[0]
    vector = _normalize(np.asarray(vector, dtype=np.float32))
    if cache_id is not None:
        database.cache_embedding(cache_id, key, vector.tobytes(), digest)
    return vector


def _cosine(left: np.ndarray, right: np.ndarray) -> float:
    if left.shape != right.shape or not left.size:
        return 0.0
    return float(np.clip(np.dot(left, right), -1.0, 1.0))


def _display_similarity(score: float) -> float:
    return float(np.clip(score, 0.0, 1.0))


def _date_value(record: dict[str, Any]) -> date | None:
    try:
        return date.fromisoformat(str(record.get("happened_at", ""))[:10])
    except ValueError:
        return None


def _normalized_attribute(value: str) -> str:
    import re

    text = re.sub(r"[\s，。；：、,.!?！？\-_/]+", "", value.lower())
    for prefix in ("有", "带有", "配有", "一个", "一副", "外壳是", "颜色是"):
        if text.startswith(prefix):
            text = text[len(prefix):]
    return text


COLOR_FAMILIES = {
    "黑": ("黑色", "黑", "纯黑"),
    "白": ("米白色", "白色", "白", "乳白"),
    "灰": ("深灰色", "浅灰色", "灰色", "灰"),
    "蓝": ("深蓝色", "藏蓝色", "浅蓝色", "蓝色", "蓝"),
    "红": ("深红色", "红色", "红"),
    "绿": ("深绿色", "墨绿色", "浅绿色", "绿色", "绿"),
    "黄": ("黄色", "黄"),
    "棕": ("棕色", "棕", "咖啡色"),
    "粉": ("粉色", "粉"),
    "紫": ("紫色", "紫"),
    "橙": ("橙色", "橘色", "橙"),
    "银": ("银色", "银"),
    "金": ("金色", "金"),
    "透明": ("透明",),
}


def _color_family(value: str) -> str | None:
    normalized = _normalized_attribute(value)
    matches = [
        (family, term)
        for family, terms in COLOR_FAMILIES.items()
        for term in terms
        if term in normalized
    ]
    return max(matches, key=lambda match: len(match[1]))[0] if matches else None


def _compare_color(left: str, right: str) -> str:
    left_family = _color_family(left)
    right_family = _color_family(right)
    if left_family and right_family:
        return "match" if left_family == right_family else "conflict"
    left_value = _normalized_attribute(left)
    right_value = _normalized_attribute(right)
    if left_value and right_value and (left_value == right_value or left_value in right_value or right_value in left_value):
        return "match"
    return "conflict"


def _compare_distinctive(left: str, right: str) -> str:
    left_value = _normalized_attribute(left)
    right_value = _normalized_attribute(right)
    if not left_value or not right_value:
        return "missing"
    if left_value == right_value or left_value in right_value or right_value in left_value:
        return "match"
    left_color = _color_family(left_value)
    right_color = _color_family(right_value)
    if left_color and right_color and left_color != right_color:
        return "conflict"
    return "uncertain"


def _color_score(source: dict[str, Any], candidate: dict[str, Any]) -> tuple[float, list[str], list[str]]:
    positive: list[str] = []
    conflicts: list[str] = []
    if source.get("color") and candidate.get("color"):
        if _compare_color(source["color"], candidate["color"]) == "match":
            positive.append("主要颜色相符")
            return 1.0, positive, conflicts
        else:
            conflicts.append("主要颜色不同")
    else:
        conflicts.append("主要颜色未提供")
    return 0.0, positive, conflicts


def _attribute_score(source: dict[str, Any], candidate: dict[str, Any]) -> tuple[float, list[str], list[str]]:
    return _color_score(source, candidate)


def _context_score(source: dict[str, Any], candidate: dict[str, Any]) -> tuple[float, list[str], list[str]]:
    positive: list[str] = []
    conflicts: list[str] = []
    campus_score = 0.0

    if source.get("campus") and candidate.get("campus"):
        if source["campus"] == candidate["campus"]:
            campus_score = 1.0
            positive.append("校区一致")
        else:
            conflicts.append("校区不同")

    location_score = 0.0
    source_location = (source.get("location") or "").strip()
    candidate_location = (candidate.get("location") or "").strip()
    if not source_location or not candidate_location:
        location_score = 0.5
        conflicts.append("具体地点未提供")
    elif source_location == candidate_location:
        location_score = 1.0
        positive.append("地点一致")
    elif source_location in candidate_location or candidate_location in source_location:
        location_score = 5 / 9
        positive.append("地点描述接近")
    else:
        conflicts.append("具体地点不匹配")

    time_score = 0.0
    source_date = _date_value(source)
    candidate_date = _date_value(candidate)
    if source_date and candidate_date:
        lost_date, found_date = (source_date, candidate_date) if source.get("direction") == "lost" else (candidate_date, source_date)
        gap = (found_date - lost_date).days
        if gap < 0:
            conflicts.append("拾获时间早于遗失时间")
        else:
            time_score = max(0.0, 1.0 - min(gap, 30) / 30.0)
            if gap <= 1:
                positive.append("时间相隔不超过一天")
    else:
        conflicts.append("时间未提供")

    score = (
        CONTEXT_COMPONENT_WEIGHTS["campus"] * campus_score
        + CONTEXT_COMPONENT_WEIGHTS["location"] * location_score
        + CONTEXT_COMPONENT_WEIGHTS["time"] * time_score
    )
    return score, positive, conflicts


def _uncertainty_status(source: dict[str, Any], score: float, margin: float, conflicts: list[str]) -> tuple[str, str]:
    missing = [label for field, label in (("image_path", "照片"), ("description", "描述"), ("happened_at", "时间")) if not source.get(field)]
    missing_field_notes = {"具体地点未提供": "具体地点", "显著特征未提供": "显著特征"}
    missing.extend(
        label for note, label in missing_field_notes.items() if note in conflicts
    )
    if conflicts or missing or score < WEAK_EVIDENCE_THRESHOLD or margin < 0.06:
        reasons = []
        if any(reason not in missing_field_notes for reason in conflicts):
            reasons.append("存在信息冲突")
        if missing:
            reasons.append("记录缺少" + "、".join(missing))
        if margin < 0.06:
            reasons.append("前几条候选分数接近")
        if score < WEAK_EVIDENCE_THRESHOLD:
            return WEAK_EVIDENCE_LABEL, "；".join(reasons)
        return "需要确认", "；".join(reasons)
    if score >= 0.76 and margin >= 0.12:
        return "较可能匹配", "多项信息相符，建议联系双方核实"
    return "需要确认", "证据部分相符，建议补充特征后确认"


def match_record(source: dict[str, Any], records: list[dict[str, Any]], limit: int = 6) -> list[dict[str, Any]]:
    started = __import__("time").perf_counter()
    opposite = "found" if source.get("direction") == "lost" else "lost"
    source_origin = source.get("record_origin", "user")
    eligible = [
        record for record in records
        if record.get("direction") == opposite
        and record.get("status") == "open"
        and record.get("id") != source.get("id")
        and record.get("record_origin", "user") == source_origin
    ]
    if source.get("id"):
        eligible = [record for record in eligible if not database.pair_has_verdict(int(source["id"]), int(record["id"]), "not_match")]
    if not eligible:
        return []

    source_item_text = _item_text_for(source)
    source_family = _item_family(source_item_text)
    source_detail_text = _detail_text_for(source)
    source_item_vector = _encode_text(source_item_text, source.get("id"), "item") if source_item_text else None
    source_detail_vector = _encode_text(source_detail_text, source.get("id"), "detail") if source_detail_text else None
    source_image_bytes = _image_bytes(source)
    source_image = _encode_image(source_image_bytes, source.get("id")) if source_image_bytes else None
    source_subject = _subject_features(source, source_image_bytes) if source_image_bytes else None
    candidates: list[dict[str, Any]] = []
    for record in eligible:
        item_text = _item_text_for(record)
        family = _item_family(item_text)
        if source_family and family and source_family != family:
            continue
        detail_text = _detail_text_for(record)
        item_vector = _encode_text(item_text, record.get("id"), "item") if item_text else None
        detail_vector = _encode_text(detail_text, record.get("id"), "detail") if detail_text else None
        item_text_score = (
            _display_similarity(_cosine(source_item_vector, item_vector))
            if source_item_vector is not None and item_vector is not None else 0.0
        )
        raw_detail_score = (
            _display_similarity(_cosine(source_detail_vector, detail_vector))
            if source_detail_vector is not None and detail_vector is not None else 0.0
        )
        if item_text_score < DETAIL_TEXT_MINIMUM:
            detail_text_score = 0.0
        elif not source_detail_text or not detail_text:
            detail_text_score = 0.5
        else:
            detail_text_score = raw_detail_score
        text_score = (
            TEXT_COMPONENT_WEIGHTS["item"] * item_text_score
            + TEXT_COMPONENT_WEIGHTS["detail"] * detail_text_score
        )
        image_bytes = _image_bytes(record)
        image_score: float | None = None
        original_image_score: float | None = None
        crop_score: float | None = None
        dino_score: float | None = None
        crop_methods: list[str] = []
        if source_image is not None and source_subject is not None and image_bytes:
            image_vector = _encode_image(image_bytes, record.get("id"))
            original_image_score = _display_similarity(_cosine(source_image, image_vector))
            source_crop, source_dino, source_method = source_subject
            candidate_crop, candidate_dino, candidate_method = _subject_features(record, image_bytes)
            crop_methods = [source_method, candidate_method]
            crop_score = _display_similarity(_cosine(source_crop, candidate_crop))
            if source_dino is not None and candidate_dino is not None:
                dino_score = _display_similarity(_cosine(source_dino, candidate_dino))
            image_score = (
                IMAGE_COMPONENT_WEIGHTS["original_clip"] * original_image_score
                + IMAGE_COMPONENT_WEIGHTS["subject_clip"] * crop_score
                + IMAGE_COMPONENT_WEIGHTS["subject_dino"] * (dino_score or 0.0)
            )
        color_score, attribute_reasons, attribute_conflicts = _color_score(source, record)
        context_score, context_reasons, context_conflicts = _context_score(source, record)
        reasons = attribute_reasons + context_reasons
        conflicts = attribute_conflicts + context_conflicts
        score = (
            SCORE_WEIGHTS["image"] * (image_score or 0.0)
            + SCORE_WEIGHTS["text"] * text_score
            + SCORE_WEIGHTS["color"] * color_score
            + SCORE_WEIGHTS["context"] * context_score
        )
        candidates.append({
            "record": record,
            "score": float(score),
            "image_score": image_score,
            "original_image_score": original_image_score,
            "crop_score": crop_score,
            "dino_score": dino_score,
            "crop_methods": crop_methods,
            "text_score": text_score,
            "item_text_score": item_text_score,
            "detail_text_score": detail_text_score,
            "raw_detail_text_score": raw_detail_score,
            "attribute_score": color_score,
            "color_score": color_score,
            "context_score": context_score,
            "stage2_score": float(score),
            "base_score": float(score),
            "base_rank": len(candidates) + 1,
            "review_state": "not_selected",
            "grade": None,
            "bonus_points": 0,
            "final_score": 0.9 * float(score),
            "final_rank": None,
            "review": None,
            "model_versions": model_summary(),
            "reasons": reasons,
            "conflicts": conflicts,
        })

    candidates.sort(key=lambda item: item["score"], reverse=True)
    candidates = [item for item in candidates if item["score"] >= MINIMUM_CANDIDATE_SCORE]
    for index, result in enumerate(candidates):
        result["base_rank"] = index + 1
        next_score = candidates[index + 1]["score"] if index + 1 < len(candidates) else 0.0
        margin = result["score"] - next_score if index == 0 else result["score"] - candidates[0]["score"]
        status, explanation = _uncertainty_status(source, result["score"], max(0.0, margin), result["conflicts"])
        result["status"] = status
        result["uncertainty_reason"] = explanation
        result["feedback"] = database.feedback_for_pair(int(source["id"]), int(result["record"]["id"])) if source.get("id") else None
    elapsed = (__import__("time").perf_counter() - started) * 1000
    for result in candidates:
        result["latency_ms"] = elapsed
    return candidates[:limit]


def model_summary() -> dict[str, str]:
    return {
        "mode": STATE.mode,
        "status": STATE.status,
        "device": STATE.device,
        "image_status": "Chinese-CLIP" if STATE.clip is not None else "演示图像特征",
        "text_status": "BGE-M3" if STATE.text_encoder is not None else "演示文本特征",
        "dino_status": "DINOv2" if STATE.dino_model is not None else "DINOv2 未加载",
        "detector_status": "Grounding DINO" if STATE.detector is not None else "中心裁切",
        "clip": CLIP_MODEL_ID,
        "text": TEXT_MODEL_ID,
        "error": STATE.error,
    }


def export_results_json(source: dict[str, Any], results: list[dict[str, Any]]) -> str:
    payload = {
        "source_id": source.get("id"),
        "model_mode": STATE.mode,
        "results": [
            {
                "record_id": item["record"]["id"],
                "score": round(item["score"], 4),
                "status": item["status"],
                "reasons": item["reasons"],
                "conflicts": item["conflicts"],
            }
            for item in results
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)
