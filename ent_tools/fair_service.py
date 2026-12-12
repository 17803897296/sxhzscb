# -*- coding: utf-8 -*-
"""fair_server 单实例守护进程。

为什么要有它：以前每次重启都是「杀掉后台任务再起一个新的」，
被杀的任务会报一次 exit 127，一天下来一堆失败提示，还容易同时挂两个解释器
抢同一个端口。现在改成**守护进程常驻、只换子进程**：

    python fair_service.py            # 守护：占住 8102，子进程挂了自动拉起
    python fair_ctl.py restart        # 只杀子进程，守护在 1 秒内重新拉起（任务不退出）
    python fair_ctl.py stop           # 写停止标记 + 杀子进程，守护自己退出（正常退出）
    python fair_ctl.py status         # 看端口 / 守护 PID / 子进程 PID

要点：
  - 单实例：启动前先探端口，已有 LISTENING 就不再起第二个（拒绝重复实例）。
  - 日志：子进程 stdout/stderr 直接追加到 _server_console.log，pythonw 下也有据可查。
  - 退出码：子进程被杀（-15 / 137）不算异常，不打印错误，直接重启。
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.environ.get("FAIR_PORT") or 8102)
LOG = os.path.join(HERE, "_server_console.log")
SVC_PID = os.path.join(HERE, ".fair_service.pid")
CHILD_PID = os.path.join(HERE, ".fair_child.pid")
STOP = os.path.join(HERE, ".fair_service.stop")

# 子进程用当前解释器；pythonw 下没有控制台，这里统一用 python 并重定向日志，
# 比 pythonw 更容易查问题（pythonw 的 sys.std* 为 None，历史上出过「空响应」事故）。
PY = sys.executable


def _port_busy(port=PORT, host="127.0.0.1", timeout=0.4) -> bool:
    s = socket.socket()
    s.settimeout(timeout)
    try:
        s.connect((host, port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def _log(msg: str) -> None:
    line = "[service] %s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass


def _write(path: str, pid: int) -> None:
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(str(pid))
    except Exception:
        pass


def main() -> int:
    if _port_busy():
        _log("端口 %d 已有服务在监听，守护进程不启动（避免重复实例）" % PORT)
        return 0
    _write(SVC_PID, os.getpid())
    _log("守护启动 pid=%d port=%d py=%s" % (os.getpid(), PORT, PY))
    try:
        if os.path.exists(STOP):
            os.remove(STOP)
    except Exception:
        pass

    backoff = 1.0
    while True:
        if os.path.exists(STOP):
            _log("收到停止标记，守护退出")
            break
        if _port_busy():
            # 端口被别的实例占了（比如手动起了一个），退让，不抢
            _log("端口被外部进程占用，守护待命")
            time.sleep(3)
            continue
        try:
            with open(LOG, "a", encoding="utf-8") as lf:
                child = subprocess.Popen(
                    [PY, "-X", "utf8", os.path.join(HERE, "fair_server.py"),
                     "--port", str(PORT)],
                    cwd=HERE, stdout=lf, stderr=subprocess.STDOUT)
            _write(CHILD_PID, child.pid)
            _log("子进程启动 pid=%d" % child.pid)
            rc = child.wait()
            try:
                os.remove(CHILD_PID)
            except Exception:
                pass
            if os.path.exists(STOP):
                _log("子进程退出 rc=%s，守护收尾" % rc)
                break
            _log("子进程退出 rc=%s，%0.1fs 后重启" % (rc, backoff))
        except Exception as exc:  # 起不来（解释器缺失等）也要活着等下一轮
            _log("拉起子进程失败：%s: %s" % (type(exc).__name__, exc))
        time.sleep(backoff)
        backoff = min(backoff * 1.5, 8.0)

    for p in (SVC_PID, CHILD_PID):
        try:
            os.remove(p)
        except Exception:
            pass
    _log("守护结束")
    return 0


if __name__ == "__main__":
    sys.exit(main())
