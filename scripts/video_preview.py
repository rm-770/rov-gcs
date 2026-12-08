"""A 2x2 camera grid for checking the video pipeline. Esc or closing the window quits."""

import cv2
import pygame

from gcs.core.config import load_config
from gcs.core.eventbus import EventBus, drain
from gcs.core.events import CameraFrame, CameraStatus
from gcs.core.logging_setup import setup_logging
from gcs.video.overlay import draw_overlay
from gcs.video.receiver import VideoViewer

CELL_W, CELL_H = 480, 360


def main():
    config = load_config()
    setup_logging(level="INFO", logfile="logs/preview.log")
    bus = EventBus()
    frames = bus.subscribe(CameraFrame, maxsize=8)
    statuses = bus.subscribe(CameraStatus, maxsize=20)
    viewer = VideoViewer(bus, config["video"])
    viewer.start()

    pygame.init()
    screen = pygame.display.set_mode((CELL_W * 2, CELL_H * 2))
    pygame.display.set_caption("Camera preview")
    font = pygame.font.SysFont(None, 36)
    clock = pygame.time.Clock()
    latest, online = {}, {}

    running = True
    while running:
        for event in pygame.event.get():
            if event.type == pygame.QUIT or (
                event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE
            ):
                running = False
        # The bus drops NEW events when a queue is full, so always drain and keep the newest.
        for frame in drain(frames):
            latest[frame.camera_id] = frame
        for status in drain(statuses):
            online[status.camera_id] = status.online

        screen.fill((20, 20, 20))
        for slot, cid in enumerate(config["video"]["cameras"][:4]):
            x, y = (slot % 2) * CELL_W, (slot // 2) * CELL_H
            frame = latest.get(cid)
            if frame is not None and online.get(cid):
                image = cv2.resize(frame.image, (CELL_W, CELL_H))
                image = draw_overlay(image, f"CAM {cid}", frame.fps, frame.latency_ms,
                                     frame.dropped)
                rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
                screen.blit(pygame.image.frombuffer(rgb.tobytes(), (CELL_W, CELL_H), "RGB"),
                            (x, y))
            else:
                text = font.render(f"CAM {cid}  OFFLINE", True, (200, 80, 80))
                screen.blit(text, (x + 20, y + CELL_H // 2))
        pygame.display.flip()
        clock.tick(30)

    viewer.stop()
    viewer.join(2.0)
    pygame.quit()


if __name__ == "__main__":
    main()