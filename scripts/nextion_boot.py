"""부팅 완료 후 Nextion을 첫화면(page 1)으로 전환. 실패해도 부팅 안 막음.

사용법 (Pi boot_all.sh 마지막 줄에 추가):
  /home/automaton/venv_onnx/bin/python /home/automaton/pipe/7_trigger/nextion_boot.py &

완료 판정: /tmp/cam_status.json (camera_server 기동 마커) 최대 60초 대기.
 포트: NEXTION_PORT env, 기본 /dev/ttyAMA2 (UART2, MEMO 2026-11-26 확정 배선).
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nextion_flow as flow

if __name__ == '__main__':
    if os.environ.get('NEXTION_PORT'):
        flow.PORT = os.environ['NEXTION_PORT']
    else:
        flow.PORT = '/dev/ttyAMA2'
    for _ in range(60):
        if os.path.exists('/tmp/cam_status.json'):
            break
        time.sleep(1)
    flow.show_idle()
