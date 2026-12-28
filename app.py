from __future__ import annotations

import json
import os
from datetime import date, datetime, time
from pathlib import Path
from urllib.request import Request, urlopen

import streamlit as st

import database
import matching
import seed_data
import vlm_service


SHARED_ENGINE = os.environ.get("SHIJIAN_SHARED_SERVICE") == "1"


def mobile_api(path: str, *, timeout: int = 3, method: str = "GET") -> dict:
    request = Request(f"http://127.0.0.1:8765/api/{path}", method=method)
    with urlopen(request, timeout=timeout) as response:
        return json.load(response)


def engine_summary() -> dict:
    if SHARED_ENGINE:
        try:
            return mobile_api("health")["models"]
        except OSError:
            return {**matching.model_summary(), "mode": "服务未连接", "status": "共享匹配服务暂未连接"}
    return matching.model_summary()


st.set_page_config(
    page_title="拾见 · 校园失物招领",
    page_icon="◈",
    layout="wide",
    initial_sidebar_state="expanded",
)

database.initialize()
seed_data.ensure_demo_records()

if "page_redirect" in st.session_state:
    st.session_state["navigation_page"] = st.session_state.pop("page_redirect")

if st.session_state.pop("publish_reset_pending", False):
    for key in (
        "publish_title", "publish_color", "publish_distinctive",
        "publish_campus", "publish_location", "publish_date",
        "publish_time", "publish_contact", "publish_description",
        "publish_image", "publish_extraction", "publish_suggestions_pending",
    ):
        st.session_state.pop(key, None)

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Noto+Sans+SC:wght@400;500;600;700&display=swap');
    :root { --ink:#172b27; --muted:#64736e; --line:#dce5df; --paper:#f5f8f5; --green:#16745b; --mint:#d8eee3; --coral:#dc725d; --gold:#d49b45; }
    html, body, [class*="css"] { font-family:'DM Sans','Noto Sans SC',sans-serif; color:var(--ink); }
    .stApp, .stApp p, .stApp label, .stApp [data-testid="stMarkdownContainer"], .stApp [data-testid="stMarkdownContainer"] p, .stApp [data-testid="stCaptionContainer"] { color:var(--ink) !important; }
    [data-testid="stHeader"] { background:var(--paper); }
    .stApp { background:var(--paper); }
    [data-testid="stSidebar"] { background:#edf3ed; border-right:1px solid var(--line); }
    [data-testid="stSidebar"] > div { padding-top:1.3rem; }
    .brand { display:flex; align-items:center; gap:12px; padding:10px 10px 24px; }
    .brand-mark { display:grid; place-items:center; width:42px; height:42px; border-radius:13px; background:var(--green); color:white; font-size:24px; }
    .brand-name { font-size:20px; font-weight:700; line-height:1.1; }
    .brand-sub { margin-top:4px; color:var(--muted); font-size:11px; }
    .eyebrow { color:var(--green); font-size:12px; font-weight:700; letter-spacing:1.2px; text-transform:uppercase; }
    .page-title { font-size:30px; line-height:1.18; font-weight:700; margin:4px 0 7px; }
    .page-subtitle { color:var(--muted); font-size:14px; margin-bottom:24px; }
    .section-label { font-size:16px; font-weight:700; margin:8px 0 12px; }
    .metric { background:#fff; border:1px solid var(--line); border-radius:8px; padding:16px 18px; min-height:92px; }
    .metric-label { color:var(--muted); font-size:12px; }
    .metric-value { color:var(--ink); font-size:25px; font-weight:700; margin-top:5px; }
    .record { background:#fff; border:1px solid var(--line); border-radius:8px; padding:15px; margin:0 0 12px; }
    .record-title { font-size:16px; font-weight:700; margin-bottom:5px; }
    .record-meta { color:var(--muted); font-size:12px; line-height:1.7; }
    .score-label { color:var(--green); font-size:24px; font-weight:700; text-align:right; }
    .status-strong { display:inline-block; padding:4px 8px; border-radius:4px; background:#dff2e7; color:#176344; font-size:12px; font-weight:700; }
    .status-check { display:inline-block; padding:4px 8px; border-radius:4px; background:#fff0d8; color:#8b5a11; font-size:12px; font-weight:700; }
    .status-none { display:inline-block; padding:4px 8px; border-radius:4px; background:#eef0ef; color:#58635f; font-size:12px; font-weight:700; }
    .info-strip { border-left:3px solid var(--green); background:#e7f1eb; padding:11px 14px; border-radius:0 6px 6px 0; color:#34574a; font-size:13px; margin:10px 0 18px; }
    .model-box { border:1px solid var(--line); background:#fff; border-radius:8px; padding:14px 15px; margin:14px 0; }
    .small-note { color:var(--muted); font-size:12px; }
    div.stButton > button, div.stFormSubmitButton > button { border-radius:6px; font-weight:600; }
    div.stButton > button[kind="primary"], div.stFormSubmitButton > button[kind="primary"] { background:var(--green); border-color:var(--green); }
    [data-testid="stMetric"] { background:white; padding:14px; border:1px solid var(--line); border-radius:8px; }
    [data-testid="stMetricValue"] { font-size:25px; }
    [data-testid="stVerticalBlockBorderWrapper"] { border-radius:8px; }
    .stTabs [data-baseweb="tab-list"] { gap:18px; }
    .stTabs [data-baseweb="tab"] { height:44px; }
    @media (max-width: 700px) {
      .page-title { font-size:25px; }
      .page-subtitle { margin-bottom:16px; }
      [data-testid="stHorizontalBlock"] { flex-wrap:wrap; }
      [data-testid="column"] { min-width:min(100%, 280px) !important; }
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def image_path(record: dict) -> Path | None:
    path = record.get("image_path")
    if not path:
        return None
    target = database.ROOT / path
    return target if target.exists() else None


def status_chip(status: str) -> str:
    if status == "较可能匹配" or status.startswith("AI复核 · 高"):
        css = "status-strong"
    elif status in {"需要确认", matching.WEAK_EVIDENCE_LABEL} or status.startswith("AI复核 · 中"):
        css = "status-check"
    elif status.startswith("AI复核 · 低"):
        css = "status-none"
    else:
        css = "status-none"
    return f'<span class="{css}">{status}</span>'


def clear_match_results() -> None:
    st.session_state["match_results"] = []
    st.session_state["match_source_id"] = None
    st.session_state["match_batch_id"] = None
    st.session_state["match_batch_state"] = "empty"
    st.session_state["match_progress"] = {}


def page_header(kicker: str, title: str, subtitle: str) -> None:
    st.markdown(f'<div class="eyebrow">{kicker}</div><div class="page-title">{title}</div><div class="page-subtitle">{subtitle}</div>', unsafe_allow_html=True)


def render_record_card(record: dict, show_contact: bool = False) -> None:
    image = image_path(record)
    left, right = st.columns([1, 2.2], gap="medium")
    with left:
        if image:
            st.image(str(image), width="stretch")
        else:
            st.markdown("<div class='record'>暂无图片</div>", unsafe_allow_html=True)
    with right:
        direction = "寻物" if record["direction"] == "lost" else "拾获"
        item_type = record.get("category")
        item_meta = " · ".join(value for value in (direction, item_type, record.get("color") or "颜色未填") if value)
        location = record.get("location") or "具体地点未提供"
        st.markdown(f"<div class='record-title'>{record['title']}</div><div class='record-meta'>{item_meta}<br>{record['campus']} · {location}<br>{record['happened_at']}</div>", unsafe_allow_html=True)
        if record.get("description"):
            st.write(record["description"])
        if record.get("distinctive"):
            st.caption(f"显著特征 · {record['distinctive']}")
        if show_contact and record.get("contact"):
            st.success(f"已获双方确认 · 联系方式：{record['contact']}")


def model_sidebar() -> None:
    state = engine_summary()
    st.markdown("<div class='model-box'>", unsafe_allow_html=True)
    st.markdown("**匹配引擎**")
    st.caption(state["status"])
    st.caption(f"图片：{state['image_status']} · 文字：{state['text_status']}")
    st.caption(f"主体：{state['detector_status']} · 视觉特征：{state['dino_status']}")
    if state.get("vlm"):
        vlm = state["vlm"]
        vlm_text = {
            "ready": "Qwen3-VL 已就绪",
            "model_missing": "Qwen3-VL 模型未下载",
            "offline": "Ollama 未连接",
            "binary_missing": "Ollama 程序未找到",
            "downloading_required": "Qwen3-VL 等待下载",
        }.get(vlm.get("state"), "Qwen3-VL 状态未知")
        st.caption(vlm_text)
    if SHARED_ENGINE:
        if st.button("刷新模型状态", width="stretch"):
            st.rerun()
        if state["mode"] in {"演示模式", "部分预训练模型"} and state.get("error"):
            if st.button("重试加载预训练模型", width="stretch"):
                try:
                    with st.spinner("正在加载本地模型"):
                        mobile_api("models/reload", timeout=600, method="POST")
                    clear_match_results()
                    st.rerun()
                except OSError:
                    st.error("共享匹配服务暂时不可用。")
        st.markdown("</div>", unsafe_allow_html=True)
        return
    if state["mode"] in {"演示模式", "部分预训练模型"}:
        st.caption(f"图片：{state['image_status']}　·　文字：{state['text_status']}")
        if state["mode"] == "演示模式":
            st.caption("演示特征不代表预训练模型结果。")
            if state.get("error"):
                st.caption(state["error"][:500])
        if st.button("加载/重试预训练模型", width="stretch", help="加载项目缓存中的 Chinese-CLIP 和 BGE-M3 权重"):
            with st.spinner("正在加载本地 Chinese-CLIP 和 BGE-M3 模型，首次加载需要一些时间"):
                success, detail = matching.load_pretrained_models()
            clear_match_results()
            if success:
                st.success(detail)
            elif matching.STATE.mode == "部分预训练模型":
                st.warning(matching.STATE.status)
                if matching.STATE.error:
                    st.caption(matching.STATE.error[:500])
            else:
                st.error("模型未能加载，系统继续使用演示模式")
                st.caption(detail[:500])
            st.rerun()
    else:
        st.caption(f"图片：{state['image_status']}　·　文字：{state['text_status']}")
        st.caption(f"设备：{state['device'].upper()}")
        if st.button("切换到演示模式", width="stretch"):
            matching.STATE = matching.ModelState()
            clear_match_results()
            st.rerun()
    st.markdown("</div>", unsafe_allow_html=True)


def home_page() -> None:
    records = database.list_records()
    lost = sum(record["direction"] == "lost" and record["status"] == "open" for record in records)
    found = sum(record["direction"] == "found" and record["status"] == "open" for record in records)
    feedback_total, feedback_matches = database.feedback_counts()
    page_header("CAMPUS LOST & FOUND", "让每件失物都有线索", "发布照片和特征，系统从另一侧记录中寻找可能匹配项。")
    cols = st.columns(3, gap="small")
    for col, label, value in zip(cols, ("待寻物品", "待认领拾获物", "已提交匹配反馈"), (lost, found, feedback_total)):
        with col:
            st.markdown(f"<div class='metric'><div class='metric-label'>{label}</div><div class='metric-value'>{value}</div></div>", unsafe_allow_html=True)
    st.markdown("<div class='info-strip'>系统展示候选和证据。任一方确认后可查看对方联系方式，另一方确认后才会看到自己的联系方式。</div>", unsafe_allow_html=True)
    st.markdown("<div class='section-label'>开始使用</div>", unsafe_allow_html=True)
    steps = st.columns(3, gap="small")
    step_content = [
        ("01", "发布记录", "在左侧导航选择“发布记录”，填写物品信息并上传照片。"),
        ("02", "查看候选", "进入“智能匹配”，选择刚发布的记录，点击“查找匹配候选”。"),
        ("03", "确认结果", "查看相似点和冲突项，选择“确认可能匹配”或“不匹配”。"),
    ]
    for column, (number, title, description) in zip(steps, step_content):
        with column:
            st.markdown(f"<div class='record'><div class='eyebrow'>{number}</div><div class='record-title'>{title}</div><div class='record-meta'>{description}</div></div>", unsafe_allow_html=True)
    left, right = st.columns([1.3, 1], gap="large")
    with left:
        st.markdown("<div class='section-label'>常见物品</div>", unsafe_allow_html=True)
        common_items = [("🎧", "蓝牙耳机", "耳机"), ("💳", "校园卡", "校园卡"), ("🔑", "钥匙", "钥匙"), ("📱", "手机", "手机"), ("☂️", "雨伞", "雨伞"), ("🥤", "水杯", "水杯"), ("🔋", "充电宝", "充电宝"), ("🖱️", "鼠标", "鼠标")]
        common_cols = st.columns(4, gap="small")
        for column, (icon, name, keyword) in zip(common_cols * 2, common_items):
            with column:
                if st.button(f"{icon} {name}", key=f"common-{name}", width="stretch"):
                    st.session_state["home_query"] = keyword
                    st.rerun()
        home_query = st.session_state.get("home_query", "")
        st.markdown("<div class='section-label'>最近发布</div>", unsafe_allow_html=True)
        if home_query:
            st.caption(f"正在查看与“{home_query}”相关的近期记录")
            if st.button("查看全部", key="clear-home-query"):
                st.session_state.pop("home_query", None)
                st.rerun()
        origin_filter = st.radio("记录类型", ["全部", "寻物", "拾获"], horizontal=True, key="home-direction")
        direction = {"寻物": "lost", "拾获": "found"}.get(origin_filter)
        recent = [
            record for record in records
            if record["status"] == "open" and (not direction or record["direction"] == direction)
        ]
        if home_query:
            recent = [record for record in recent if home_query.lower() in (record.get("title", "") + record.get("description", "")).lower()]
        recent = recent[:4]
        if not recent:
            st.info("还没有符合条件的记录。")
        for record in recent:
            with st.container(border=True):
                render_record_card(record)
    with right:
        st.markdown("<div class='section-label'>当前匹配能力</div>", unsafe_allow_html=True)
        st.markdown("""
        <div class="record">
          <div class="record-title">照片外观</div>
          <div class="record-meta">对物品照片编码，召回外观相近的记录。</div>
        </div>
        <div class="record">
          <div class="record-title">中文描述</div>
          <div class="record-meta">比较品类、颜色、品牌和显著特征等语义信息。</div>
        </div>
        <div class="record">
          <div class="record-title">时间与地点</div>
          <div class="record-meta">合并记录时空信息，提示一致之处和明显冲突。</div>
        </div>
        """, unsafe_allow_html=True)
        state = engine_summary()
        st.caption(f"当前状态：{state['mode']} · 反馈已记录 {feedback_matches} 条确认匹配")


def publish_page() -> None:
    page_header("NEW RECORD", "发布一条记录", "填写物品信息，发布后系统会为你查找另一侧的记录。")
    st.caption("物品类别与名称、描述、联系方式为必填。照片、颜色、具体地点、显著特征可选。任一方未填写具体地点或显著特征时，对应项计满分的一半。")
    pending_suggestions = st.session_state.pop("publish_suggestions_pending", None)
    if pending_suggestions:
        for field in ("title", "color", "distinctive", "description"):
            key = f"publish_{field}"
            if not st.session_state.get(key, "").strip() and pending_suggestions.get(field):
                st.session_state[key] = pending_suggestions[field]
    previous_extraction = st.session_state.get("publish_extraction")
    current_upload = st.session_state.get("publish_image")
    if previous_extraction:
        try:
            current_digest = vlm_service._normalized_image(current_upload.getvalue())[1] if current_upload else ""
        except Exception:
            current_digest = ""
        if not current_digest or current_digest != previous_extraction.get("image_digest"):
            st.session_state.pop("publish_extraction", None)

    direction_label = st.segmented_control(
        "记录类型", ["我丢了东西", "我捡到了东西"],
        default=st.session_state.get("record_direction", "我丢了东西"),
        key="record_direction", selection_mode="single", required=True,
    )
    col_a, col_b = st.columns(2)
    with col_a:
        title = st.text_input("物品类别与名称", placeholder="例如：钢笔", key="publish_title")
        color = st.text_input("主要颜色", placeholder="例如：深灰色", key="publish_color")
        distinctive = st.text_input("显著特征（选填）", placeholder="贴纸、挂件、划痕、破损位置等", key="publish_distinctive")
    with col_b:
        campus = st.selectbox("校区", ["北校区", "南校区", "东校区", "其他"], key="publish_campus")
        location = st.text_input("具体地点（选填）", placeholder="例如：图书馆一层东侧阅览区", key="publish_location")
        event_date = st.date_input("遗失或拾获日期", value=date.today(), max_value=date.today(), key="publish_date")
        event_time = st.time_input("大致时间", value=time(12, 0), key="publish_time")
        contact = st.text_input("联系方式", placeholder="对方确认匹配后展示给对方", key="publish_contact")
    description = st.text_area("补充描述", placeholder="描述物品的形状、品牌、型号或其他有助区分的信息", height=90, key="publish_description")
    image = st.file_uploader("物品照片", type=["jpg", "jpeg", "png", "webp"], key="publish_image")
    identify_col, submit_col = st.columns(2)
    with identify_col:
        identify = st.button("AI 识别物品特征", width="stretch", disabled=image is None)
    with submit_col:
        submitted = st.button("发布并查找匹配", type="primary", width="stretch")
    if identify and image:
        try:
            import vlm_service
            with st.spinner("正在调用本地 Qwen 识别照片"):
                extracted = vlm_service.extract_features(image.getvalue())
            suggestions = extracted["suggestions"]
            st.session_state["publish_extraction"] = extracted
            st.session_state["publish_suggestions_pending"] = suggestions
            st.success("AI 识别结果已填入，请检查并修改后发布。")
            st.rerun()
        except Exception as exc:
            st.error(f"AI 识别失败：{exc}")
    if submitted:
        directions = {"我丢了东西": "lost", "我捡到了东西": "found"}
        direction = directions.get(direction_label)
        if direction is None:
            st.error("请先选择“我丢了东西”或“我捡到了东西”。")
        elif not title.strip() or not description.strip() or not contact.strip():
            st.error("请填写物品类别与名称、描述和联系方式。")
        else:
            image_file = database.save_image(image.getvalue(), image.name) if image else None
            extracted = st.session_state.pop("publish_extraction", None)
            visual_attributes = None
            image_digest = ""
            if image:
                import vlm_service
                image_digest = vlm_service._normalized_image(image.getvalue())[1]
            if extracted and image_digest == extracted.get("image_digest"):
                visual_attributes = {
                    "image_digest": extracted["image_digest"],
                    "model_tag": extracted["model_tag"],
                    "prompt_version": extracted["prompt_version"],
                    "suggestions": extracted["suggestions"],
                    "confirmed_fields": {
                        "title": title.strip(), "color": color.strip(),
                        "distinctive": distinctive.strip(), "description": description.strip(),
                    },
                }
            record_id = database.create_record({
                "direction": direction,
                "category": "",
                "title": title.strip(),
                "description": description.strip(),
                "color": color.strip(),
                "distinctive": distinctive.strip(),
                "happened_at": datetime.combine(event_date, event_time).isoformat(timespec="minutes"),
                "campus": campus,
                "location": location.strip(),
                "contact": contact.strip(),
                "image_path": image_file,
                "status": "open",
                "visual_attributes": visual_attributes,
            })
            st.session_state["selected_record_id"] = record_id
            st.session_state["page_redirect"] = "智能匹配"
            st.session_state["publish_reset_pending"] = True
            st.rerun()


def match_page() -> None:
    page_header("MATCH REVIEW", "智能匹配", "查看两侧证据和冲突项，再由用户确认是否匹配。")
    open_records = [record for record in database.list_records(status="open")]
    if not open_records:
        st.info("没有待匹配记录。")
        return
    ids = [record["id"] for record in open_records]
    selected = st.session_state.get("selected_record_id")
    default_index = ids.index(selected) if selected in ids else 0
    selected_id = st.selectbox(
        "选择一条失物或拾获记录",
        ids,
        index=default_index,
        format_func=lambda record_id: next(f"{'寻物' if r['direction'] == 'lost' else '拾获'} · {r['title']} · #{r['id']}" for r in open_records if r["id"] == record_id),
        key="match_record_select",
        on_change=clear_match_results,
    )
    source = next(record for record in open_records if record["id"] == selected_id)
    matching_col, side_col = st.columns([1.7, 1], gap="large")
    with side_col:
        st.markdown("<div class='section-label'>当前记录</div>", unsafe_allow_html=True)
        with st.container(border=True):
            render_record_card(source)
        if not source.get("image_path"):
            st.warning("这条记录没有照片，图片项计 0 分。")
    with matching_col:
        if st.button("查找匹配候选", type="primary", width="stretch"):
            with st.spinner("正在比较照片、文字和时空信息"):
                try:
                    if SHARED_ENGINE:
                        match_data = mobile_api(f"records/{selected_id}/matches", timeout=600)
                        results = match_data["results"]
                        st.session_state["match_batch_id"] = match_data.get("batch_id")
                        st.session_state["match_batch_state"] = match_data.get("batch_state", "empty")
                        st.session_state["match_progress"] = match_data.get("progress", {})
                    else:
                        results = matching.match_record(source, database.list_records(), limit=6)
                        st.session_state["match_batch_id"] = None
                        st.session_state["match_batch_state"] = "local"
                    st.session_state["match_results"] = results
                    st.session_state["match_source_id"] = selected_id
                except OSError:
                    clear_match_results()
                    st.error("共享匹配服务暂时不可用。请检查拾见启动窗口。")
        has_run_for_selection = st.session_state.get("match_source_id") == selected_id
        results = st.session_state.get("match_results", []) if has_run_for_selection else []
        shared_review = has_run_for_selection and st.session_state.get("match_batch_id")
        if shared_review:
            batch_state = st.session_state.get("match_batch_state", "pending")
            progress = st.session_state.get("match_progress", {})
            if batch_state == "pending" or batch_state == "partial":
                st.info(
                    f"AI 复核中 · 已完成 {progress.get('completed', 0)} / {progress.get('total', 0)}"
                )
                if st.button("刷新 AI 复核", key=f"refresh-review-{selected_id}", width="stretch"):
                    batch_id = st.session_state["match_batch_id"]
                    match_data = mobile_api(f"reviews/{batch_id}", timeout=600)
                    st.session_state["match_results"] = match_data["results"]
                    st.session_state["match_batch_state"] = match_data["batch_state"]
                    st.session_state["match_progress"] = match_data.get("progress", {})
                    st.rerun()
            elif batch_state == "failed":
                st.warning("Qwen 复核不可用或复核失败，当前显示第二阶段初排分，可检查侧栏模型状态并重试。")
        if not results:
            if has_run_for_selection:
                st.info("暂未找到可靠候选。补充照片、显著特征、时间或地点后可以重新匹配。")
            else:
                st.info("选择记录后开始匹配。没有可靠候选时，系统会保留不确定状态。")
        for rank, result in enumerate(results, start=1):
            candidate = result["record"]
            with st.container(border=True):
                score_col, card_col = st.columns([0.34, 2.2], gap="small")
                with score_col:
                    score_label = "最终分 / 100" if result.get("review_state") == "completed" else "初排分 / 100"
                    score_value = result.get("score", result.get("base_score", 0.0))
                    st.markdown(f"<div class='score-label'>{score_value * 100:.0f}</div><div class='record-meta'>{score_label}</div>", unsafe_allow_html=True)
                with card_col:
                    status_html = "" if str(result.get("status", "")).startswith("AI复核") else status_chip(result["status"])
                    st.markdown(f"<div class='record-title'>候选 {rank} · {candidate['title']}</div>{status_html}", unsafe_allow_html=True)
                    candidate_type = candidate.get("category") or candidate["title"]
                    candidate_location = candidate.get("location") or "具体地点未提供"
                    st.caption(f"{candidate_type} · {candidate['campus']} · {candidate_location} · {candidate['happened_at']}")
                image_col, detail_col = st.columns([1, 2], gap="medium")
                with image_col:
                    candidate_image = image_path(candidate)
                    if candidate_image:
                        st.image(str(candidate_image), width="stretch")
                with detail_col:
                    st.write(candidate["description"])
                    review = result.get("review")
                    if review and result.get("review_state") == "completed":
                        if review.get("agreements"):
                            st.success("AI 相符证据：" + "、".join(review["agreements"]))
                        if review.get("conflicts"):
                            st.warning("AI 需要核对：" + "、".join(review["conflicts"]))
                        if review.get("unknowns"):
                            st.info("AI 无法判断：" + "、".join(review["unknowns"]))
                        if review.get("summary"):
                            st.info("AI 复核意见：" + review["summary"])
                    elif result.get("review_state") == "not_selected":
                        st.caption("未进入初排前三 · 千问加分 0 · 最终分按初排分 × 90% 计算")
                    elif result.get("review_state") in {"failed", "pending", "running"}:
                        st.caption("AI 复核失败，显示第二阶段分项与规则提示" if result["review_state"] == "failed" else "等待 AI 复核结果")
                    if result["image_score"] is not None:
                        st.caption(
                            f"图片 {result['image_score']:.0%}　·　文字 {result['text_score']:.0%}"
                            f"　·　颜色 {result.get('color_score', result['attribute_score']):.0%}　·　时空 {result['context_score']:.0%}"
                        )
                    else:
                        st.caption(
                            f"文字 {result['text_score']:.0%}"
                            f"　·　颜色 {result.get('color_score', result['attribute_score']):.0%}"
                            f"　·　时空 {result['context_score']:.0%}　·　未同时提供照片"
                        )
                    if not review and result.get("review_state") != "pending" and result["reasons"]:
                        st.success("相符信息：" + "、".join(dict.fromkeys(result["reasons"])))
                    if not review and result.get("review_state") != "pending" and result["conflicts"]:
                        unique_conflicts = list(dict.fromkeys(result["conflicts"]))
                        missing_fields = [
                            label for label in ("具体地点未提供", "显著特征未提供")
                            if label in unique_conflicts
                        ]
                        other_conflicts = [
                            conflict for conflict in unique_conflicts
                            if conflict not in {"具体地点未提供", "显著特征未提供"}
                        ]
                        displayed_conflicts = []
                        if missing_fields:
                            displayed_conflicts.append("，".join(missing_fields))
                        displayed_conflicts.extend(other_conflicts)
                        st.warning("需要核对：" + "、".join(displayed_conflicts))
                    if not review and result.get("review_state") != "pending" and result["uncertainty_reason"]:
                        st.caption(result["uncertainty_reason"])
                    feedback = database.feedback_for_pair(source["id"], candidate["id"])
                    reverse_feedback = database.feedback_for_pair(candidate["id"], source["id"])
                    if feedback == "match":
                        current_candidate = database.get_record(candidate["id"])
                        st.success(f"你已确认，对方联系方式：{current_candidate['contact']}")
                    action_col, reject_col, state_col = st.columns([1.05, 1, 1.5])
                    with action_col:
                        if feedback != "match" and st.button("确认可能匹配", key=f"match-{source['id']}-{candidate['id']}"):
                            database.save_feedback(source["id"], candidate["id"], "match")
                            st.rerun()
                    with reject_col:
                        if st.button("不匹配", key=f"reject-{source['id']}-{candidate['id']}"):
                            database.save_feedback(source["id"], candidate["id"], "not_match")
                            st.session_state["match_results"] = []
                            st.rerun()
                    with state_col:
                        if feedback == "match" and reverse_feedback == "match":
                            st.caption("双方均已确认")
                        elif feedback == "match":
                            st.caption("对方尚未确认自己的记录")
                        elif reverse_feedback == "match":
                            st.caption("对方已确认，你可以核实后确认")
                        else:
                            st.caption("确认后即可查看对方联系方式")
        if results:
            st.download_button(
                "导出本次候选 JSON",
                data=matching.export_results_json(source, results),
                file_name=f"matches-{source['id']}.json",
                mime="application/json",
            )


def records_page() -> None:
    page_header("RECORDS", "记录管理", "查看记录状态。匹配反馈会用于过滤已排除的候选。")
    records = database.list_records()
    filter_label = st.radio("显示范围", ["全部", "寻物", "拾获", "待处理"], horizontal=True)
    direction = {"寻物": "lost", "拾获": "found"}.get(filter_label)
    status = "open" if filter_label == "待处理" else None
    visible = database.list_records(direction=direction, status=status)
    st.caption(f"共 {len(visible)} 条 · 寻物 {sum(r['direction'] == 'lost' for r in visible)} · 拾获 {sum(r['direction'] == 'found' for r in visible)}")
    for record in visible:
        with st.container(border=True):
            render_record_card(record)
            action_label = "标记已找回" if record["direction"] == "lost" else "标记已认领"
            if record["status"] == "open" and st.button(action_label, key=f"close-{record['id']}"):
                database.set_record_status(record["id"], "closed")
                st.rerun()
            elif record["status"] != "open":
                st.caption("此记录已结束")


with st.sidebar:
    st.markdown("<div class='brand'><div class='brand-mark'>◈</div><div><div class='brand-name'>拾见</div><div class='brand-sub'>CAMPUS LOST & FOUND</div></div></div>", unsafe_allow_html=True)
    nav = st.radio("导航", ["首页", "发布记录", "智能匹配", "记录管理"], label_visibility="collapsed", key="navigation_page")
    model_sidebar()
    st.markdown("<div class='small-note'>记录仅用于当前设备上的课程演示。</div>", unsafe_allow_html=True)

if nav == "首页":
    home_page()
elif nav == "发布记录":
    publish_page()
elif nav == "智能匹配":
    match_page()
else:
    records_page()
