"""Inspector verification, held-out testing and publication of an area grader."""

import io
import json
from collections import Counter

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

from . import area_grades as ag
from . import models
from .store import db, one, rows

desk = Blueprint("grade_desk", __name__, url_prefix="/area-grades")


def marked_area(source, key, number):
    if number < 1:
        abort(404)
    if source == "mark":
        photo_id = key
        item = one(
            """SELECT class_id AS 'group',cx-width/2 AS x,cy-height/2 AS y,width AS w,height AS h
                      FROM annotations WHERE photo=? ORDER BY rowid LIMIT 1 OFFSET ?""",
            (key, number - 1),
        )
        if not item:
            abort(404)
        box = dict(item)
    elif source == "check":
        check = one(
            "SELECT source_photo,payload FROM checks WHERE id=? AND kind='photo'",
            (key,),
        )
        if not check or not check["source_photo"]:
            abort(404)
        photo_id = check["source_photo"]
        boxes = json.loads(check["payload"])["boxes"]
        if number > len(boxes):
            abort(404)
        box = boxes[number - 1]
    else:
        abort(404)
    photo = one("SELECT * FROM photos WHERE id=?", (photo_id,)) or abort(404)
    raw = models.bank(current_app.config["PHOTO_BANK"]).read(photo["member"])
    crop, bounds = ag.crop(raw, box)
    sample, content = ag.identity(photo["file_hash"], bounds, crop)
    return photo, box, crop, sample, content


def suggestions():
    # Show varied source recordings and defect categories across both partitions.
    usage = rows(
        "SELECT photo,sequence_name,count(*) n FROM ("
        + ag.LATEST
        + ") GROUP BY photo,sequence_name"
    )
    sequences = Counter()
    photos = Counter()
    for r in usage:
        sequences[r["sequence_name"]] += r["n"]
        photos[r["photo"]] = r["n"]
    options = {"Training": {}, "Test": {}}
    for p in rows(
        "SELECT id,member,classes,box_count FROM photos WHERE box_count>0 ORDER BY id"
    ):
        seq = ag.sequence_name(p["member"])
        candidates = options[ag.partition(seq)]
        rank = (photos[p["id"]], p["id"])
        if seq not in candidates or rank < candidates[seq][0]:
            candidates[seq] = (
                rank,
                {"id": p["id"], "count": p["box_count"], "seq": seq},
            )
    chosen = []
    for part, candidates in options.items():
        ordered = sorted(
            candidates.values(), key=lambda t: (sequences[t[1]["seq"]], t[0])
        )
        chosen.extend(dict(p, part=part) for _, p in ordered[:2])
    return chosen


@desk.get("/")
def scan_entry():
    return redirect(url_for("inspect"))


@desk.get("/training")
def home():
    labels = ag.load_labels(db(), include_features=False)
    model = one(
        "SELECT revision,report,trained FROM area_grade_model WHERE singleton=1"
    )
    revision = one("SELECT coalesce(max(id),0) n FROM area_grade_labels")["n"]
    return render_template(
        "grade_desk.html",
        nav="inspect",
        status=ag.progress(labels),
        suggestions=suggestions(),
        model=model,
        stale=model and model["revision"] != revision,
        report=json.loads(model["report"]) if model else None,
    )


@desk.route("/<source>/<int:key>/<int:number>", methods=["GET", "POST"])
def verify(source, key, number):
    photo, box, crop, sample, content = marked_area(source, key, number)
    seq = ag.sequence_name(photo["member"])
    latest_sql = (
        "SELECT * FROM area_grade_labels WHERE sample_key=? ORDER BY id DESC LIMIT 1"
    )
    if request.method == "POST":
        grade = request.form.get("grade")
        reviewer = request.form.get("reviewer", "").strip()
        evidence = request.form.get("evidence", "").strip()
        if (
            grade not in ag.OPTIONS
            or not 2 <= len(reviewer) <= 100
            or not 3 <= len(evidence) <= 400
            or request.form.get("verified") != "yes"
        ):
            abort(
                400,
                "Choose a result, give your name and evidence, and confirm you assessed this exact marked area.",
            )
        features = ag.describe(crop).tobytes()
        with db():
            db().execute("BEGIN IMMEDIATE")
            prev = one(latest_sql, (sample,))
            same = prev and (grade, reviewer, evidence) == (
                prev["grade"],
                prev["reviewer"],
                prev["evidence"],
            )
            if not same:
                if request.form.get("previous", type=int) != (
                    prev["id"] if prev else 0
                ):
                    abort(
                        409,
                        "A newer grade was saved. Reopen the area before changing it.",
                    )
                db().execute(
                    """INSERT INTO area_grade_labels
                    (sample_key,crop_hash,photo,sequence_name,detector_class,grade,reviewer,evidence,features)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                    (
                        sample,
                        content,
                        photo["id"],
                        seq,
                        box["group"],
                        grade,
                        reviewer,
                        evidence,
                        features,
                    ),
                )
        flash("Inspector decision saved for this exact area.")
        return redirect(url_for(".verify", source=source, key=key, number=number), 303)
    return render_template(
        "grade_verify.html",
        nav="inspect",
        photo=photo,
        box=box,
        source=source,
        key=key,
        number=number,
        options=ag.OPTIONS,
        previous=one(latest_sql, (sample,)),
        sequence=seq,
        split=ag.partition(seq),
    )


@desk.get("/<source>/<int:key>/<int:number>/detail")
def detail(source, key, number):
    _, _, image, _, _ = marked_area(source, key, number)
    image.thumbnail((480, 480))
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=94)
    out.seek(0)
    return send_file(out, mimetype="image/jpeg")


@desk.post("/train")
def train():
    # Snapshot revisions and labels together, then release the read lock while fitting.
    with db():
        db().execute("BEGIN")
        rev = one("SELECT coalesce(max(id),0) n FROM area_grade_labels")["n"]
        labels = ag.load_labels(db())
    status = ag.progress(labels)
    if status["missing"]:
        flash(
            "Training needs verified examples of " + ", ".join(status["missing"]) + "."
        )
        return redirect(url_for(".home"), 303)
    report, weights = ag.fit(labels)
    with db():
        db().execute("BEGIN IMMEDIATE")
        if one("SELECT max(id) n FROM area_grade_labels")["n"] != rev:
            abort(
                409,
                "The labels changed during training. Run training again to include the new decisions.",
            )
        db().execute(
            """INSERT INTO area_grade_model(singleton,revision,report,weights) VALUES (1,?,?,?)
                        ON CONFLICT(singleton) DO UPDATE SET revision=excluded.revision,report=excluded.report,
                        weights=excluded.weights,trained=CURRENT_TIMESTAMP""",
            (rev, json.dumps(report), weights),
        )
    flash("Training and testing finished. The evaluation is below.")
    return redirect(url_for(".home"), 303)
