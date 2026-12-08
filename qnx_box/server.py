"""Flask Web Control Studio and REST/SSE API."""

from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

from qnx_box.core.config import load_project


def create_app() -> Flask:
    app = Flask(__name__, static_folder=None)
    studio_dir = Path(__file__).resolve().parents[1] / "studio-ui"

    @app.get("/")
    def index():
        return send_from_directory(studio_dir, "index.html")

    @app.get("/studio/<path:filename>")
    def studio_asset(filename: str):
        return send_from_directory(studio_dir, filename)

    @app.get("/api/status")
    def status():
        return jsonify(
            {
                "host_os": "Unknown",
                "arch": "x86_64",
                "sdp_found": False,
                "qemu_running": False,
                "ssh_port": None,
            }
        )

    @app.get("/api/project")
    def project():
        return jsonify(load_project())

    @app.post("/api/build")
    def build():
        return jsonify({"success": False, "error": "Build engine not implemented"})

    @app.post("/api/run")
    def run():
        return jsonify({"success": False, "error": "Run engine not implemented"})

    @app.get("/api/stats")
    def stats():
        return jsonify({"processes": []})

    @app.post("/api/export-ci")
    def export_ci():
        from qnx_box.core.ci_generator import export_ci as generate_export
        from qnx_box.core.config import ConfigError

        body = request.get_json(silent=True) or {}
        write_file = body.get("write_file", True)
        try:
            result = generate_export(".", write_file=bool(write_file))
            return jsonify(result)
        except (ConfigError, OSError) as exc:
            return jsonify({"yaml": "", "path": ".github/workflows/qnx-ci.yml", "written": False, "error": str(exc)}), 400

    @app.get("/api/logs/stream")
    def logs():
        return app.response_class(
            "retry: 1000\ndata: Connected\n\n",
            mimetype="text/event-stream",
        )

    return app
