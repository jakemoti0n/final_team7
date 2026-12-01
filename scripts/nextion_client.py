"""Nextion 디스플레이 페이지 이동 클라이언트 (진단용, 운영은 nextion_flow 사용).

확정 배선 (MEMO 2026-11-26): UART2, Nextion TX->Pi 29번(RXD2), RX->Pi 7번(TXD2),
공통 GND, /dev/ttyAMA2, 9600 고정. 아래 구 표기(/dev/serial0·8/10번)는 구 배선 잔재로
사용하지 않는다.
Pi 설정: serial console 해제 + pyserial 설치 필요.
  sudo raspi-config -> Interface -> Serial: login shell No, hardware Yes
  pip install pyserial
포트: /dev/serial0, 기본 9600 (Nextion Editor baud와 일치시킬 것).

프로토콜: 'page <이름>' + 0xFF 0xFF 0xFF
"""
import time

try:
    import serial
except ImportError:
    serial = None

PORT = "/dev/serial0"
BAUD = 9600

# 클래스 번호(0~10) -> Nextion 페이지 이름. 페이지명 확정되면 여기만 수정.
CLASS_PAGE = {
    0: "paper",
    1: "carton",
    2: "cup",
    3: "can",
    4: "glass",
    5: "pet",
    6: "plastic",
    7: "vinyl",
    8: "foam",
    9: "battery",
    10: "general",
}
IDLE_PAGE = "idle"  # 대기 화면 (없으면 None)


def _open(port=PORT, baud=BAUD, timeout=1.0):
    if serial is None:
        raise RuntimeError("pyserial 없음: pip install pyserial")
    return serial.Serial(port, baud, timeout=timeout)


def goto_page(page, port=PORT, baud=BAUD):
    """이름 지정 페이지로 이동. 성공 시 True."""
    ser = _open(port, baud)
    try:
        ser.write(b"\xff\xff\xff")  # 버퍼 정리
        time.sleep(0.05)
        ser.reset_input_buffer()
        ser.write(f'page {page}'.encode() + b"\xff\xff\xff")
        time.sleep(0.1)
        resp = ser.read(4)
        return resp[:1] in (b"\x01", b"")  # 0x01=성공, 무응답=대부분 정상
    finally:
        ser.close()


def show_class(cls_id, port=PORT, baud=BAUD):
    """분류 번호(0~10)에 맞는 페이지로 이동."""
    page = CLASS_PAGE.get(int(cls_id))
    if page is None:
        raise ValueError(f"알 수 없는 클래스: {cls_id}")
    return goto_page(page, port, baud)


def show_idle(port=PORT, baud=BAUD):
    if IDLE_PAGE:
        return goto_page(IDLE_PAGE, port, baud)
    return False


if __name__ == "__main__":
    import sys

    arg = sys.argv[1] if len(sys.argv) > 1 else "idle"
    # 숫자면 클래스로, 문자면 페이지명으로
    ok = show_class(int(arg)) if arg.isdigit() else goto_page(arg)
    print("OK" if ok else "FAIL/무응답")
