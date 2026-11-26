import csv
import io
import json
import math
import os
import secrets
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

from . import models
from .store import (
    KINDS,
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
SAMPLES = (204, 176, 133)
PAGE = 12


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
    )
    if config:
        app.config.update(config)
    app.teardown_appcontext(close)

    @app.before_request
    def protect_forms():
        if "token" not in session:
            session["token"] = secrets.token_urlsafe(24)
        if request.method == "POST" and not secrets.compare_digest(
            session["token"].encode(), request.form.get("token", "").encode()
        ):
            abort(400, "The form expired. Refresh the page and try again.")

    @app.context_processor
    def context():
        return dict(kinds=KINDS, statuses=STATUSES, token=session.get("token"))

    app.jinja_env.filters["number"] = lambda n: f"{n:,}"
    app.jinja_env.filters["display_priority"] = lambda p: (
        "Yellow" if p == "YEL" else "Red"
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
            hero_photo=SAMPLES[0],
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
        if request.args.get("check", type=int):
            check, result = check_data(request.args["check"])
            mode = check["kind"]
        sample = request.args.get("sample", SAMPLES[0], type=int)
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
            samples=SAMPLES,
            result=result,
            check=check,
            recent=recent,
            linked=(
                one(
                    "SELECT t.visit,e.record FROM evidence e JOIN tasks t ON t.record=e.record WHERE e.check_id=?",
                    (check["id"],),
                )
                if check
                else None
            ),
        )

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
        boxes = models.detect(app.config["MODEL_DIR"] / "rail_photo.onnx", data)
        payload = dict(title=title, boxes=boxes)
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
            key = (
                db()
                .execute(
                    "INSERT INTO checks(kind,payload) VALUES ('measurement',?)",
                    (json.dumps(form),),
                )
                .lastrowid
            )
        return redirect(url_for("inspect", check=key), 303)

    @app.get("/photos/<int:key>/markings")
    def markings(key):
        p = one("SELECT * FROM photos WHERE id=?", (key,)) or abort(404)
        boxes = rows(
            "SELECT class_id, cx-width/2 x, cy-height/2 y, width w, height h FROM annotations WHERE photo=? ORDER BY rowid",
            (key,),
        )
        check = request.args.get("check", type=int)
        if check and not one(
            "SELECT id FROM checks WHERE id=? AND source_photo=?", (check, key)
        ):
            check = None
        return render_template(
            "markings.html", nav="inspect", p=p, boxes=boxes, check=check
        )

    @app.get("/photos")
    def photos():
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
            nav="inspect",
            items=items,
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
            "kind": request.args.get("kind", ""),
            "priority": request.args.get("priority", ""),
        }
        where, params = [], []
        if q:
            where.append("i.id=?")
            params.append(q)
        for col, value in filters.items():
            if value:
                where.append("i." + col + "=?")
                params.append(value)
        repeat = request.args.get("repeat") == "1"
        if repeat:
            where.append(
                f"EXISTS(SELECT 1 FROM inspections h WHERE {repeat_condition()})"
            )
            where.append(
                "NOT EXISTS(SELECT 1 FROM tasks assigned WHERE assigned.record=i.id)"
            )
        clause = " WHERE " + " AND ".join(where) if where else ""
        total = one("SELECT COUNT(*) n FROM inspections i" + clause, params)["n"]
        pages = max(1, math.ceil(total / PAGE))
        page = min(pages, max(1, request.args.get("page", 1, type=int)))
        order = "i.inspected DESC,i.id" if repeat else "i.id"
        items = rows(
            "SELECT i.*, t.visit FROM inspections i LEFT JOIN tasks t ON t.record=i.id"
            + clause
            + " ORDER BY "
            + order
            + " LIMIT ? OFFSET ?",
            [*params, PAGE, (page - 1) * PAGE],
        )
        return render_template(
            "records.html",
            nav="plan",
            items=items,
            total=total,
            page=page,
            pages=pages,
            q=q,
            filters=filters,
            repeat=repeat,
            lines=rows("SELECT DISTINCT line FROM inspections ORDER BY line"),
        )

    @app.get("/records/<int:key>")
    def plan(key):
        selected = record(key)
        area = nearby(selected)
        order = request.args.get("order", "distance")
        if order == "milepost":
            area.sort(key=lambda item: (item["mile"], item["id"]))
        return render_template(
            "plan.html",
            nav="plan",
            r=selected,
            area=area,
            earlier=nearby(selected, True),
            order=order,
            available=sum(row["visit"] is None for row in area),
        )

    @app.post("/records/<int:key>/assign")
    def assign(key):
        name = request.form.get("inspector", "").strip()
        if not 1 <= len(name) <= 80:
            abort(400, "Enter an inspector name between 1 and 80 characters.")
        with db():
            db().execute("BEGIN IMMEDIATE")
            found = nearby(record(key))
            new = [r["id"] for r in found if r["visit"] is None]
            if new:
                visit = (
                    db()
                    .execute("INSERT INTO visits(inspector) VALUES (?)", (name,))
                    .lastrowid
                )
                db().executemany(
                    "INSERT INTO tasks(record,visit) VALUES (?,?)",
                    [(n, visit) for n in new],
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
               SUM(t.status='Follow-up needed') AS followup,MIN(i.line) AS line,MIN(i.track) AS track
               FROM visits v JOIN tasks t ON t.visit=v.id JOIN inspections i ON i.id=t.record"""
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
        v = one("SELECT * FROM visits WHERE id=?", (key,)) or abort(404)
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
        return render_template(
            "visit.html", nav="visits", v=v, tasks=tasks, log=log, evidence=evidence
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
        boxes = models.detect(app.config["MODEL_DIR"] / "rail_photo.onnx", data)
        with db():
            check = (
                db()
                .execute(
                    "INSERT INTO checks(kind,image,payload) VALUES ('photo',?,?)",
                    (data, json.dumps(dict(title=title, boxes=boxes))),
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
        items = rows("""SELECT v.id,v.inspector,t.record,i.line,i.track,i.mile,i.inspected,i.kind,i.priority,t.status,t.note
                      FROM visits v JOIN tasks t ON t.visit=v.id JOIN inspections i ON i.id=t.record ORDER BY v.id,t.record""")
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(
            [
                "visit_id",
                "inspector",
                "record_id",
                "line",
                "track",
                "milepost",
                "inspection_date",
                "defect_type",
                "recorded_priority",
                "status",
                "notes",
            ]
        )
        for item in items:
            writer.writerow(
                [
                    (
                        "'" + v
                        if isinstance(v, str)
                        and v.lstrip().startswith(("=", "+", "-", "@"))
                        else v
                    )
                    for v in item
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
