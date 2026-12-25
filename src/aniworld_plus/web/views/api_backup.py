"""Backups: list, make, download, bring back."""

import shutil
import tempfile

from flask import jsonify, request, send_file

from .. import backup


def register(bp):
    bp.add_url_rule("/backup", view_func=backup_list)
    bp.add_url_rule("/backup", view_func=backup_make, methods=["POST"])
    bp.add_url_rule("/backup/download", view_func=backup_download)
    bp.add_url_rule("/backup/restore", view_func=backup_restore, methods=["POST"])
    bp.add_url_rule("/backup/restore", view_func=backup_keep, methods=["DELETE"])
    bp.add_url_rule("/backup/upload", view_func=backup_upload, methods=["POST"])


def backup_list():
    return jsonify(backup.state())


def backup_make():
    backup.make()
    return jsonify(backup.state())


def backup_download():
    return send_file(
        backup.for_download(),
        mimetype="application/zip",
        as_attachment=True,
        download_name="aniworld-plus-backup.zip",
        max_age=0,
    )


def _restored(job, *args):
    try:
        job(*args)
    except backup.BackupError as exc:
        return jsonify({"error": exc.message}), 400
    return jsonify(backup.state())


def backup_restore():
    data = request.get_json(silent=True)
    name = data.get("name") if isinstance(data, dict) else None
    return _restored(backup.restore_held, name)


def backup_upload():
    """The ZIP itself is the body, see require_json_body in app.py."""
    request.max_content_length = backup.MAX_UPLOAD
    with tempfile.TemporaryFile() as held:
        shutil.copyfileobj(request.stream, held)
        held.seek(0)
        return _restored(backup.restore, held)


def backup_keep():
    backup.cancel_restore()
    return jsonify(backup.state())
