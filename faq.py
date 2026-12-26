"""Public FAQ documents. Use a dedicated folder containing only public PDFs."""
import io
import os
import re
import secrets
from flask import Blueprint, current_app, jsonify, request
import drive_handler
import sheets_handler

bp = Blueprint("faq", __name__)
LIMIT = 5 * 1024 * 1024


def folder():
    value = os.getenv("FAQ_FOLDER_ID", "").strip()
    return value if re.fullmatch(r"[a-zA-Z0-9_-]{10,}", value) else None


def enabled():
    return bool(folder() and len(os.getenv("FAQ_UPLOAD_KEY", "")) >= 24)


def page_data():
    result = dict(documents=[], upload_enabled=enabled(), warning="")
    if not folder():
        result["warning"] = "文件區尚未設定。"
        return result
    try:
        files = drive_handler.get_drive_service().files()
        token = None
        while True:
            page = files.list(
                q=f"'{folder()}' in parents and trashed=false and mimeType='application/pdf'",
                fields="nextPageToken,files(id,name,modifiedTime)",
                orderBy="modifiedTime desc", pageToken=token, pageSize=100,
                supportsAllDrives=True, includeItemsFromAllDrives=True,
            ).execute()
            result["documents"].extend(page.get("files", []))
            token = page.get("nextPageToken")
            if not token:
                break
    except Exception:
        current_app.logger.warning("FAQ list unavailable")
        result["warning"] = "暫時無法讀取文件，請稍後重新整理。"
    return result


@bp.post("/api/faq/pdf")
def upload():
    if not enabled():
        return jsonify(message="尚未開放上傳。"), 503
    supplied = request.headers.get("X-FAQ-Key", "")
    if not secrets.compare_digest(supplied.encode(), os.environ["FAQ_UPLOAD_KEY"].encode()):
        return jsonify(message="管理密碼錯誤。"), 403
    if not request.content_length or request.content_length > LIMIT + 65536:
        return jsonify(message="檔案過大或無法辨識大小。"), 413
    file = request.files.get("pdf")
    title = request.form.get("title", "").strip()
    if not file or not (file.filename or "").lower().endswith(".pdf"):
        return jsonify(message="請選擇 PDF。"), 400
    if not 1 <= len(title) <= 80 or re.search(r"[\\/\x00-\x1f]", title):
        return jsonify(message="請輸入 1 至 80 字的文件標題，勿使用斜線。"), 400
    data = file.read(LIMIT + 1)
    if len(data) > LIMIT:
        return jsonify(message="檔案不可超過 5 MB。"), 413
    if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-1024:]:
        return jsonify(message="檔案格式不符，請重新輸出 PDF。"), 400
    try:
        config, _ = sheets_handler.get_system_settings()
        url = drive_handler.upload_file_to_drive(
            io.BytesIO(data), title + ".pdf", "application/pdf", folder(),
            gas_url=config.get("WEB_APP_URL"), api_key=config.get("API_KEY"))
        if not url:
            raise ValueError("No Drive URL")
    except Exception:
        current_app.logger.warning("FAQ upload failed")
        return jsonify(message="未確認上傳成功，請先檢查雲端資料夾與寫入權限。"), 502
    return jsonify(message="已上傳。請確認讀者有權開啟文件。"), 201
