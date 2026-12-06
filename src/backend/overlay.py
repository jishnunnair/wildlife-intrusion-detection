import cv2

COLORS = {
    "critical": (0, 0, 255),
    "high": (0, 140, 255),
    "medium": (0, 220, 255),
    "low": (0, 200, 0),
    "unclassified": (180, 180, 180),
}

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

        cv2.putText(
            image, label, (x1, max(20, y1-8)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55, color, 2, cv2.LINE_AA
        )

    return image
