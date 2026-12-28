from __future__ import annotations

import argparse
import hashlib
import io
import json
import mimetypes
import re
import threading
from datetime import datetime, timedelta
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from PIL import Image, ImageOps

import database
import matching
import review_pipeline
import seed_data
import vlm_service


WEB_ROOT = Path(__file__).resolve().parent / "mobile_web"
MAX_UPLOAD_BYTES = 16 * 1024 * 1024
ANDROID_ORIGIN = "http://localhost"
MODEL_LOCK = threading.Lock()


class APIError(ValueError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def public_record(record: dict) -> dict:
    return {key: value for key, value in record.items() if key not in {"contact", "owner_id"}}


def record_matches(record: dict, query: str, direction: str, days: int | None) -> bool:
    if direction and record["direction"] != direction:
        return False
    fields = ("title", "category", "description", "campus", "location")
    if query.casefold() not in " ".join(record.get(field) or "" for field in fields).casefold():
        return False
    if days is None:
        return True
    try:
        happened = datetime.fromisoformat(record["happened_at"])
        return datetime.now(happened.tzinfo) - happened <= timedelta(days=days)
    except ValueError:
        return False


class MobileHandler(BaseHTTPRequestHandler):
    server_version = "ShijianMobile/2.0"

    @property
    def owner(self) -> str:
        value = self.headers.get("X-Owner-Id", "")
        return value if re.fullmatch(r"[a-zA-Z0-9_-]{32,100}", value) else ""

    @property
    def desktop(self) -> bool:
        return self.client_address[0] == "127.0.0.1" and not self.headers.get("Origin")

    def _cors(self) -> None:
        if self.headers.get("Origin") == ANDROID_ORIGIN:
            self.send_header("Access-Control-Allow-Origin", ANDROID_ORIGIN)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Owner-Id")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, OPTIONS")

    def _send(self, status: int, payload: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.end_headers()
        self.wfile.write(payload)

    def _json(self, status: int, value: object) -> None:
        self._send(status, json.dumps(value, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _read_body(self, limit: int) -> bytes:
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 <= length <= limit:
            raise APIError(413, "上传文件过大，请选择 15 MB 以内的照片")
        return self.rfile.read(length)

    def _json_body(self) -> dict:
        if self.headers.get_content_type() != "application/json":
            raise APIError(415, "需要 JSON 数据")
        value = json.loads(self._read_body(4096))
        if not isinstance(value, dict):
            raise APIError(400, "请求格式有误")
        return value

    def _record(self, record_id: int) -> dict:
        record = database.get_record(record_id)
        if record is None:
            raise APIError(404, "记录不存在")
        return record

    def _is_owner(self, record: dict) -> bool:
        return bool(self.owner and record["owner_id"] == self.owner)

    def _dispatch(self, handler) -> None:
        try:
            handler()
        except APIError as exc:
            self._json(exc.status, {"error": str(exc)})
        except (ValueError, KeyError, TypeError):
            self._json(400, {"error": "请求内容有误，请检查填写的信息"})
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            return
        except Exception as exc:
            self.log_error("%r", exc)
            self._json(500, {"error": "服务暂时无法处理请求，请重试"})

    def do_OPTIONS(self) -> None:
        self._send(204, b"", "text/plain")

    def log_message(self, format: str, *args: Any) -> None:
        request_path = self.path.split("?", 1)[0]
        if request_path.startswith("/api/"):
            super().log_message("%s", request_path)

    def do_GET(self) -> None:
        self._dispatch(self._get)

    def _get(self) -> None:
        request = urlsplit(self.path)
        path = request.path
        if path == "/api/health":
            models = matching.model_summary()
            models["vlm"] = vlm_service.model_status()
            if not self.desktop:
                models.pop("error", None)
            self._json(200, {"ok": True, "models": models})
        elif route := re.fullmatch(r"/api/reviews/([a-f0-9]{32})", path):
            batch = database.get_review_batch_by_id(route[1])
            if batch is None:
                raise APIError(404, "复核批次不存在")
            source = self._record(batch["source_id"])
            self._json(
                200,
                {
                    "source": public_record(source),
                    **review_pipeline.response_for_batch(
                        batch, self.owner, self._is_owner(source) and source["status"] == "open"
                    ),
                },
            )
        elif path == "/api/records":
            params = parse_qs(request.query)
            query = params.get("q", [""])[0].strip()
            direction = params.get("direction", [""])[0]
            days = {"7": 7, "30": 30}.get(params.get("days", [""])[0])
            records = [
                public_record(record)
                for record in database.list_records(status="open")
                if record["record_origin"] == "user" and record_matches(record, query, direction, days)
            ]
            self._json(200, {"records": records})
        elif path == "/api/me/records":
            records = [public_record(record) for record in database.list_records() if self._is_owner(record)]
            self._json(200, {"records": records})
        elif route := re.fullmatch(r"/api/records/(\d+)(/matches)?", path):
            record = self._record(int(route[1]))
            if route[2]:
                self._get_matches(record)
            else:
                self._json(200, public_record(record))
        elif path.startswith("/api/"):
            raise APIError(404, "接口不存在")
        else:
            self._static(path)

    def _get_matches(self, source: dict) -> None:
        editable = self._is_owner(source) and source["status"] == "open"
        with MODEL_LOCK:
            results = matching.match_record(source, database.list_records(), limit=6) if source["status"] == "open" else []
        batch = review_pipeline.create_or_get_batch(source, self.owner, results) if results else None
        if batch:
            review_pipeline.start_review_worker()
            response = review_pipeline.response_for_batch(batch, self.owner, editable)
            self._json(200, {"source": public_record(source), **response})
        else:
            self._json(
                200,
                {
                    "source": public_record(source),
                    "batch_id": None,
                    "batch_state": "empty",
                    "progress": {"total": 0, "completed": 0, "failed": 0, "pending": 0},
                    "can_confirm": editable,
                    "results": [],
                },
            )

    def _static(self, path: str) -> None:
        path = unquote(path)
        if path.startswith("/data/uploads/"):
            root = database.UPLOAD_DIR.resolve()
            relative = path.removeprefix("/data/uploads/")
        else:
            root = WEB_ROOT.resolve()
            relative = path.lstrip("/") or "index.html"
        target = (root / relative).resolve()
        if Path(relative).name != relative or not target.is_relative_to(root) or not target.is_file():
            raise APIError(404, "文件不存在")
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type == "application/javascript":
            content_type += "; charset=utf-8"
        self._send(200, target.read_bytes(), content_type)

    def do_POST(self) -> None:
        self._dispatch(self._post)

    def _post(self) -> None:
        path = urlsplit(self.path).path
        if path == "/api/models/reload" and self.desktop:
            load_models()
            qwen = vlm_service.start_ollama()
            if qwen["available"]:
                review_pipeline.start_review_worker()
            self._json(200, {"models": {**matching.model_summary(), "vlm": qwen}})
            return
        if not self.owner:
            raise APIError(403, "设备识别失败，请重新打开应用")
        if path == "/api/ai/extract":
            self._extract_features()
        elif retry_route := re.fullmatch(r"/api/reviews/([a-f0-9]{32})/retry", path):
            self._retry_reviews(retry_route[1])
        elif path == "/api/records":
            self._create_record()
        elif path == "/api/feedback":
            data = self._json_body()
            source = self._record(int(data["source_id"]))
            candidate = self._record(int(data["candidate_id"]))
            if not self._is_owner(source):
                raise APIError(403, "只能确认自己发布的记录")
            if (source["direction"] == candidate["direction"]
                    or source["record_origin"] != candidate["record_origin"]
                    or source["status"] != "open" or candidate["status"] != "open"):
                raise APIError(409, "记录已结束或无法配对")
            verdict = data.get("verdict")
            if verdict not in {"match", "not_match"}:
                raise APIError(400, "无效的反馈类型")
            database.save_feedback(source["id"], candidate["id"], verdict)
            self._json(200, {"ok": True})
        else:
            raise APIError(404, "接口不存在")

    def _multipart(self) -> tuple[dict[str, Any], dict[str, bytes]]:
        if self.headers.get_content_type() != "multipart/form-data":
            raise APIError(415, "需要图片表单")
        body = self._read_body(MAX_UPLOAD_BYTES)
        header = f"Content-Type: {self.headers['Content-Type']}\r\n\r\n".encode()
        form = BytesParser(policy=policy.default).parsebytes(header + body)
        fields: dict[str, Any] = {}
        files: dict[str, bytes] = {}
        for part in form.iter_parts():
            name = part.get_param("name", header="content-disposition")
            if not name:
                continue
            payload = part.get_payload(decode=True) or b""
            if part.get_filename():
                files[name] = payload
            else:
                charset = part.get_content_charset() or "utf-8"
                fields[name] = payload.decode(charset, errors="replace").strip()
        return fields, files

    def _extract_features(self) -> None:
        status = vlm_service.model_status()
        if not status["available"]:
            raise APIError(503, status["error"] or "Qwen 模型尚未就绪")
        _, files = self._multipart()
        image_bytes = files.get("image", b"")
        if not image_bytes:
            raise APIError(400, "请先选择或拍摄一张物品照片")
        try:
            extracted = vlm_service.extract_features(image_bytes)
        except RuntimeError as exc:
            raise APIError(503, str(exc)) from exc
        database.save_visual_attribute_draft(
            extracted["extraction_id"],
            self.owner,
            extracted["image_digest"],
            extracted["model_tag"],
            extracted["prompt_version"],
            extracted["suggestions"],
        )
        self._json(200, extracted)

    def _retry_reviews(self, batch_id: str) -> None:
        batch = database.get_review_batch_by_id(batch_id)
        if batch is None:
            raise APIError(404, "复核批次不存在")
        source = self._record(batch["source_id"])
        if not self._is_owner(source) or source["status"] != "open":
            raise APIError(403, "只能重试自己仍开放的记录")
        status = vlm_service.model_status()
        if not status["available"]:
            raise APIError(503, status["error"] or "Qwen 模型尚未就绪")
        changed = database.retry_failed_vlm_reviews(batch_id)
        if not changed:
            raise APIError(409, "当前没有等待重试的失败项")
        review_pipeline.start_review_worker()
        self._json(200, {"ok": True, "retrying": changed})

    def _create_record(self) -> None:
        form_values, files = self._multipart()
        fields = ("direction", "title", "description", "contact", "color", "distinctive", "happened_at", "campus", "location")
        values = {name: form_values.get(name, "") for name in fields}
        if values["direction"] not in {"lost", "found"} or any(not values[field] for field in ("title", "description", "contact", "happened_at")):
            raise APIError(400, "请填写记录类型、物品名称、描述、时间和联系方式")
        happened = datetime.fromisoformat(values["happened_at"])
        if happened.tzinfo or any(len(value) > (1000 if key == "description" else 160) for key, value in values.items()):
            raise APIError(400, "请检查日期和文本长度")
        image_path = None
        image_bytes = files.get("image", b"")
        image_digest = ""
        if image_bytes:
            try:
                normalized_image, image_digest = vlm_service._normalized_image(image_bytes)
                with Image.open(io.BytesIO(image_bytes)) as image:
                    image.verify()
                image_path = database.save_image(normalized_image, "photo.jpg")
            except (OSError, ValueError, Image.DecompressionBombError):
                raise APIError(400, "照片无法读取，请选择 JPG、PNG 或 WebP 图片")
        visual_attributes = None
        extraction_id = form_values.get("extraction_id", "")
        draft = database.get_visual_attribute_draft(extraction_id, self.owner) if extraction_id else None
        if draft and image_digest and draft["image_digest"] == image_digest:
            visual_attributes = {
                "image_digest": draft["image_digest"],
                "model_tag": draft["model_tag"],
                "prompt_version": draft["prompt_version"],
                "suggestions": draft["suggestions"],
                "confirmed_fields": {
                    key: values[key] for key in ("title", "color", "distinctive", "description")
                },
            }
        record_id = database.create_record({
            **values,
            "image_path": image_path,
            "owner_id": self.owner,
            "request_id": form_values.get("request_id", ""),
            "visual_attributes": visual_attributes,
        })
        if extraction_id:
            database.consume_visual_attribute_draft(extraction_id, self.owner)
        self._json(201, {"record": public_record(self._record(record_id))})

    def do_PATCH(self) -> None:
        self._dispatch(self._patch)

    def _patch(self) -> None:
        route = re.fullmatch(r"/api/records/(\d+)/status", urlsplit(self.path).path)
        if not route:
            raise APIError(404, "接口不存在")
        record = self._record(int(route[1]))
        if not self._is_owner(record):
            raise APIError(403, "只能修改自己发布的记录")
        status = self._json_body().get("status")
        if status not in {"open", "closed"}:
            raise APIError(400, "无效状态")
        database.set_record_status(record["id"], status)
        self._json(200, {"ok": True})


def load_models() -> None:
    with MODEL_LOCK:
        matching.load_pretrained_models()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8765)
    options = parser.parse_args()
    database.initialize()
    seed_data.ensure_demo_records()
    vlm_service.start_ollama()
    database.enqueue_abandoned_review_batches()
    with ThreadingHTTPServer((options.host, options.port), MobileHandler) as server:
        matching.STATE.status = "正在加载预训练模型"
        threading.Thread(target=load_models, daemon=True).start()
        print(f"Mobile web app on port {options.port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
