"""Draws the FPS / latency overlay (R32). The Phase 4 GUI can reuse this."""

import cv2


def draw_overlay(image, label, fps, latency_ms, dropped):
    """Return a COPY of `image` with a status bar. The original is shared, so never edited."""
    out = image.copy()
    text = f"{label}  {fps:.0f} fps"
    if latency_ms is not None:
        text += f"  +{latency_ms:.0f} ms"
    text += f"  dropped {dropped}"
    cv2.rectangle(out, (0, 0), (out.shape[1], 22), (0, 0, 0), -1)
    cv2.putText(out, text, (6, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1,
                cv2.LINE_AA)
    return out