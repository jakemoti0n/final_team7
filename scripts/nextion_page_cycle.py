
import serial
import time

PORT = "/dev/ttyUSB0"
BAUDRATE = 9600

START_PAGE = 0
END_PAGE = 11
INTERVAL = 2.0  # 페이지 전환 간격 (초)

END_BYTES = b"\xff\xff\xff"

# YOLO 클래스(0~10) -> Nextion 페이지. 0=부팅 1=첫화면 2=프로세싱 3=틀림.
# vinyl->플라스틱(9), can/foam/general->일반(11).
CLASS_PAGE = {0: 4, 1: 5, 2: 6, 3: 11, 4: 7, 5: 8, 6: 9, 7: 9, 8: 11, 9: 10, 10: 11}


def show_class(ser, cls_id):
    change_page(ser, CLASS_PAGE[int(cls_id)])


def change_page(ser, page_number):
    command = f"page {page_number}"
    try:
        ser.write(command.encode("ascii") + END_BYTES)
        ser.flush()
    except OSError:
        print(f"TX FAIL: page {page_number}")
        return False

    print(f"Changed to Page {page_number}")
    return True


def main():
    with serial.Serial(
        port=PORT,
        baudrate=BAUDRATE,
        timeout=1
    ) as ser:

        time.sleep(0.5)

        print("Nextion Page Cycle Started")

        try:
            while True:
                for page in range(START_PAGE, END_PAGE + 1):
                    change_page(ser, page)
                    time.sleep(INTERVAL)

        except KeyboardInterrupt:
            print("\nPage Cycle Stopped")


if __name__ == "__main__":
    main()
