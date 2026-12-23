"""Report the engine's paired, soft-winsorized point differences without rerunning it."""

from backend.ai.satori_identity import format_model_name


# A display guard against reading a direction into short batches, not a coverage guarantee.
_MIN_PAIRS = 30


def _count(value) -> int | None:
    return value if type(value) is int and value >= 0 else None


def compare_rollouts(
    baseline: dict | None,
    selected: dict | None,
    target_n: int | None,
    *,
    complete: bool,
) -> dict:
    """Compare two entries from the same analysis, with ranked[0] as baseline.

    Only paired_n observations contributed to the selected-minus-baseline estimate.
    None means unknown or unavailable, including when legacy records omit a field.
    """
    n = delta = half_width = None

    def result(status: str, summary: str, detail: str = "") -> dict:
        return {
            "status": status, "n": n, "delta": delta, "half_width": half_width,
            "summary": summary, "detail": detail,
        }

    pending = "模拟尚未完成，暂不判断收支。"
    if not (isinstance(baseline, dict) and isinstance(selected, dict) and baseline and selected):
        if not complete:
            return result("pending", pending)
        return result("unavailable", "缺少配对模拟，无法比较收支。")
    if baseline.get("model_tag") != selected.get("model_tag"):
        return result("unavailable", "两手的模拟模型不一致，无法比较收支。")
    label = format_model_name(baseline.get("model_tag")) if baseline.get("model_tag") else "模型"
    key = "action_id" if all(r.get("action_id") is not None for r in (baseline, selected)) else "action_idx"
    if baseline.get(key) is not None and baseline[key] == selected.get(key):
        return result("same", f"所选与 {label} 首选相同，无需比较收支。")

    entries = (baseline, selected)
    counts = [_count(entry.get("n_rollouts")) for entry in entries]
    paired = _count(selected.get("paired_n"))
    if (baseline.get("paired_n", 0) != 0 or paired is None
            or any(count is None or count < paired for count in counts)):
        return result("unavailable", "配对盘数缺失或不一致，无法比较收支。")
    n = paired
    stopped = any(entry.get("early_stopped") for entry in entries)
    truncated = [_count(entry.get("truncated")) for entry in entries]
    limits = []
    if stopped:
        limits.append("提前停止")
    if any(truncated):
        limits.append("有模拟达到步数上限")

    if n < 2:
        reason = "、".join(limits) or ("模拟尚未完成" if not complete else "配对样本不足")
        return result("limited" if complete else "pending", f"{reason}，无法比较收支。", f"同起点配对 {n} 盘。")

    if type(selected.get("paired_ev_diff")) is not int:
        return result("unavailable", "缺少配对收支差，无法判断高下。", f"同起点配对 {n} 盘。")
    delta = selected["paired_ev_diff"]
    half_width = _count(selected.get("paired_ev_ci95"))
    signed = f"{delta:+d}" if delta else "0"
    detail = f"同起点配对 {n} 盘，去极值平均收支差（所选减首选）{signed} 点/局。"
    if half_width:
        detail += f"单次近似 95% 区间 [{delta - half_width}, {delta + half_width}] 点/局。"
    if not complete:
        return result("pending", pending, detail)
    if not limits:
        if not _count(target_n) or None in truncated:
            limits.append("完成情况不明")
        elif n != target_n or any(count != n for count in counts):
            limits.append(f"配对盘数与目标 {target_n} 盘不符")
        elif n < _MIN_PAIRS:
            limits.append("配对样本偏少")
    if half_width is None:
        limits.append("缺少误差估计")
    elif half_width == 0:
        limits.append("误差半宽取整为零")
    if limits:
        return result("limited", f"{'、'.join(limits)}，难分高下。", detail)
    if abs(delta) <= half_width:
        return result("close", "收支差在估计误差内，难分高下。", detail)
    if delta > 0:
        return result("selected_higher", "本次模拟中，所选的估计收支较高。", detail)
    return result("baseline_higher", f"本次模拟中，{label} 首选的估计收支较高。", detail)
