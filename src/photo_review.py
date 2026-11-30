"""Compare the displayed photo boxes with the original annotations."""

def overlap(box, corners):
    left, top, right, bottom = corners
    x, y, width, height = box["x"], box["y"], box["w"], box["h"]
    common = max(0, min(x + width, right) - max(x, left)) * max(0, min(y + height, bottom) - max(y, top))
    union = width * height + (right - left) * (bottom - top) - common
    return common / union if union else 0


def matched_markings(boxes, source):
    """Follow the offline evaluation rule, one same-label match per archive marking."""
    result = {}
    claimed = set()
    for index, box in enumerate(boxes, start=1):
        eligible = ((overlap(box, row[1:]), number)
                    for number, row in enumerate(source, start=1)
                    if row[0] == box["group"] and number not in claimed)
        amount, number = max(eligible, default=(0, 0))
        if amount >= 0.5:
            result[index] = number
            claimed.add(number)
    return result


def compare_photo(boxes, source):
    matches = matched_markings(boxes, source)
    matched = set(matches.values())
    missed = [dict(number=n, x=x, y=y, w=right-x, h=bottom-y)
              for n, (_, x, y, right, bottom) in enumerate(source, start=1) if n not in matched]
    return dict(matches=matches, missed=missed, original=len(source), extra=len(boxes)-len(matches))
