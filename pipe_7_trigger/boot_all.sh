#!/bin/bash
rm -f /tmp/cam_stop
pkill -f camera_server.py; pkill -f tmp_verdict_server_DELETE_ME; pkill -f tmp_w_connect_DELETE_ME
pkill -f "fallback_loop_[B]"
sleep 2
PY=/home/automaton/venv_onnx/bin/python
nohup $PY /home/automaton/pipe/1_capture/camera_server.py > /tmp/cam_worker.log 2>&1 &
# 카메라 ready 게이트 (최대 60초): cam_status.json 확인 후 진행
for i in $(seq 1 60); do
  if [ -f /tmp/cam_status.json ]; then break; fi
  sleep 1
done
nohup $PY /home/automaton/pipe/5_verdict/tmp_verdict_server_DELETE_ME.py > /tmp/vs_worker.log 2>&1 &
sleep 3
WTH=150 WWIN=86400 WCOOL=10 nohup $PY /home/automaton/pipe/7_trigger/tmp_w_connect_DELETE_ME.py > /tmp/w_worker.log 2>&1 &
NEXTION_PORT=/dev/ttyUSB0 nohup "$PY" /home/automaton/pipe/7_trigger/nextion_boot.py > /tmp/nextion_boot.log 2>&1 &
# 10초 AI캠 촬영+비교 파이프라인 (로드셀 대체, 2026-12-04)
WTH=150 WWIN=86400 WCOOL=10 nohup /home/automaton/venv_onnx/bin/python /home/automaton/pipe/7_trigger/fallback_loop_B.py --camera-trigger --cam-server --still-dir /tmp/fb --outbox-dir /home/automaton/pipe/7_trigger/outbox > /tmp/fb_worker.log 2>&1 &
