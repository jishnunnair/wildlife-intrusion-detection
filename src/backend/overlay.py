import cv2

COLORS = {
    "critical": (115, 124, 222),
    "high": (86, 174, 227),
    "medium": (133, 203, 216),
    "low": (122, 175, 76),
    "unclassified": (180, 180, 180),
}


def draw_label(image, label, x, baseline_y, color, scale=0.55):
    height, width = image.shape[:2]
    if min(height, width) < 8:
        return
    font = cv2.FONT_HERSHEY_SIMPLEX
    (length, ascent), descent = cv2.getTextSize(label, font, scale, 1)
    scale *= min(1.0, (width - 6) / max(1, length), (height - 6) / (ascent + descent))
    (length, ascent), descent = cv2.getTextSize(label, font, scale, 1)
    x = max(2, min(x, width - length - 3))
    y = max(ascent + 2, min(baseline_y, height - descent - 3))
    cv2.rectangle(image, (x - 2, y - ascent - 2), (x + length + 2, y + descent + 2), (18, 30, 23), -1)
    cv2.putText(image, label, (x, y), font, scale, color, 1, cv2.LINE_AA)


def annotate(frame, animals, levels, threshold=0.50, *, track_prefix=""):
    image = frame.copy()
    h, w = image.shape[:2]

    for animal in animals:
        if animal.score < threshold:
            continue

        level = levels.get(animal.species, "unclassified")
        color = COLORS.get(level, COLORS["unclassified"])

        x1, y1, x2, y2 = [
            int(v * d) for v, d in zip(
                animal.box, (w-1, h-1, w-1, h-1)
            )
        ]

        track = f"{track_prefix}{animal.track}" if animal.track is not None else "-"
        label = f"{animal.species.upper()} {animal.score:.0%} | ID: {track} | {level.upper()}"

        cv2.rectangle(image, (x1, y1), (x2, y2), color, 2)

        draw_label(image, label, x1, y1 - 6, (235, 245, 239))

    return image
