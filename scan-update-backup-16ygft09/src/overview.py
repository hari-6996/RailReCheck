"""Current inspection work shown on the Overview page."""
from flask import abort, render_template, request

from .store import one, repeat_condition, repeat_queue, rows


def render_overview(hero_photo):
    repeat_count = one(f"""
        SELECT COUNT(*) n FROM inspections i
        WHERE i.priority='RED'
          AND NOT EXISTS (SELECT 1 FROM tasks t WHERE t.record=i.id)
          AND EXISTS (SELECT 1 FROM inspections h WHERE {repeat_condition()})
    """)["n"]
    task_counts = one("""
        SELECT COUNT(DISTINCT visit) open_visits,
               COUNT(CASE WHEN status='Follow-up needed' THEN 1 END) followups
        FROM tasks WHERE status!='Reviewed'
    """)
    photo_count = one("""
        SELECT COUNT(*) n FROM photo_findings f
        WHERE NOT EXISTS (SELECT 1 FROM tasks t WHERE t.record=f.record_id)
    """)["n"]
    counts = {"repeat": repeat_count, "followup": task_counts["followups"], "photo": photo_count}
    default = "followup" if counts["followup"] else "photo" if photo_count else "repeat"
    queue = request.args.get("queue", default)
    if queue not in counts:
        abort(400, "Choose a listed inspection queue.")

    if queue == "repeat":
        findings = repeat_queue(limit=5)
    elif queue == "photo":
        findings = rows("""
            SELECT i.id, i.kind, i.line, i.track, i.mile, i.priority,
                   f.archive_example, f.check_id, c.source_photo
            FROM photo_findings f JOIN inspections i ON i.id=f.record_id
            JOIN checks c ON c.id=f.check_id
            WHERE NOT EXISTS (SELECT 1 FROM tasks t WHERE t.record=i.id)
            ORDER BY (i.priority='RED') DESC, f.check_id DESC LIMIT 5
        """)
    else:
        findings = rows("""
            SELECT i.id, i.kind, i.line, i.track, i.mile, i.priority,
                   t.visit, t.note, v.inspector
            FROM tasks t JOIN inspections i ON i.id=t.record JOIN visits v ON v.id=t.visit
            WHERE t.status='Follow-up needed'
            ORDER BY (i.priority='RED') DESC, t.visit DESC, i.id LIMIT 5
        """)
    visits = rows("""
        SELECT v.id, v.inspector, COUNT(*) total, SUM(t.status='Reviewed') reviewed,
               SUM(t.status='Follow-up needed') followups
        FROM visits v JOIN tasks t ON t.visit=v.id
        GROUP BY v.id HAVING SUM(t.status!='Reviewed')>0
        ORDER BY (SUM(t.status='Follow-up needed')>0) DESC, v.id DESC LIMIT 3
    """)
    activity = rows("""
        SELECT r.record, r.status, r.created, t.visit, v.inspector
        FROM reviews r JOIN tasks t ON t.record=r.record JOIN visits v ON v.id=t.visit
        ORDER BY r.id DESC LIMIT 4
    """)
    return render_template("dashboard.html", nav="dashboard", hero_photo=hero_photo,
                           queue=queue, counts=counts, findings=findings, visits=visits,
                           open_visits=task_counts["open_visits"], activity=activity)
