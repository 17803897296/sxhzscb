# -*- coding: utf-8 -*-
"""fair_server 控制台：status / restart / stop。

设计原则（针对「每次重启都多一条失败任务」）：
  - restart 只杀**子进程**，守护进程还在，1 秒内自动拉起新子进程。
    因为常驻的后台任务（守护）从未退出，不会产生失败提示。
  - stop 才真正结束守护，属于正常退出。
  - 找不到守护（老的手动启动方式）时，restart 退化为：结束占用 8102 的进程，
    并提示用 `python fair_service.py` 重新起守护。
"""
from __future__ import annotations

import os
import socket
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.environ.get("FAIR_PORT") or 8102)
SVC_PID = os.path.join(HERE, ".fair_service.pid")
CHILD_PID = os.path.join(HERE, ".fair_child.pid")
STOP = os.path.join(HERE, ".fair_service.stop")


def _read(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return int((f.read() or "0").strip() or 0)
    except Exception:
        return 0


def _alive(pid: int) -> bool:
    if not pid:
        return False
    if os.name == "nt":
        import subprocess
        r = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid],
                           capture_output=True, text=True, errors="ignore")
        return str(pid) in (r.stdout or "")
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _port_busy() -> bool:
    s = socket.socket()
    s.settimeout(0.4)
    try:
        s.connect(("127.0.0.1", PORT))
        return True
    except OSError:
        return False
    finally:
        s.close()


def _kill(pid: int) -> None:
    if not _alive(pid):
        return
    if os.name == "nt":
        import subprocess
        subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                       capture_output=True)
    else:
        import signal
        os.kill(pid, signal.SIGTERM)


def status() -> int:
    svc, child = _read(SVC_PID), _read(CHILD_PID)
    busy = _port_busy()
    print("端口 %d：%s" % (PORT, "LISTENING" if busy else "空闲"))
    print("守护进程：%s" % (("pid %d 运行中" % svc) if _alive(svc) else "未运行"))
    print("服务子进程：%s" % (("pid %d 运行中" % child) if _alive(child) else "未运行"))
    return 0 if busy else 1


def restart() -> int:
    child, svc = _read(CHILD_PID), _read(SVC_PID)
    if not _alive(svc):
        print("守护未运行。若是老方式手动起的服务，先结束占用端口的进程，"
              "再用 `python fair_service.py` 起守护。")
        return 2
    if not _alive(child):
        print("守护在跑但子进程不在，等待自动拉起…")
    else:
        print("结束子进程 pid %d（守护会自动拉起）" % child)
        _kill(child)
    for _ in range(40):                     # 最多等 20 秒
        if _port_busy():
            print("服务已恢复，端口 %d 正常监听" % PORT)
            return 0
        time.sleep(0.5)
    print("等待超时：端口仍未监听，请查看 _server_console.log")
    return 1


def stop() -> int:
    svc, child = _read(SVC_PID), _read(CHILD_PID)
    if not _alive(svc):
        print("守护未运行")
        return 1
    with open(STOP, "w", encoding="utf-8") as f:
        f.write("stop")
    _kill(child)
    for _ in range(20):
        if not _alive(svc):
            print("守护已退出")
            try:
                os.remove(STOP)
            except Exception:
                pass
            return 0
        time.sleep(0.5)
    print("守护未在 10 秒内退出")
    return 1


def main() -> int:
    act = (sys.argv[1] if len(sys.argv) > 1 else "status").lower()
    if act == "status":
        return status()
    if act == "restart":
        return restart()
    if act == "stop":
        return stop()
    print("用法：python fair_ctl.py [status|restart|stop]")
    return 2


if __name__ == "__main__":
    sys.exit(main())
