"""Nextion 흐름 제어: 무게감지->프로세싱(2)->결과페이지. 송신 전용, 실패해도 본동작 안 막음."""
import os
import time

try:
    import serial
except ImportError:
    serial = None

PORT = os.environ.get("NEXTION_PORT", "/dev/ttyUSB0")
BAUD = 9600

# YOLO 0~10 -> Nextion 페이지. 0=부팅 1=첫화면 2=프로세싱 3=틀림.
# vinyl->플라스틱(9), can/foam/general->일반(11).
CLASS_PAGE = {0: 4, 1: 5, 2: 6, 3: 11, 4: 7, 5: 8, 6: 9, 7: 9, 8: 11, 9: 10, 10: 11}
PAGE_IDLE = 1
PAGE_PROCESSING = 2
PAGE_WRONG = 3


def _send(cmd):
    """송신 전용. 실패해도 예외 없이 False."""
    if serial is None:
        return False
    try:
        s = serial.Serial(PORT, BAUD, timeout=0.3, write_timeout=0.3)
        try:
            s.write(cmd.encode("ascii") + b"\xff\xff\xff")
            s.flush()
            return True
        finally:
            s.close()
    except Exception:
        return False


def show_processing():
    return _send(f"page {PAGE_PROCESSING}")


def show_result(cls_id):
    try:
        return _send(f"page {CLASS_PAGE[int(cls_id)]}")
    except (KeyError, ValueError, TypeError):
        return _send(f"page {PAGE_WRONG}")


def show_idle():
    return _send(f"page {PAGE_IDLE}")


def show_wrong():
    return _send(f"page {PAGE_WRONG}")
