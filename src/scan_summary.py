"""Photo-space measurements and explainable flags for the inspection review queue."""
from math import ceil, floor


def no_automatic_flag(result, reading=None):
    surface = result.get("surface") or {}
    return (not reading and surface.get("state") == "graded" and surface.get("grade") == 0
            and (result.get("alignment") or {}).get("state") == "unflagged"
            and not result.get("boxes"))


def review_flag(result, reading=None):
    alignment = result.get("alignment") or {}
    surface = result.get("surface") or {}
    grade = surface.get("grade") if surface.get("state") == "graded" else None
    priority = reading.get("priority") if reading and not reading.get("outside") else None
    if alignment.get("state") == "flagged":
        return ("RED", "SHIFT", "The alignment check marked a possible break or sideways shift.")
    if priority == "RED":
        return ("RED", "VISUAL", "The measurements linked to this photo returned red priority.")
    if grade == 7:
        return ("RED", "WEAR", "The surface model estimated grade 7 of 7, its severe material-loss class.")
    if reading and reading.get("outside"):
        return ("", "VISUAL", "The linked readings are outside the model’s range. Ask an engineer to review them.")
    if priority == "YEL":
        return ("YEL", "VISUAL", "The measurements linked to this photo returned yellow priority.")
    if alignment.get("state") != "unflagged":
        return ("", "VISUAL", "The rail edges could not be assessed. Review the image or take another photo.")
    if grade is not None and 1 <= grade <= 6:
        return ("YEL", "WEAR", f"The surface model estimated grade {grade} of 7. Follow up on the visible wear.")
    if no_automatic_flag(result, reading):
        return ("", "VISUAL", "The surface model estimated grade 0 and the scan highlighted no areas. No flag proposed.")
    return ("", "VISUAL", "The scan has too little evidence to choose a priority. Review the marked areas or take another photo.")


def box_sizes(boxes, width, height):
    def span(start, length, limit):
        lower = max(0, min(limit, floor(start * limit)))
        upper = max(0, min(limit, ceil((start + length) * limit - 1e-9)))
        return max(0, upper - lower)
    return [(span(b["x"], b["w"], width), span(b["y"], b["h"], height)) for b in boxes]
