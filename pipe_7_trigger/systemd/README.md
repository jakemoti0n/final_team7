# general-fill systemd scheduler

## 설치 (4줄)
1. `sudo cp pipe_7_trigger/systemd/general-fill.* /etc/systemd/system/`
2. `sudo systemctl daemon-reload`
3. `sudo systemctl enable --now general-fill.timer`
4. `systemctl status general-fill.timer && systemctl list-timers | grep general-fill`

## cron 대안 (1줄)
cron 사용 시: `*/5 * * * * /home/automaton/venv_onnx/bin/python /home/automaton/pipe/7_trigger/general_fill.py --once`

## 로그 확인법
- `journalctl -u general-fill.service --since today`
- 파일 로그 사용 시: `tail -f /tmp/general-fill.log`
- 상태/이력: `cat /tmp/general-fill-state.json /tmp/general-fill-history.json`
