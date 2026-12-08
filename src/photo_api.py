"""Machine-to-machine access to the same photo scan used by the inspection desk."""
import hmac
import io

import cv2
from flask import Blueprint, current_app, jsonify, request
from PIL import Image
from werkzeug.exceptions import BadRequest, RequestEntityTooLarge

from .models import prepare_photo


def photo_api(scan):
    api = Blueprint("photo_api", __name__)

    def error(message, status):
        return jsonify(error=message), status

    @api.errorhandler(RequestEntityTooLarge)
    def oversized(_exc):
        return error("Use a photo of at most 9 MiB in a request of at most 10 MiB.", 413)

    @api.errorhandler(BadRequest)
    def malformed(_exc):
        return error("Send a multipart form with one file named image.", 400)

    @api.after_request
    def private(response):
        response.headers["Cache-Control"] = "no-store"
        return response

    @api.post("/api/inspections/photo")
    def inspect_photo():
        configured = current_app.config["RAILRECHECK_API_KEY"]
        if not configured:
            return error("Photo API access has not been configured.", 503)
        scheme, _, supplied = request.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(supplied.encode(), configured.encode()):
            answer, status = error("A valid photo API key is required.", 401)
            answer.headers["WWW-Authenticate"] = 'Bearer realm="RailReCheck"'
            return answer, status
        if request.mimetype != "multipart/form-data":
            return error("Send multipart/form-data with one file named image.", 415)
        uploads = request.files.getlist("image")
        if len(uploads) != 1 or not uploads[0].filename or len(request.files) != 1:
            return error("Choose exactly one photo in the image field.", 400)
        stream = uploads[0].stream
        stream.seek(0, 2)
        if stream.tell() > 9 * 1024 * 1024:
            raise RequestEntityTooLarge()
        try:
            data = prepare_photo(stream)
        except ValueError as exc:
            return error(str(exc), 400)

        try:
            result = scan("API photo", data)
        except (OSError, ValueError, cv2.error, RuntimeError):
            current_app.logger.exception("Photo model could not complete an API scan")
            return error("The scan could not complete. Check model files on the server and retry.", 503)
        with Image.open(io.BytesIO(data)) as image:
            width, height = image.size
        surface = {k: v for k, v in result["surface"].items() if k != "preview"}
        surface.setdefault("grade", None)
        boxes = [
            dict(area=index, class_id=b["group"], confidence=b["score"],
                 box={axis: b[axis] for axis in ("x", "y", "w", "h")})
            for index, b in enumerate(result["boxes"], start=1)
        ]
        return jsonify(schema_version=1, image=dict(width=width, height=height),
                       coordinate_system="normalized_xywh_top_left",
                       boxes=boxes, surface=surface, alignment=result["alignment"])

    return api
