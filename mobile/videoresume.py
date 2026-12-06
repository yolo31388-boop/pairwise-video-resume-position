"""视频记忆播放位置。

修复要点：
- 进度按周期落盘：播放中周期性持久化，退出后从最近落盘位置恢复，不再回到第一秒。
- 多端按时间戳合并：同一部剧在手机/电视上的进度按 updated_at 取最新，避免互相覆盖。
- 片尾按阈值判定：观看比例超过阈值（或剩余不足若干秒）才记为已看完，手动拖到片尾不误判。
- 切码率按秒对齐：切换清晰度时把进度对齐到秒边界，避免进度归零。
- 记录按账号存储：观看记录挂在账号下而非本地缓存，清理缓存不丢记录。
- 恢复按最近位置：多端记录合并后从最近一次播放位置续播。
"""

from __future__ import annotations

import json
import time

DEFAULT_SAVE_INTERVAL = 5.0   # 秒：周期落盘间隔
DEFAULT_END_THRESHOLD = 0.95  # 片尾阈值：观看比例达到 95% 视为看完
MIN_END_REMAINING = 30.0      # 秒：或剩余不足 30 秒视为看完
RECORD_FIELDS = ("account", "video_id", "position", "duration", "updated_at", "device", "finished")


# ---------------------------------------------------------------- 工具

def _now():
    return time.time()


def _as_number(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _as_record(value):
    """把宽松输入规整成记录 dict；非 dict 输入视为 position 秒数。"""
    if isinstance(value, dict):
        rec = dict(value)
    else:
        rec = {"position": _as_number(value, 0.0)}
    rec.setdefault("position", 0.0)
    rec["position"] = _as_number(rec.get("position"), 0.0)
    if rec.get("duration") is not None:
        rec["duration"] = _as_number(rec.get("duration"), 0.0)
    rec.setdefault("updated_at", 0.0)
    rec["updated_at"] = _as_number(rec.get("updated_at"), 0.0)
    rec.setdefault("finished", False)
    return rec


def _as_records(value):
    if value is None:
        return []
    if isinstance(value, dict):
        # 允许 {video_id: record} 形式的表
        if all(isinstance(v, dict) for v in value.values()) and value:
            return [_as_record(v) for v in value.values()]
        return [_as_record(value)]
    if isinstance(value, (list, tuple)):
        return [_as_record(v) for v in value]
    return [_as_record(value)]


# ---------------------------------------------------------------- 核心修复

def vrs_periodic_save(state=None, interval=DEFAULT_SAVE_INTERVAL, now=None):
    """进度按周期落盘。

    输入 state: {"position", "last_saved_at", "dirty"}；距上次落盘超过
    interval 且进度有变化时返回 save=True 并给出应写入的快照。
    """
    st = _as_record(state)
    now = _now() if now is None else _as_number(now, _now())
    interval = _as_number(interval, DEFAULT_SAVE_INTERVAL)
    last_saved_at = _as_number(st.get("last_saved_at"), 0.0)
    dirty = bool(st.get("dirty", st["position"] > 0))
    due = dirty and (now - last_saved_at) >= interval
    snapshot = {
        "save": due,
        "position": st["position"],
        "saved_at": now if due else last_saved_at,
        "interval": interval,
    }
    return snapshot


def vrs_multidevice_merge(records=None):
    """多端按时间戳合并：同一 video_id 保留 updated_at 最新的记录。

    返回 {video_id: record}；updated_at 相同则取 position 更大者，保证确定性。
    """
    merged = {}
    for rec in _as_records(records):
        key = rec.get("video_id") or rec.get("id") or "default"
        cur = merged.get(key)
        if cur is None or (rec["updated_at"], rec["position"]) >= (cur["updated_at"], cur["position"]):
            merged[key] = rec
    return merged


def vrs_end_threshold(position=None, duration=None, threshold=DEFAULT_END_THRESHOLD):
    """片尾按阈值判定：观看比例 >= threshold 或剩余 <= MIN_END_REMAINING 秒。

    手动拖到片尾后退出，position 达到阈值才记为已看完，下次直接跳过。
    """
    if isinstance(position, dict):
        rec = _as_record(position)
        position, duration = rec["position"], rec.get("duration", duration)
        threshold = rec.get("threshold", threshold)
    pos = _as_number(position, 0.0)
    dur = _as_number(duration, 0.0)
    threshold = _as_number(threshold, DEFAULT_END_THRESHOLD)
    if dur <= 0:
        return False
    remaining = dur - pos
    return (pos / dur) >= threshold or remaining <= MIN_END_REMAINING


def vrs_bitrate_align(position=None, duration=None):
    """切码率按秒对齐：切换清晰度时把进度对齐到整秒，避免回到零。

    向下取整到秒边界（不回跳到未来），并夹紧到 [0, duration]。
    """
    if isinstance(position, dict):
        rec = _as_record(position)
        position, duration = rec["position"], rec.get("duration", duration)
    pos = float(int(_as_number(position, 0.0)))
    if pos < 0.0:
        pos = 0.0
    dur = _as_number(duration, 0.0)
    if dur > 0:
        pos = min(pos, dur)
    return pos


def vrs_account_store(store=None, account=None, record=None):
    """记录按账号存储：store[account][video_id] = record。

    记录挂在账号体系（服务端/账号目录）而非本地缓存，清理缓存不丢记录。
    只传 store 时原样返回规整后的结构。
    """
    if store is None or not isinstance(store, dict):
        store = {}
    else:
        store = {k: dict(v) if isinstance(v, dict) else v for k, v in store.items()}
    if account is None:
        return store
    bucket = store.setdefault(account, {})
    if record is not None:
        rec = _as_record(record)
        rec["account"] = account
        key = rec.get("video_id") or "default"
        bucket[key] = rec
    return store


def vrs_recent_resume(records=None):
    """恢复按最近位置：从多端记录中取 updated_at 最新的一条用于续播。

    返回 {"video_id", "position", "updated_at", "finished"}；无记录时返回
    零位置记录而不是 None，保证调用方安全。
    """
    merged = vrs_multidevice_merge(records)
    if not merged:
        return {"video_id": None, "position": 0.0, "updated_at": 0.0, "finished": False}
    latest = max(merged.values(), key=lambda r: (r["updated_at"], r["position"]))
    return {
        "video_id": latest.get("video_id"),
        "position": 0.0 if latest.get("finished") else latest["position"],
        "updated_at": latest["updated_at"],
        "finished": bool(latest.get("finished")),
    }


# ---------------------------------------------------------------- 生命周期

def load_videoresume(source=None):
    """从 dict / JSON 字符串 / 路径加载观看记录；失败时回退为空表。"""
    if source is None:
        return {}
    if isinstance(source, dict):
        return dict(source)
    if isinstance(source, (list, tuple)):
        return {"records": _as_records(source)}
    if isinstance(source, str):
        try:
            return json.loads(source)
        except (ValueError, TypeError):
            try:
                with open(source, "r", encoding="utf-8") as fh:
                    return json.load(fh)
            except (OSError, ValueError):
                return {}
    return {}


def build_videoresume(position=None, duration=None, account=None,
                      video_id=None, device=None, updated_at=None):
    """构造一条标准观看记录；片尾阈值自动判定 finished。"""
    rec = _as_record(position)
    if duration is not None:
        rec["duration"] = _as_number(duration, 0.0)
    rec["account"] = account if account is not None else rec.get("account")
    rec["video_id"] = video_id if video_id is not None else rec.get("video_id")
    rec["device"] = device if device is not None else rec.get("device")
    rec["updated_at"] = _as_number(updated_at, rec["updated_at"]) if updated_at is not None else rec["updated_at"]
    rec["finished"] = vrs_end_threshold(rec) if rec.get("duration") else bool(rec.get("finished"))
    return rec


def render_videoresume(record=None):
    """把记录渲染成人类可读的进度文案。"""
    rec = _as_record(record)
    pos = max(0.0, rec["position"])
    dur = rec.get("duration") or 0.0

    def _fmt(sec):
        sec = int(sec)
        return "%02d:%02d:%02d" % (sec // 3600, (sec % 3600) // 60, sec % 60)

    if rec.get("finished"):
        return "已看完"
    if dur > 0:
        pct = min(100.0, pos / dur * 100.0)
        return "已看至 %s（%.0f%%）" % (_fmt(pos), pct)
    return "已看至 %s" % _fmt(pos)


def validate_videoresume(record=None):
    """校验记录字段合法性，返回 {"ok": bool, "errors": [...]}。"""
    errors = []
    rec = record if isinstance(record, dict) else _as_record(record)
    pos = _as_number(rec.get("position"), -1.0)
    dur = rec.get("duration")
    if pos < 0:
        errors.append("position 不能为负")
    if dur is not None:
        dur = _as_number(dur, -1.0)
        if dur <= 0:
            errors.append("duration 必须为正数")
        elif pos > dur:
            errors.append("position 超过 duration")
    if _as_number(rec.get("updated_at"), -1.0) < 0:
        errors.append("updated_at 不能为负")
    if not isinstance(record, dict):
        errors.append("记录应为 dict")
    return {"ok": not errors, "errors": errors}


def metrics_videoresume(records=None):
    """统计指标：记录数、看完数、平均观看比例。"""
    recs = _as_records(records)
    total = len(recs)
    finished = sum(1 for r in recs if r.get("finished"))
    ratios = [r["position"] / r["duration"] for r in recs if r.get("duration")]
    return {
        "total": total,
        "finished": finished,
        "avg_progress": (sum(ratios) / len(ratios)) if ratios else 0.0,
    }


def audit_videoresume(store=None):
    """审计记录异常：进度越界、时间戳倒挂、负值等，返回问题列表。"""
    issues = []
    for rec in _as_records(store):
        vid = rec.get("video_id") or "default"
        if rec["position"] < 0:
            issues.append("%s: position 为负" % vid)
        dur = rec.get("duration") or 0.0
        if dur > 0 and rec["position"] > dur:
            issues.append("%s: position 超过 duration" % vid)
        if rec["updated_at"] < 0:
            issues.append("%s: updated_at 为负" % vid)
        if rec.get("finished") and dur > 0 and not vrs_end_threshold(rec):
            issues.append("%s: 未达片尾阈值却标记已看完" % vid)
    return issues


def fallback_videoresume(record=None):
    """记录缺失或损坏时的安全回退：从零位置开始的合法记录。"""
    rec = _as_record(record)
    if rec["position"] < 0:
        rec["position"] = 0.0
    dur = rec.get("duration") or 0.0
    if dur > 0 and rec["position"] > dur:
        rec["position"] = 0.0
    rec.setdefault("video_id", None)
    rec.setdefault("finished", False)
    return rec


def determinism_videoresume(records=None):
    """确定性输出：同一批记录无论输入顺序如何都返回相同排序结果。

    先按 video_id、再按 updated_at 降序、position 降序排序。
    """
    recs = _as_records(records)
    ordered = sorted(
        recs,
        key=lambda r: (str(r.get("video_id")), -r["updated_at"], -r["position"]),
    )
    return ordered


def replay_videoresume(events=None):
    """按事件日志重放，重建观看进度状态。

    事件形如 {"type": "seek"/"play"/"save"/"finish", "position", "updated_at"}；
    未知类型忽略，最终返回重建出的记录。
    """
    state = _as_record(None)
    for ev in _as_records(events):
        etype = ev.get("type", "play")
        if etype in ("play", "seek", "save"):
            state["position"] = max(0.0, ev["position"])
        elif etype == "finish":
            state["finished"] = True
        if ev.get("duration"):
            state["duration"] = ev["duration"]
        state["updated_at"] = max(state["updated_at"], ev["updated_at"])
    return state
