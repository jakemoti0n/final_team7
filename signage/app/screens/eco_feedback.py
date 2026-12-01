"""화면 C — 환경 피드백(Eco Feedback): 나무 그림 5단계, 문구 3상태 (PPT 6~8페이지, 원본 제목 'Green Washing').

그림은 단계(0P·25P·50P·75P·100P, eco_state_resolver의 level)마다, 문구는 상태(initial·negative·positive)마다 다르다.
단계마다 문구 파일 + 그림 파일을 '묶음'으로 바꾼다: 두 파일을 모두 정상으로 읽었을 때만 새 묶음으로 교체하고,
아니면 마지막 정상 묶음(없으면 기본 문구 + 그림 자리)을 쓴다.
"""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter, QPen

from ..eco_state_resolver import LEVELS, STATES
from ..renderer.draw import color, draw_badge, rect, sub_rect
from .base import Screen

DEFAULT_TEXTS = {
    "initial": "여러분의 재활용이 이 나무를\n자라게 해요.",
    "negative": "분리수거가 잘 안되고 있어요.\n더욱 노력해 주세요.",
    "positive": "분리수거가 잘 되고 있어요.\n자연이 고마워 해요.",
}


# 단계(level 0~4) → 설정 trees의 키 (원본 그림 「Tree - 0P」 … 「Tree - 100P」)
TREE_KEYS = ("0p", "25p", "50p", "75p", "100p")


class EcoFeedbackScreen(Screen):
    screen_id = "eco_feedback"
    DEFAULTS = {
        "message": {"rect": [96, 200, 800, 520], "font": {"size": 84, "weight": "bold", "min_size": 44,
                                                          "wrap": "shrink_first"},
                    "align": "center", "color": "text"},
        "pending": {"show": True, "rect": [96, 780, 800, 110], "text": "content/text/eco_pending.txt",
                    "default": "평가 준비 중", "font": {"size": 52, "min_size": 28}, "color": "muted"},
        "image": {"rect": [944, 100, 880, 880], "corner_radius": 36},
        "trees": {   # 단계별 묶음. 문구는 상태가 같은 단계끼리 같은 파일을 쓴다
            "0p": {"text": "content/text/eco_initial.txt", "image": "assets/images/tree_0p.png"},
            "25p": {"text": "content/text/eco_negative.txt", "image": "assets/images/tree_25p.png"},
            "50p": {"text": "content/text/eco_negative.txt", "image": "assets/images/tree_50p.png"},
            "75p": {"text": "content/text/eco_positive.txt", "image": "assets/images/tree_75p.png"},
            "100p": {"text": "content/text/eco_positive.txt", "image": "assets/images/tree_100p.png"},
        },
        "mock_badge": {"text": "MOCK", "rect_rel": [0.74, 0.03, 0.23, 0.07]},
    }

    def __init__(self, ctx):
        self._bundles: dict[str, tuple[str, QImage | None]] = {}
        super().__init__(ctx)

    def _bundle(self, tree: str, state: str) -> tuple[str, QImage | None]:
        files = self.cfg["trees"].get(tree) or {}
        text_rel, image_rel = files.get("text"), files.get("image")
        text = self.ctx.content.text(text_rel, "")
        image = self.ctx.content.image(image_rel)
        if self.ctx.content.is_ok(text_rel) and self.ctx.content.is_ok(image_rel):
            self._bundles[tree] = (text, image)
        return self._bundles.get(tree, (DEFAULT_TEXTS[state], None))

    def build_view(self, now: datetime) -> dict:
        result = self.ctx.data.eco_result(now)
        state = result.state if result.state in STATES else "initial"
        level = result.level if result.level in LEVELS and state != "initial" else 0
        tree = TREE_KEYS[level]
        text, image = self._bundle(tree, state)
        pending = ""
        if not result.evaluated and self.cfg["pending"].get("show", True):
            pending = self.ctx.content.text(self.cfg["pending"]["text"], self.cfg["pending"]["default"])
        return {"state": state, "level": level, "tree": tree, "text": text, "image": image, "pending": pending,
                "mock": self.ctx.data.eco_adapter.is_mock}

    def paint(self, p: QPainter, now: datetime) -> None:
        v = self.build_view(now)
        th, c = self.ctx.theme, self.cfg
        m = c["message"]
        self.ctx.text.draw(p, rect(m["rect"]), v["text"], m["font"], color(th, m["color"]), m["align"])
        if v["pending"]:
            pc = c["pending"]
            self.ctx.text.draw(p, rect(pc["rect"]), v["pending"], pc["font"], color(th, pc["color"], "muted"))
        img_rect = rect(c["image"]["rect"])
        if v["image"] is not None:
            self.ctx.images.draw(p, img_rect, v["image"], float(c["image"].get("corner_radius", 0)))
        else:
            # 그림 파일을 한 번도 못 읽었을 때: 빈 자리만 표시
            p.save()
            p.setPen(QPen(color(th, "muted"), 6, Qt.PenStyle.DashLine))
            radius = float(c["image"].get("corner_radius", 0))
            p.drawRoundedRect(img_rect.adjusted(3, 3, -3, -3), radius, radius)
            p.restore()
        if v["mock"]:
            draw_badge(p, self.ctx.fonts, sub_rect(img_rect, c["mock_badge"]["rect_rel"]), c["mock_badge"]["text"],
                       color(th, "demo_badge"), color(th, "background"))
