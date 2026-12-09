"""Flask API for the replacement duty board page.

The sheet ID is read from the DUTY_SPREADSHEET_ID environment variable.
It expects the worksheets: volunteers, order, tasks, and history.
"""

import os
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import gspread
from flask import Blueprint, current_app, jsonify, request

import sheets_handler


bp = Blueprint("duty_board", __name__)

SPREADSHEET_NAME_FALLBACK = "公堂壇務運作管理系統"
REQUIRED_SHEETS = ("volunteers", "order", "tasks")
HISTORY_HEADERS = ["時間", "期數", "姓名", "組別", "區域", "內容"]


def _workbook():
    """Use the configured duty spreadsheet, or the app's existing workbook."""
    client = sheets_handler.get_client()
    spreadsheet_id = os.getenv("DUTY_SPREADSHEET_ID", "").strip()
    if spreadsheet_id:
        return client.open_by_key(spreadsheet_id)
    return client.open(SPREADSHEET_NAME_FALLBACK)


def _values(workbook, title):
    try:
        return workbook.worksheet(title).get_all_values()
    except gspread.WorksheetNotFound as exc:
        raise RuntimeError("試算表缺少工作表：" + title) from exc


def _text(value):
    return "" if value is None else str(value).replace("\xa0", " ").strip()


def _groups(workbook):
    rows = _values(workbook, "volunteers")
    result = {}
    for row in rows[1:]:
        if len(row) < 2:
            continue
        name, group = _text(row[0]), _text(row[1])
        if name and group:
            result.setdefault(group, []).append(name)
    return result


def _timezone():
    name = os.getenv("DUTY_TIMEZONE", "Asia/Taipei")
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        current_app.logger.warning("Unknown DUTY_TIMEZONE %r; using Asia/Taipei", name)
        return ZoneInfo("Asia/Taipei")


def _parse_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value

    raw = _text(value)
    if not raw:
        return None

    # Covers ISO values and the yyyy/mm/dd values appended by this API.
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
    except ValueError:
        pass

    match = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})", raw)
    if match:
        try:
            return date(*(int(part) for part in match.groups()))
        except ValueError:
            return None
    return None


def _completed_tasks(workbook, today):
    try:
        rows = workbook.worksheet("history").get_all_values()
    except gspread.WorksheetNotFound:
        return set()

    completed = set()
    for row in rows[1:]:
        if len(row) < 6 or _parse_date(row[0]) != today:
            continue
        area, task = _text(row[4]), _text(row[5])
        if area and task:
            completed.add((area, task))
    return completed


def _group_offset(group_name):
    group = _text(group_name)
    if any(token in group for token in ("1", "一", "庶務")):
        return 0
    if any(token in group for token in ("2", "二", "佛堂")):
        return 2
    if any(token in group for token in ("3", "三", "天廚")):
        return 1
    return 0


def _number(value):
    try:
        return int(float(_text(value)))
    except (TypeError, ValueError):
        return None


def _tasks_for_group(workbook, group_name, today):
    # Keep the same two-month rotation and group offsets as the supplied script.
    total_months = today.year * 12 + today.month - 1
    time_slot = total_months // 2
    rotation_sequence = (0, 2, 1)
    target_id = rotation_sequence[(time_slot + _group_offset(group_name)) % 3]

    target_areas = []
    for row in _values(workbook, "order")[1:]:
        if len(row) < 2 or _number(row[0]) != target_id:
            continue
        for area in re.split(r"[,，]", _text(row[1])):
            area = area.strip()
            if area:
                target_areas.append(area)

    if not target_areas:
        return []

    completed = _completed_tasks(workbook, today)
    tasks = []
    for row in _values(workbook, "tasks")[1:]:
        if len(row) < 2:
            continue
        area, task = _text(row[0]), _text(row[1])
        if area not in target_areas or not task:
            continue
        tasks.append(
            {
                "area": area,
                "task": task,
                "frequency": _text(row[2]) if len(row) > 2 else "",
                "completed": (area, task) in completed,
            }
        )
    return tasks


def _today():
    return datetime.now(_timezone()).date()


def _api_error(message, status):
    return jsonify({"error": message}), status


@bp.get("/api/duty/groups")
def groups_api():
    try:
        return jsonify(_groups(_workbook()))
    except Exception:
        current_app.logger.exception("Could not load duty groups")
        return _api_error("讀取組別名單失敗，請確認試算表設定。", 500)


@bp.get("/api/duty/tasks")
def tasks_api():
    group_name = _text(request.args.get("group"))
    if not group_name:
        return _api_error("請先選擇組別。", 400)
    try:
        return jsonify(_tasks_for_group(_workbook(), group_name, _today()))
    except Exception:
        current_app.logger.exception("Could not load duty tasks")
        return _api_error("讀取壇務項目失敗，請確認工作表設定。", 500)


@bp.post("/api/duty/checkin")
def checkin_api():
    data = request.get_json(silent=True) or {}
    group_name = _text(data.get("group"))
    name = _text(data.get("name"))
    area = _text(data.get("area"))
    task = _text(data.get("task"))
    if not all((group_name, name, area, task)):
        return _api_error("組別、姓名、區域和項目都必須提供。", 400)

    try:
        workbook = _workbook()

        # Confirm the selected name belongs to the selected group.
        if name not in _groups(workbook).get(group_name, []):
            return _api_error("姓名不屬於所選組別，請重新選擇。", 400)

        today = _today()
        valid_tasks = _tasks_for_group(workbook, group_name, today)
        if not any(item["area"] == area and item["task"] == task for item in valid_tasks):
            return _api_error("找不到這個組別的壇務項目，請重新載入頁面。", 400)

        if (area, task) in _completed_tasks(workbook, today):
            return jsonify({"success": True, "status": "ok", "already_completed": True})

        try:
            history = workbook.worksheet("history")
        except gspread.WorksheetNotFound:
            history = workbook.add_worksheet(title="history", rows=1000, cols=6)
            history.append_row(HISTORY_HEADERS, value_input_option="RAW")
        if history.row_count == 0 or not history.get_all_values():
            history.append_row(HISTORY_HEADERS, value_input_option="RAW")

        now = datetime.now(_timezone())
        term_number = (now.month - 1) // 2 + 1
        term = f"{now.year}-第{term_number}輪"
        timestamp = now.strftime("%Y/%m/%d %H:%M:%S")
        history.append_row(
            [timestamp, term, name, group_name, area, task],
            value_input_option="RAW",
        )
        return jsonify({"success": True, "status": "ok"})
    except Exception:
        current_app.logger.exception("Could not save duty check-in")
        return _api_error("打卡寫入失敗，請確認試算表權限與 history 工作表。", 500)
