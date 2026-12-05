# 7_trigger 목적별 분류 (물리 이동 없음 — Pi 경로 호환 유지)

- trigger(무게): weight_trigger.py, calibrate.py
- capture(촬영): cam_client.py, camera_server.py, change_capture.py
- verdict(판정): verdict.py, novel_filter.py, pair_capture.py
- display(표시): nextion_flow.py, nextion_boot.py, nextion_client.py, jetson_receiver.py, log_server.py
- ship(전송): eco_shipper.py, report_post.py, verdict_server_client.py, general_fill.py
- fallback(비상): fallback_loop_A.py, fallback_loop_B.py
- orchestrate(총괄): run_pipe.py, boot_all.sh, config.json
- 공통(Pi 이식): ../fill_estimator_C.py (verdict·fallback이 import)
