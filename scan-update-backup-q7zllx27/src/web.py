import csv
import io
import json
import math
import os
import secrets
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from flask import (
    Flask,
    Response,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from PIL import Image, ImageOps

from . import punjab_demo
from . import alignment, models, railhead, area_grades, surface_grade
from .calendar_views import calendar
from .photo_api import photo_api
from .grade_desk import desk as grade_desk
from .photo_review import compare_photo
from .store import (
    KINDS,
    engineer_roster,
    STATUSES,
    close,
    db,
    nearby,
    one,
    record,
    rows,
    repeat_condition,
    repeat_queue,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SAMPLE = 204
ARCHIVE_EXAMPLES = (23, 110, 134, 142, 176, DEFAULT_SAMPLE, 6507)
PAGE = 12
KM_PER_MILE = 1.609344


def section_name(line):
    return punjab_demo.corridor(line)


def marker_description(miles):
    metres = round(miles * KM_PER_MILE * 1000)
    km, beyond = divmod(metres, 1000)
    if not beyond:
        return f"at the {km} km marker"
    return f"{beyond} metres past the {km} km marker, in the direction of increasing kilometre numbers"


def area_position(box):
    """Locate the centre of a displayed box in a three-by-three photo grid."""
    col = min(2, int((box["x"] + box["w"] / 2) * 3))
    row = min(2, int((box["y"] + box["h"] / 2) * 3))
    return (
        ("Upper left", "Upper middle", "Upper right"),
        ("Middle left", "Centre", "Middle right"),
        ("Lower left", "Lower middle", "Lower right"),
    )[row][col]


def local_time(stored):
    """SQLite CURRENT_TIMESTAMP uses UTC. The desktop app uses the computer's local zone."""
    if not stored:
        return ""
    moment = datetime.fromisoformat(stored) if isinstance(stored, str) else stored
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone().strftime("%d %b %Y, %I:%M %p %z")


def create_app(config=None):
    app = Flask(
        __name__,
        template_folder=str(ROOT / "templates"),
        static_folder=str(ROOT / "static"),
    )
    app.config.from_mapping(
        DATABASE=ROOT / "data/railrecheck.sqlite",
        PHOTO_BANK=ROOT / "data/photos.zip",
        MODEL_DIR=ROOT / "models",
        SECRET_KEY=os.environ.get("RAILRECHECK_SECRET") or secrets.token_hex(32),
        MAX_CONTENT_LENGTH=10 * 1024 * 1024,
        SESSION_COOKIE_SAMESITE="Lax",
        RAILRECHECK_API_KEY=os.environ.get("RAILRECHECK_API_KEY", ""),
        GOOGLE_CLIENT_ID=os.environ.get("GOOGLE_CLIENT_ID", ""),
        GOOGLE_CLIENT_SECRET=os.environ.get("GOOGLE_CLIENT_SECRET", ""),
        GOOGLE_CALENDAR_REDIRECT_URI=os.environ.get("GOOGLE_CALENDAR_REDIRECT_URI", ""),
    )
    if config:
        app.config.update(config)
    punjab_demo.register(app)
    app.register_blueprint(grade_desk)
    app.register_blueprint(calendar)
    app.teardown_appcontext(close)
    with app.app_context():
        db().executescript((ROOT / "data/visit_locations.sql").read_text())
        db().executescript((ROOT / "data/calendar.sql").read_text())
    app.jinja_env.filters["local_time"] = local_time
    app.jinja_env.filters["km"] = lambda miles: f"{miles * KM_PER_MILE:.3f}"
    app.jinja_env.filters["section"] = section_name
    app.jinja_env.filters["marker_description"] = marker_description
    app.jinja_env.filters["area_position"] = area_position

    @app.before_request
    def protect_forms():
        if request.endpoint == "photo_api.inspect_photo":
            return  # This endpoint authenticates with a bearer key before reading the upload.
        if "token" not in session:
            session["token"] = secrets.token_urlsafe(24)
        if request.method == "POST" and not secrets.compare_digest(
            session["token"].encode(), request.form.get("token", "").encode()
        ):
            abort(400, "The form expired. Refresh the page and try again.")

    @app.context_processor
    def context():
        return dict(
            measurement_kinds=KINDS,
            kinds={**KINDS, **punjab_demo.photo_findings.PHOTO_KINDS},
            statuses=STATUSES,
            token=session.get("token"),
            demo_now=datetime.now(timezone.utc),
        )

    app.jinja_env.filters["number"] = lambda n: f"{n:,}"
    app.jinja_env.filters["display_priority"] = lambda p: (
        "Yellow" if p == "YEL" else "Red"
    )

    def engineer_by_id(engineer_id):
        return one("SELECT id,name FROM engineers WHERE id=?", (engineer_id,)) or abort(
            400, "Choose an engineer from the roster."
        )

    def reference_record():
        value = request.args.get("record")
        if value is None or value == "":
            return None
        if not value.isascii() or not value.isdecimal() or len(value) > 9:
            abort(400, "Choose a valid record number.")
        return record(int(value))

    def record_photos(key):
        field = rows(
            """SELECT c.id,c.payload FROM checks c JOIN evidence e ON e.check_id=c.id
                        WHERE e.record=? ORDER BY c.id DESC""",
            (key,),
        )
        return (
            [dict(id=f["id"], title=json.loads(f["payload"])["title"]) for f in field],
            rows(
                "SELECT * FROM record_references WHERE record=? ORDER BY created DESC,photo",
                (key,),
            ),
        )

    def picture(key):
        row = one("SELECT member FROM photos WHERE id=?", (key,)) or abort(404)
        return models.bank(app.config["PHOTO_BANK"]).read(row["member"])

    @lru_cache(maxsize=160)
    def thumbnail(key):
        with Image.open(io.BytesIO(picture(key))) as img:
            preview = ImageOps.fit(img.convert("RGB"), (320, 210))
            buf = io.BytesIO()
            preview.save(buf, format="JPEG", quality=82)
            return buf.getvalue()

    @app.get("/pictures/<int:key>")
    def photo_file(key):
        data = thumbnail(key) if request.args.get("small") else picture(key)
        return send_file(io.BytesIO(data), mimetype="image/jpeg", max_age=86400)

    def check_data(key):
        c = one(
            "SELECT id,kind,created,source_photo,payload FROM checks WHERE id=?", (key,)
        ) or abort(404)
        return dict(c), json.loads(c["payload"])

    def latest_photo_report(check):
        if check["source_photo"] is None:
            return one("SELECT * FROM photo_severity_reports WHERE check_id=? ORDER BY id DESC LIMIT 1",
                       (check["id"],))
        return one(
            """SELECT r.* FROM photo_severity_reports r JOIN checks c ON c.id=r.check_id
               WHERE c.source_photo=? ORDER BY r.id DESC LIMIT 1""", (check["source_photo"],)
        )

    def field_photo(key):
        return one(
            """SELECT id,payload FROM checks
               WHERE id=? AND kind='photo' AND source_photo IS NULL AND image IS NOT NULL""",
            (key,),
        ) or abort(400, "Choose an uploaded field photo to add readings from the same spot.")

    def latest_reading(photo_id):
        value = one(
            """SELECT c.id,c.payload FROM photo_readings p JOIN checks c ON c.id=p.measurement_check
               WHERE p.photo_check=? ORDER BY c.id DESC LIMIT 1""", (photo_id,)
        )
        return dict(id=value["id"], **json.loads(value["payload"])) if value else None

    def photo_bytes(check):
        if check["source_photo"] is not None:
            return picture(check["source_photo"])
        raw = one("SELECT image FROM checks WHERE id=?", (check["id"],))
        if not raw or not raw["image"]:
            abort(404, "This check has no saved image.")
        return raw["image"]

    @lru_cache(maxsize=96)
    def photo_estimate(key):
        check, _ = check_data(key)
        return railhead.evaluate(app.config["MODEL_DIR"] / "railhead.joblib", photo_bytes(check))

    @lru_cache(maxsize=48)
    def historical_surface_score(key):
        check, _ = check_data(key)
        return surface_grade.evaluate(app.config["MODEL_DIR"], photo_bytes(check))

    def scan(title, data):
        directory = app.config["MODEL_DIR"]
        return dict(title=title, boxes=models.detect(directory / "rail_photo.onnx", data),
                    surface=surface_grade.evaluate(directory, data),
                    alignment=alignment.evaluate(directory, data))

    app.register_blueprint(photo_api(scan))

    def box_for(result, area):
        if not 0 <= area <= len(result["boxes"]):
            abort(404, "Select one of this photo’s numbered areas.")
        return result["boxes"][area - 1] if area else None

    @app.get("/checks/<int:key>/areas/<int:area>/crop")
    def area_crop(key, area):
        check, result = check_data(key)
        if check["kind"] != "photo" or not area:
            abort(404)
        box = box_for(result, area)
        crop, _ = area_grades.crop(photo_bytes(check), box)
        crop.thumbnail((480, 480))
        buf = io.BytesIO()
        crop.save(buf, format="JPEG", quality=92)
        buf.seek(0)
        return send_file(buf, mimetype="image/jpeg")

    @app.post("/checks/<int:key>/areas/<int:area>/review")
    def review_area(key, area):
        check, result = check_data(key)
        if check["kind"] != "photo":
            abort(404)
        box_for(result, area)
        grade = request.form.get("grade")
        reviewer = request.form.get("reviewer", "").strip()
        note = request.form.get("note", "").strip()
        if grade not in railhead.GRADES or not 2 <= len(reviewer) <= 100 or not 3 <= len(note) <= 400:
            abort(400, "Choose a grade and enter your name and observation.")
        back = url_for("inspect", check=key, area=area, _anchor="area-review")
        with db():
            db().execute("BEGIN IMMEDIATE")
            prev = one("SELECT * FROM photo_area_reviews WHERE check_id=? AND area=? ORDER BY id DESC LIMIT 1", (key, area))
            if prev and (prev["grade"], prev["reviewer"], prev["note"]) == (grade, reviewer, note):
                return redirect(back, 303)
            if request.form.get("previous", type=int) != (prev["id"] if prev else 0):
                abort(409, "Another review was saved. Reopen this area before updating it.")
            db().execute("INSERT INTO photo_area_reviews(check_id,area,grade,reviewer,note) VALUES (?,?,?,?,?)",
                         (key, area, grade, reviewer, note))
        flash("Visual assessment saved.")
        return redirect(back, 303)

    @app.get("/inspect/railhead")
    def railhead_examples():
        key = request.args.get("example", "severe")
        if key not in railhead.EXAMPLES:
            abort(404)
        image = (ROOT / "static" / "railhead" / f"{key}.png").read_bytes()
        estimate = railhead.evaluate(app.config["MODEL_DIR"] / "railhead.joblib", image)
        return render_template("railhead_examples.html", nav="inspect", key=key, examples=railhead.EXAMPLES, estimate=estimate)

    @app.get("/checks/<int:key>/image")
    def check_image(key):
        r = one(
            "SELECT image FROM checks WHERE id=? AND image IS NOT NULL", (key,)
        ) or abort(404)
        return send_file(io.BytesIO(r["image"]), mimetype="image/jpeg")

    @app.get("/")
    def dashboard():
        repeats = one(f"""SELECT count(*) n FROM inspections i WHERE i.priority='RED'
                        AND EXISTS(SELECT 1 FROM inspections h WHERE {repeat_condition()})
                        AND NOT EXISTS(SELECT 1 FROM tasks t WHERE t.record=i.id)""")[
            "n"
        ]
        open_visits = one(
            "SELECT COUNT(DISTINCT visit) n FROM tasks WHERE status!='Reviewed'"
        )["n"]
        followups = one("SELECT COUNT(*) n FROM tasks WHERE status='Follow-up needed'")[
            "n"
        ]
        last = rows("""SELECT r.*,t.visit FROM reviews r JOIN tasks t ON t.record=r.record
                     ORDER BY r.id DESC LIMIT 3""")
        return render_template(
            "dashboard.html",
            nav="dashboard",
            hero_photo=DEFAULT_SAMPLE,
            repeats=repeats,
            open_visits=open_visits,
            followups=followups,
            queue=repeat_queue(),
            last=last,
        )

    @app.get("/inspect")
    def inspect():
        mode = request.args.get("mode", "photo")
        result = check = None
        source_field = reading = linked = example = None
        if request.args.get("check", type=int):
            check, result = check_data(request.args["check"])
            mode = check["kind"]
        comparison = report = estimate = selected = area_prediction = None
        area, reviews = 0, {}
        if check and mode == "photo":
            if "surface" not in result:
                result["surface"] = historical_surface_score(check["id"])
            if "alignment" not in result:
                result["alignment"] = alignment.evaluate(app.config["MODEL_DIR"], photo_bytes(check))
                with db():
                    db().execute(
                        "UPDATE checks SET payload=json_set(payload,'$.alignment',json(?)) "
                        "WHERE id=? AND json_type(payload,'$.alignment') IS NULL",
                        (json.dumps(result["alignment"]),check["id"]),
                    )
            report = latest_photo_report(check)
            try:
                area = int(request.args.get("area", 0))
            except ValueError:
                abort(400, "Choose a numbered area from this photo.")
            selected = box_for(result, area)
            estimate = photo_estimate(check["id"])
            if selected:
                detail, _ = area_grades.crop(photo_bytes(check), selected)
                area_prediction = area_grades.estimate(db(), detail, selected["group"])
            reviews = {r["area"]: r for r in rows(
                """SELECT r.* FROM photo_area_reviews r JOIN
                   (SELECT max(id) AS id FROM photo_area_reviews WHERE check_id=? GROUP BY area) latest
                   ON latest.id=r.id""", (check["id"],)
            )}
            if check["source_photo"] is not None:
                original = rows(
                    """SELECT class_id,cx-width/2,cy-height/2,cx+width/2,cy+height/2
                       FROM annotations WHERE photo=? ORDER BY rowid""", (check["source_photo"],)
                )
                comparison = compare_photo(result["boxes"], original)
            reading = latest_reading(check["id"])
            linked = one(
                """SELECT t.visit,e.record,i.kind,i.priority FROM evidence e
                   JOIN tasks t ON t.record=e.record JOIN inspections i ON i.id=t.record
                   WHERE e.check_id=?""", (check["id"],)
            )
        elif check and mode == "measurement":
            source = one("SELECT photo_check FROM photo_readings WHERE measurement_check=?", (check["id"],))
            if source:
                source_field = field_photo(source["photo_check"])
        elif mode == "measurement" and "photo" in request.args:
            source_field = field_photo(request.args.get("photo", type=int))
            reading = latest_reading(source_field["id"])
        elif mode == "measurement" and request.args.get("example") == "1":
            example = record(3)
        sample = request.args.get("sample", DEFAULT_SAMPLE, type=int)
        sample = check["source_photo"] if check and check["kind"] == "photo" else sample
        if not check or check["kind"] != "photo" or check["source_photo"] is not None:
            one("SELECT id FROM photos WHERE id=?", (sample,)) or abort(404)
        recent = rows(
            "SELECT id,kind,created,payload FROM checks ORDER BY id DESC LIMIT 6"
        )
        recent = [dict(r, info=json.loads(r["payload"])) for r in recent]
        return render_template(
            "inspect.html",
            nav="inspect",
            mode=mode,
            sample=sample,
            archive_examples=ARCHIVE_EXAMPLES,
            result=result,
            check=check,
            recent=recent,
            linked=linked,
            comparison=comparison, area=area, selected_box=selected, area_prediction=area_prediction, area_reviews=reviews, estimate=estimate, grades=railhead.GRADES,
            photo_report=report,
            source_field=source_field,
            reading=reading,
            example=example,
        )

    @app.post("/checks/<int:key>/severity")
    def save_photo_report(key):
        check, _ = check_data(key)
        if check["kind"] != "photo":
            abort(400, "Select a photo check.")
        grade = request.form.get("grade")
        source = request.form.get("source", "").strip()
        reviewer = request.form.get("reviewer", "").strip()
        if (grade not in ("Minor", "Moderate", "Severe", "Withdrawn")
                or not 3 <= len(source) <= 300 or not 2 <= len(reviewer) <= 100
                or request.form.get("verified") != "yes"):
            abort(400, "Enter the report reference, reviewer and confirmed grade or correction.")
        with db():
            db().execute("BEGIN IMMEDIATE")
            current = latest_photo_report(check)
            if current and (current["grade"], current["source"], current["reviewer"]) == (grade, source, reviewer):
                return redirect(url_for("inspect", check=key), 303)
            if request.form.get("previous", type=int) != (current["id"] if current else 0):
                abort(409, "A newer assessment was saved. Reopen the photo before editing.")
            if grade == "Withdrawn" and (not current or current["grade"] == "Withdrawn"):
                abort(400, "There is no active grade to withdraw.")
            db().execute("INSERT INTO photo_severity_reports(check_id,grade,source,reviewer) VALUES (?,?,?,?)",
                         (key, grade, source, reviewer))
        flash("Photo report updated.")
        return redirect(url_for("inspect", check=key), 303)

    @app.post("/checks/photo")
    def check_photo():
        upload = request.files.get("image")
        key = None
        if upload and upload.filename:
            try:
                data = models.prepare_photo(upload.stream)
            except ValueError as e:
                abort(400, str(e))
            title = Path(upload.filename.replace(chr(92), "/")).name[:100]
        else:
            key = request.form.get("sample", type=int)
            if not key:
                abort(400, "Choose a sample or select a photo from your computer.")
            data = picture(key)
            title = f"Archive photo {key}"
        payload = scan(title, data)
        with db():
            key = (
                db()
                .execute(
                    "INSERT INTO checks(kind,source_photo,image,payload) VALUES ('photo',?,?,?)",
                    (key, None if key else data, json.dumps(payload)),
                )
                .lastrowid
            )
        return redirect(url_for("inspect", check=key), 303)

    @app.post("/checks/measurement")
    def check_measurement():
        source = None
        if "photo" in request.form:
            source = field_photo(request.form.get("photo", type=int))
            if request.form.get("same_spot") != "yes":
                abort(400, "Confirm the readings came from the spot shown in the field photo.")
        form = dict(
            kind=request.form.get("kind"),
            track_class=request.form.get("track_class", type=int),
            feet=request.form.get("feet", type=float),
            amplitude=request.form.get("amplitude", type=float),
        )
        if (
            form["kind"] not in KINDS
            or form["track_class"] not in range(2, 6)
            or any(
                v is None or not math.isfinite(v) or abs(v) > 1e9
                for v in [form["feet"], form["amplitude"]]
            )
            or form["feet"] <= 0
        ):
            abort(
                400,
                "Select a listed type and track class, enter a finite amplitude, and enter a positive length.",
            )
        limit = one(
            "SELECT min(amplitude) a,max(amplitude) b,min(feet) c,max(feet) d FROM inspections WHERE kind=?",
            (form["kind"],),
        )
        form["outside"] = not (
            limit["a"] <= form["amplitude"] <= limit["b"]
            and limit["c"] <= form["feet"] <= limit["d"]
        )
        form["priority"] = models.priority(
            app.config["MODEL_DIR"] / "priority.joblib", form
        )
        with db():
            if source:
                db().execute("BEGIN IMMEDIATE")
                previous = latest_reading(source["id"])
                if previous and all(previous.get(k) == v for k, v in form.items()):
                    return redirect(url_for("inspect", check=previous["id"]), 303)
            key = (
                db()
                .execute(
                    "INSERT INTO checks(kind,payload) VALUES ('measurement',?)",
                    (json.dumps(form),),
                )
                .lastrowid
            )
            if source:
                db().execute(
                    "INSERT INTO photo_readings(measurement_check,photo_check) VALUES (?,?)",
                    (key, source["id"]),
                )
        return redirect(url_for("inspect", check=key), 303)

    @app.get("/photos/<int:key>/markings")
    def markings(key):
        p = one("SELECT * FROM photos WHERE id=?", (key,)) or abort(404)
        boxes = rows(
            "SELECT class_id, cx-width/2 x, cy-height/2 y, width w, height h FROM annotations WHERE photo=? ORDER BY rowid",
            (key,),
        )
        target = reference_record()
        check = request.args.get("check", type=int)
        if check and not one(
            "SELECT id FROM checks WHERE id=? AND source_photo=?", (check, key)
        ):
            check = None
        return render_template(
            "markings.html",
            nav="plan" if target else "inspect",
            p=p,
            boxes=boxes,
            check=check,
            target=target,
            roster=engineer_roster() if target else [],
            existing=(
                one(
                    "SELECT * FROM record_references WHERE record=? AND photo=?",
                    (target["id"], key),
                )
                if target
                else None
            ),
        )

    @app.post("/records/<int:key>/reference/<int:photo>")
    def save_reference(key, photo):
        record(key)
        one("SELECT id FROM photos WHERE id=?", (photo,)) or abort(404)
        reviewer = engineer_by_id(request.form.get("engineer", type=int))
        basis = request.form.get("basis", "").strip()
        if request.form.get("confirmed") != "yes" or not 10 <= len(basis) <= 600:
            abort(
                400,
                "Confirm the match and explain in 10–600 characters how you verified the same damage.",
            )
        with db():
            db().execute(
                """INSERT INTO record_references(record,photo,reviewer,basis) VALUES (?,?,?,?)
                            ON CONFLICT(record,photo) DO NOTHING""",
                (key, photo, reviewer["name"], basis),
            )
        flash(f"Reference photo {photo} linked to record {key}.")
        return redirect(url_for("plan", key=key, _anchor="record-photos"), 303)

    @app.post("/records/<int:key>/reference/<int:photo>/remove")
    def remove_reference(key, photo):
        record(key)
        with db():
            db().execute(
                "DELETE FROM record_references WHERE record=? AND photo=?", (key, photo)
            )
        flash("Reference link removed from this record.")
        return redirect(url_for("plan", key=key, _anchor="record-photos"), 303)

    @app.get("/photos")
    def photos():
        target = reference_record()
        split = request.args.get("split", "all")
        if split not in ("train", "valid", "test", "all"):
            abort(400, "Choose a listed photo collection.")
        group = request.args.get("group", "")
        mark = request.args.get("mark", "")
        q = request.args.get("q", "").strip()
        if q and not q.isdecimal():
            abort(400, "Enter a numeric photo number.")
        where, params = [], []
        if q:
            where.append("id=?")
            params.append(q)
        if mark == "marked":
            where.append("box_count>0")
        elif mark == "empty":
            where.append("box_count=0")
        elif mark:
            abort(400, "Choose a listed markings filter.")
        if split != "all":
            where.append("split=?")
            params.append(split)
        if group:
            if group not in [str(i) for i in range(10)]:
                abort(400, "Choose a group from 0 to 9.")
            where.append("(',' || classes || ',') LIKE ?")
            params.append(f"%,{group},%")
        clause = " WHERE " + " AND ".join(where) if where else ""
        total = one("SELECT COUNT(*) n FROM photos" + clause, params)["n"]
        pages = max(1, math.ceil(total / PAGE))
        page = min(pages, max(1, request.args.get("page", 1, type=int)))
        items = rows(
            "SELECT * FROM photos" + clause + " ORDER BY id LIMIT ? OFFSET ?",
            [*params, PAGE, (page - 1) * PAGE],
        )
        return render_template(
            "photos.html",
            nav="plan" if target else "inspect",
            items=items,
            target=target,
            total=total,
            pages=pages,
            page=page,
            split=split,
            group=group,
            q=q,
            mark=mark,
        )

    @app.get("/records")
    def records():
        q = request.args.get("q", "").strip()
        if q and not q.isdecimal():
            abort(400, "Enter a numeric record number.")
        filters = {
            "line": request.args.get("line", ""),
            "track": request.args.get("track", ""),
            "kind": request.args.get("kind", ""),
            "priority": request.args.get("priority", ""),
        }
        where, params = [], []
        group = request.args.get("group", "all")
        if group not in ("all", "photo", "archive"):
            abort(400, "Choose a finding group.")
        if group != "all":
            predicate = "EXISTS" if group == "photo" else "NOT EXISTS"
            where.append(predicate + " (SELECT 1 FROM photo_findings f WHERE f.record_id=i.id)")
        station_clause, station_params = punjab_demo.station_filter()
        if station_clause:
            where.append(station_clause)
            params.extend(station_params)
        if q:
            where.append("i.id=?")
            params.append(q)
        for col, value in filters.items():
            if value:
                where.append("i." + col + "=?")
                params.append(value)
        marker = request.args.get("marker", "").strip()
        if marker:
            try:
                kilometre = float(marker)
            except ValueError:
                abort(400, "Enter a kilometre marker, for example 377.221.")
            if not math.isfinite(kilometre) or kilometre < 0:
                abort(400, "Enter a finite kilometre marker of zero or more.")
            where.append("i.mile BETWEEN ? AND ?")
            params.extend(
                [(kilometre - 0.5) / KM_PER_MILE, (kilometre + 0.5) / KM_PER_MILE]
            )
        repeat = request.args.get("repeat") == "1"
        if repeat:
            where.append(
                f"EXISTS(SELECT 1 FROM inspections h WHERE {repeat_condition()})"
            )
            where.append(
                "NOT EXISTS(SELECT 1 FROM tasks assigned WHERE assigned.record=i.id)"
            )
        clause = " WHERE " + " AND ".join(where) if where else ""
        assignment = request.args.get("assignment", "all")
        if assignment not in ("all", "open", "assigned"):
            abort(400, "Choose a valid assignment status.")
        scope = " FROM inspections i LEFT JOIN tasks t ON t.record=i.id"
        counts = one("SELECT COUNT(*) AS total, COUNT(t.record) AS assigned" + scope + clause, params)
        totals = {"all": counts["total"], "assigned": counts["assigned"],
                  "open": counts["total"] - counts["assigned"]}
        if assignment != "all":
            clause += (" AND " if where else " WHERE ") + (
                "t.record IS NULL" if assignment == "open" else "t.record IS NOT NULL"
            )
        total = totals[assignment]
        pages = max(1, math.ceil(total / PAGE))
        page = min(pages, max(1, request.args.get("page", 1, type=int)))
        order = ("i.inspected DESC,i.id" if repeat else
                 "(t.record IS NOT NULL), (f.record_id IS NULL), (i.priority!='RED'), f.record_id DESC, i.id")
        items = rows(
            "SELECT i.*, t.visit, f.archive_example FROM inspections i LEFT JOIN tasks t ON t.record=i.id "
            "LEFT JOIN photo_findings f ON f.record_id=i.id"
            + clause
            + " ORDER BY "
            + order
            + " LIMIT ? OFFSET ?",
            [*params, PAGE, (page - 1) * PAGE],
        )
        return render_template(
            "records.html",
            nav="plan",
            assignment=assignment,
            totals=totals,
            items=items,
            group=group,
            total=total,
            page=page,
            pages=pages,
            q=q,
            filters=filters,
            repeat=repeat,
            marker=marker,
            lines=rows("SELECT DISTINCT line FROM inspections ORDER BY line"),
            tracks=rows("SELECT DISTINCT track FROM inspections ORDER BY track"),
        )

    @app.get("/records/example")
    def available_example():
        station_clause, params = punjab_demo.station_filter()
        scope = " AND " + station_clause if station_clause else ""
        group = request.args.get("group", "all")
        if group not in ("all", "photo", "archive"):
            abort(400, "Choose a finding group.")
        if group != "all":
            scope += (" AND EXISTS" if group == "photo" else " AND NOT EXISTS") + " (SELECT 1 FROM photo_findings f WHERE f.record_id=i.id)"
        selected = one(
            "SELECT i.id FROM inspections i WHERE NOT EXISTS "
            "(SELECT 1 FROM tasks t WHERE t.record=i.id)" + scope
            + " ORDER BY (i.id=4) DESC,i.id LIMIT 1", params
        )
        if selected is None:
            if station_clause or group != "all":
                flash("No unassigned findings in this selection.")
                return redirect(url_for("records", station=request.args.get("station"),group=group))
            flash(
                "All example records have a visit. Open a saved visit to review its findings."
            )
            return redirect(url_for("visits"))
        return redirect(url_for("plan", key=selected["id"]))

    @app.get("/records/<int:key>")
    def plan(key):
        selected = record(key)
        area = nearby(selected)
        order = request.args.get("order", "milepost")
        if order == "milepost":
            area.sort(key=lambda item: (item["mile"], item["id"]))
        field, references = record_photos(key)
        roster = engineer_roster()
        selected_task = one(
            """SELECT t.visit,v.inspector,l.landmark FROM tasks t JOIN visits v ON v.id=t.visit
                            LEFT JOIN visit_locations l ON l.visit=t.visit WHERE t.record=?""",
            (key,),
        )
        return render_template(
            "plan.html",
            roster=roster,
            recommended=roster[0],
            field=field,
            references=references,
            selected_task=selected_task,
            nav="plan",
            r=one("SELECT * FROM demo_inspections WHERE id=?", (key,)),
            area=area,
            earlier=nearby(selected, True),
            order=order,
            available=sum(row["visit"] is None for row in area),
        )

    @app.post("/records/<int:key>/assign")
    def assign(key):
        name = request.form.get("inspector", "").strip()
        landmark = request.form.get("landmark", "").strip()
        if len(landmark) > 140:
            abort(400, "Use up to 140 characters for the meeting point.")
        automatic = request.form.get("mode") == "auto"
        engineer_id = request.form.get("engineer_id", type=int)
        if not automatic and engineer_id is not None:
            name = engineer_by_id(engineer_id)["name"]
        if not automatic and not 1 <= len(name) <= 80:
            abort(400, "Enter an inspector name between 1 and 80 characters.")
        with db():
            db().execute("BEGIN IMMEDIATE")
            found = nearby(record(key))
            new = [r["id"] for r in found if r["visit"] is None]
            if new:
                if automatic:
                    suggested = engineer_roster()[0]
                    if request.form.get("expected_engineer", type=int) != suggested[
                        "id"
                    ] or request.form.get("expected_count", type=int) != len(new):
                        flash(
                            "Availability changed before you confirmed. Review the updated engineer and finding count, then assign."
                        )
                        return redirect(url_for("plan", key=key, _anchor="assign"), 303)
                    name = suggested["name"]
                visit = (
                    db()
                    .execute("INSERT INTO visits(inspector) VALUES (?)", (name,))
                    .lastrowid
                )
                db().executemany(
                    "INSERT INTO tasks(record,visit) VALUES (?,?)",
                    [(n, visit) for n in new],
                )
                db().execute(
                    "INSERT INTO visit_locations(visit,anchor_record,landmark) VALUES (?,?,?)",
                    (visit, key, landmark),
                )
                flash(f"Visit {visit} assigned to {name}.")
            else:
                visit = found[0]["visit"]
                flash(
                    "These findings already belong to saved visits. Open each visit from the location page."
                )
        return redirect(url_for("visit", key=visit), 303)

    @app.get("/visits")
    def visits():
        status = request.args.get("status", "")
        if status and status not in (*STATUSES, "open"):
            abort(400, "Choose a listed status.")
        sql = """SELECT v.*,COUNT(t.record) AS total,SUM(t.status='Reviewed') AS reviewed,
               SUM(t.status='Follow-up needed') AS followup,MIN(i.line) AS line,MIN(i.track) AS track,l.landmark,anchor.mile AS anchor_mile
               FROM visits v LEFT JOIN visit_locations l ON l.visit=v.id LEFT JOIN inspections anchor ON anchor.id=l.anchor_record JOIN tasks t ON t.visit=v.id JOIN inspections i ON i.id=t.record"""
        args = []
        if status == "open":
            sql += " WHERE EXISTS(SELECT 1 FROM tasks s WHERE s.visit=v.id AND s.status!='Reviewed')"
        elif status:
            sql += (
                " WHERE EXISTS(SELECT 1 FROM tasks s WHERE s.visit=v.id AND s.status=?)"
            )
            args.append(status)
        items = rows(sql + " GROUP BY v.id ORDER BY v.id DESC", args)
        totals = one(
            "SELECT SUM(status='Assigned') open,SUM(status='Follow-up needed') followup,SUM(status='Reviewed') reviewed FROM tasks"
        )
        return render_template(
            "visits.html", nav="visits", items=items, totals=totals, status=status
        )

    @app.get("/visits/<int:key>")
    def visit(key):
        v = one(
            """SELECT v.*,l.landmark,l.anchor_record,i.line,i.track,i.mile
                   FROM visits v LEFT JOIN visit_locations l ON l.visit=v.id
                   LEFT JOIN inspections i ON i.id=l.anchor_record WHERE v.id=?""",
            (key,),
        ) or abort(404)
        tasks = rows(
            "SELECT i.*, t.note,t.status,t.version FROM tasks t JOIN inspections i ON i.id=t.record WHERE t.visit=? ORDER BY i.mile,i.id",
            (key,),
        )
        log = rows(
            "SELECT r.* FROM reviews r JOIN tasks t ON t.record=r.record WHERE t.visit=? ORDER BY r.id DESC",
            (key,),
        )
        linked = rows(
            "SELECT e.record,c.id,c.payload FROM evidence e JOIN checks c ON c.id=e.check_id JOIN tasks t ON t.record=e.record WHERE t.visit=? ORDER BY c.id DESC",
            (key,),
        )
        evidence = {}
        for item in linked:
            evidence.setdefault(item["record"], []).append(
                dict(id=item["id"], title=json.loads(item["payload"])["title"])
            )
        references = {}
        for row in rows(
            """SELECT rr.* FROM record_references rr JOIN tasks t ON t.record=rr.record
                           WHERE t.visit=? ORDER BY rr.created DESC,rr.photo""",
            (key,),
        ):
            references.setdefault(row["record"], []).append(row)
        return render_template(
            "visit.html",
            nav="visits",
            v=v,
            tasks=tasks,
            log=log,
            evidence=evidence,
            references=references,
        )

    @app.post("/visits/<int:key>/records/<int:rid>/photo")
    def attach_photo(key, rid):
        one("SELECT record FROM tasks WHERE record=? AND visit=?", (rid, key)) or abort(
            404
        )
        upload = request.files.get("image")
        if not upload or not upload.filename:
            abort(400, "Choose a field photo to attach.")
        try:
            data = models.prepare_photo(upload.stream)
        except ValueError as e:
            abort(400, str(e))
        title = Path(upload.filename.replace(chr(92), "/")).name[:100]
        payload = scan(title, data)
        with db():
            check = (
                db()
                .execute(
                    "INSERT INTO checks(kind,image,payload) VALUES ('photo',?,?)",
                    (data, json.dumps(payload)),
                )
                .lastrowid
            )
            db().execute(
                "INSERT INTO evidence(check_id,record) VALUES (?,?)", (check, rid)
            )
        flash(f"Field photo saved with record {rid}.")
        return redirect(url_for("inspect", check=check), 303)

    @app.post("/visits/<int:key>/records/<int:rid>")
    def review(key, rid):
        status = request.form.get("status", "")
        note = request.form.get("note", "").strip()
        version = request.form.get("version", type=int)
        if status not in STATUSES or len(note) > 1200 or version is None:
            abort(
                400, "Choose a status and use at most 1,200 characters for your note."
            )
        with db():
            changed = db().execute(
                "UPDATE tasks SET status=?,note=?,version=version+1 WHERE visit=? AND record=? AND version=?",
                (status, note, key, rid, version),
            )
            if not changed.rowcount:
                abort(
                    409,
                    "This finding has changed. Return to the visit and reload its latest notes.",
                )
            db().execute(
                "INSERT INTO reviews(record,status,note) VALUES (?,?,?)",
                (rid, status, note),
            )
        flash(f"Record {rid} saved as {status.lower()}.")
        return redirect(url_for("visit", key=key), 303)

    @app.get("/visits.csv")
    def export():
        items = rows("""
            SELECT v.id AS visit_id,v.inspector,t.record AS record_id,i.line,i.track,i.mile,
                   l.landmark,v.created AS assigned_at,i.kind,i.priority,t.status,t.note,
                   (SELECT r.created FROM reviews r WHERE r.record=t.record ORDER BY r.id DESC LIMIT 1) AS reviewed_at
            FROM visits v JOIN tasks t ON t.visit=v.id JOIN inspections i ON i.id=t.record
            LEFT JOIN visit_locations l ON l.visit=v.id ORDER BY v.id,t.record""")
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(
            [
                "visit_id",
                "inspector",
                "record_id",
                "demo_section",
                "line",
                "track",
                "marker_km",
                "milepost",
                "meeting_point",
                "assigned_at_local",
                "last_reviewed_at_local",
                "defect_type",
                "recorded_priority",
                "status",
                "notes",
            ]
        )
        for item in items:
            row = [
                item["visit_id"],
                item["inspector"],
                item["record_id"],
                section_name(item["line"]),
                "" if item["line"] in punjab_demo.FIELD_STATIONS else item["line"],
                item["track"],
                f"{item['mile'] * KM_PER_MILE:.3f}",
                item["mile"],
                item["landmark"] or "",
                local_time(item["assigned_at"]),
                local_time(item["reviewed_at"]),
                item["kind"],
                item["priority"],
                item["status"],
                item["note"],
            ]
            writer.writerow(
                [
                    "'" + value
                    if isinstance(value, str)
                    and value.lstrip().startswith(("=", "+", "-", "@"))
                    else value
                    for value in row
                ]
            )
        return Response(
            "\ufeff" + output.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=visit_report.csv"},
        )

    @app.get("/about")
    def about():
        directory = app.config["MODEL_DIR"]
        p = json.loads((directory / "priority_metrics.json").read_text())
        f = json.loads((directory / "photo_metrics.json").read_text())
        display_file = directory / "display_metrics.json"
        displayed = (
            json.loads(display_file.read_text()) if display_file.exists() else None
        )
        return render_template("about.html", nav="about", p=p, f=f, displayed=displayed)

    for code in [400, 404, 409, 413]:

        def error(e):
            return render_template(
                "error.html", message=e.description, nav="", code=e.code
            ), e.code

        app.register_error_handler(code, error)
    return app
