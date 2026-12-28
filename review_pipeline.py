from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from typing import Any

import database
import matching
import vlm_service


SCORING_VERSION = "fixed-40-40-10-10-img-10-40-50-text-50-50-color-v4-candidates-30"
REVIEW_LIMIT = 3
MAX_RESULTS = 6
WORKER_LOCK = threading.Lock()
WORKER_STARTED = False


def _public_record(record: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in record.items() if key not in {"contact", "owner_id"}}


def _serialized_result(result: dict[str, Any], rank: int) -> dict[str, Any]:
    return {
        "record": _public_record(result["record"]),
        "base_score": float(result["base_score"]),
        "stage2_score": float(result["stage2_score"]),
        "base_rank": rank,
        "score": float(result["base_score"]),
        "image_score": result.get("image_score"),
        "original_image_score": result.get("original_image_score"),
        "crop_score": result.get("crop_score"),
        "dino_score": result.get("dino_score"),
        "crop_methods": list(result.get("crop_methods", [])),
        "text_score": float(result["text_score"]),
        "item_text_score": float(result.get("item_text_score", result["text_score"])),
        "detail_text_score": float(result.get("detail_text_score", result["text_score"])),
        "raw_detail_text_score": float(result.get("raw_detail_text_score", result["text_score"])),
        "attribute_score": float(result["attribute_score"]),
        "color_score": float(result.get("color_score", result["attribute_score"])),
        "context_score": float(result["context_score"]),
        "reasons": list(result.get("reasons", [])),
        "conflicts": list(result.get("conflicts", [])),
        "uncertainty_reason": result.get("uncertainty_reason", ""),
        "feedback": None,
        "review_state": "pending" if rank <= REVIEW_LIMIT else "not_selected",
        "status": result.get("status", "需要确认"),
        "grade": None,
        "bonus_points": None if rank <= REVIEW_LIMIT else 0,
        "final_score": None if rank <= REVIEW_LIMIT else 0.9 * float(result["base_score"]),
        "final_rank": None,
        "review": None,
        "model_versions": matching.model_summary(),
    }


def _batch_signature(source: dict[str, Any], results: list[dict[str, Any]]) -> str:
    facts: list[dict[str, Any]] = []
    for record in [source, *(result["record"] for result in results)]:
        facts.append({
            "id": record.get("id"),
            "direction": record.get("direction"),
            "status": record.get("status"),
            "title": record.get("title"),
            "description": record.get("description"),
            "color": record.get("color"),
            "distinctive": record.get("distinctive"),
            "happened_at": record.get("happened_at"),
            "campus": record.get("campus"),
            "location": record.get("location"),
            "image_path": record.get("image_path"),
        })
    payload = {
        "scoring_version": SCORING_VERSION,
        "model": vlm_service.MODEL_TAG,
        "source": source.get("id"),
        "facts": facts,
        "base_scores": [float(result["base_score"]).hex() for result in results],
    }
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def create_or_get_batch(
    source: dict[str, Any], owner_id: str, results: list[dict[str, Any]]
) -> dict[str, Any]:
    ranked = sorted(results, key=lambda result: result["base_score"], reverse=True)[:MAX_RESULTS]
    signature = _batch_signature(source, ranked)
    existing = database.get_review_batch(source["id"], signature)
    if existing is not None:
        return existing

    jobs: list[dict[str, Any]] = []
    for result in ranked[:REVIEW_LIMIT]:
        review_key, input_digest, lost_id, found_id = vlm_service.pair_review_identity(source, result["record"])
        jobs.append({
            "review_key": review_key,
            "input_digest": input_digest,
            "lost_id": lost_id,
            "found_id": found_id,
            "model_tag": vlm_service.MODEL_TAG,
            "prompt_version": vlm_service.PROMPT_VERSION,
            "preprocess_version": vlm_service.PREPROCESS_VERSION,
        })

    batch_id = uuid.uuid4().hex
    stored_results = [_serialized_result(result, rank) for rank, result in enumerate(ranked, start=1)]
    saved_id = database.create_review_batch(
        batch_id,
        int(source["id"]),
        str(source.get("owner_id") or owner_id),
        signature,
        stored_results,
        jobs,
    )
    batch = database.get_review_batch_by_id(saved_id)
    if batch is None:
        raise RuntimeError("匹配复核批次未能保存")
    return batch


def _review_progress(batch: dict[str, Any]) -> tuple[str, dict[str, int], dict[str, dict[str, Any]]]:
    keys = batch["selected_review_keys"]
    reviews = database.get_vlm_reviews(keys)
    states = [reviews.get(key, {}).get("status", "pending") for key in keys]
    progress = {
        "total": len(keys),
        "completed": sum(state == "completed" for state in states),
        "failed": sum(state == "failed" for state in states),
        "pending": sum(state in {"pending", "running"} for state in states),
    }
    if not keys:
        state = "empty"
    elif progress["completed"] == len(keys):
        state = "completed"
    elif progress["failed"] == len(keys):
        state = "failed"
    elif progress["failed"]:
        state = "partial"
    else:
        state = "pending"
    if state != batch["status"]:
        database.update_review_batch_status(batch["batch_id"], state)
        batch["status"] = state
    return state, progress, reviews


def _unique_grade_map(
    batch: dict[str, Any],
    reviews: dict[str, dict[str, Any]],
) -> dict[str, str]:
    completed: list[tuple[str, dict[str, Any]]] = []
    for key in batch["selected_review_keys"]:
        review = reviews.get(key)
        if review and review.get("status") == "completed":
            completed.append((key, review))
    if not completed:
        return {}
    grade_priority = {"高": 3, "中": 2, "低": 1}
    completed.sort(
        key=lambda pair: (
            -grade_priority.get(pair[1].get("grade"), 0),
            -len(pair[1].get("agreements", [])),
            len(pair[1].get("conflicts", [])),
            len(pair[1].get("unknowns", [])),
            pair[0],
        )
    )
    grades = ["高", "中", "低"]
    return {key: grades[index] for index, (key, _) in enumerate(completed)}


def response_for_batch(
    batch: dict[str, Any], viewer_owner: str, can_confirm: bool
) -> dict[str, Any]:
    state, progress, reviews = _review_progress(batch)
    normalized_grades = _unique_grade_map(batch, reviews) if state == "completed" else {}
    model_state = vlm_service.model_status() if progress["pending"] else None
    if progress["pending"] and not model_state["available"]:
        pending_keys = [
            key for key in batch["selected_review_keys"]
            if reviews.get(key, {}).get("status") == "pending"
        ]
        database.fail_pending_vlm_reviews(
            pending_keys,
            model_state["error"] or "本机 Qwen 服务暂不可用",
        )
        state, progress, reviews = _review_progress(batch)
    results: list[dict[str, Any]] = []
    for stored in batch["results"]:
        result = dict(stored)
        record = dict(result["record"])
        # 联系方式按查看者自己的确认反馈逐方开放。
        # 当前记录的发布者确认后，可以看到候选方的联系方式。
        # 候选方仍需在自己的记录中确认，才会看到当前记录发布者的联系方式。
        if can_confirm and database.feedback_for_pair(batch["source_id"], record["id"]) == "match":
            feedback_record = database.get_record(record["id"])
            if feedback_record:
                record["contact"] = feedback_record.get("contact", "")
        result["record"] = record
        result["score"] = result["base_score"]
        if result["base_rank"] <= REVIEW_LIMIT:
            review_key = next(
                (
                    key for key in batch["selected_review_keys"]
                    if (review := reviews.get(key)) is not None
                    and review["lost_id"] in {batch["source_id"], record["id"]}
                    and review["found_id"] in {batch["source_id"], record["id"]}
                ),
                None,
            )
            review = reviews.get(review_key) if review_key else None
            result["review_state"] = review.get("status", "pending") if review else "pending"
            normalized_grade = normalized_grades.get(review_key) if review else None
            result["raw_grade"] = review.get("grade") if review else None
            result["grade"] = normalized_grade
            # A relative Top-3 grade must not hide weak initial evidence.
            if result["base_score"] < matching.WEAK_EVIDENCE_THRESHOLD:
                result["status"] = matching.WEAK_EVIDENCE_LABEL
            elif normalized_grade:
                result["status"] = "AI复核 · " + normalized_grade
            result["bonus_points"] = (
                vlm_service.GRADE_POINTS[normalized_grade]
                if normalized_grade else None
            )
            result["final_score"] = (
                0.9 * result["base_score"] + result["bonus_points"] / 100
                if result["bonus_points"] is not None else None
            )
            if review and review.get("status") == "completed":
                result["review"] = {
                    "grade": normalized_grade,
                    "raw_grade": review["grade"],
                    "bonus_points": result["bonus_points"],
                    "raw_bonus_points": review["bonus_points"],
                    "agreements": review["agreements"],
                    "conflicts": review["conflicts"],
                    "unknowns": review["unknowns"],
                    "summary": review["summary"],
                }
                result["conflicts"] = list(review["conflicts"])
                result["reasons"] = list(review["agreements"])
                result["uncertainty_reason"] = ""
            elif review and review.get("status") == "failed":
                result["review_error"] = review.get("error", "")
        else:
            result["review_state"] = "not_selected"
            result["grade"] = None
            result["bonus_points"] = 0
            result["final_score"] = 0.9 * result["base_score"]
            result["review"] = None
        result["feedback"] = database.feedback_for_pair(batch["source_id"], record["id"])
        result["confirmed"] = database.pair_is_confirmed(batch["source_id"], record["id"])
        result["reverse_confirmed"] = database.feedback_for_pair(record["id"], batch["source_id"]) == "match"
        results.append(result)

    if state == "completed":
        results.sort(key=lambda result: (-result["final_score"], result["base_rank"]))
        for rank, result in enumerate(results, start=1):
            result["final_rank"] = rank
            result["score"] = result["final_score"]
    else:
        results.sort(key=lambda result: result["base_rank"])

    return {
        "source_id": batch["source_id"],
        "batch_id": batch["batch_id"],
        "batch_state": state,
        "progress": progress,
        "can_confirm": can_confirm,
        "results": results,
    }


def process_review_worker(stop_event: threading.Event) -> None:
    while not stop_event.is_set():
        if not vlm_service.model_status()["available"]:
            stop_event.wait(5)
            continue
        job = database.claim_next_vlm_review()
        if job is None:
            stop_event.wait(0.35)
            continue
        try:
            lost = database.get_record(job["lost_id"])
            found = database.get_record(job["found_id"])
            if not lost or not found or lost["status"] != "open" or found["status"] != "open":
                raise RuntimeError("记录已关闭，取消本次 AI 复核")
            review_key, digest, lost_id, found_id = vlm_service.pair_review_identity(lost, found)
            if (
                review_key != job["review_key"]
                or digest != job["input_digest"]
                or lost_id != job["lost_id"]
                or found_id != job["found_id"]
            ):
                raise RuntimeError("记录内容已变化，本次复核结果已作废")
            review = vlm_service.review_records(lost, found)
            database.save_vlm_review({
                **job,
                **review,
                "status": "completed",
                "attempts": job["attempts"],
                "error": "",
            })
        except Exception as exc:
            database.save_vlm_review({
                **job,
                "status": "failed",
                "grade": None,
                "bonus_points": None,
                "agreements": [],
                "conflicts": [],
                "unknowns": [],
                "summary": "",
                "error": f"{type(exc).__name__}: {str(exc)}"[:400],
                "attempts": job["attempts"],
            })


def start_review_worker() -> None:
    global WORKER_STARTED
    with WORKER_LOCK:
        if WORKER_STARTED:
            return
        stop_event = threading.Event()
        worker = threading.Thread(
            target=process_review_worker,
            args=(stop_event,),
            name="qwen-review-worker",
            daemon=True,
        )
        worker.start()
        WORKER_STARTED = True

