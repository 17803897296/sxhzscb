# 双选会助手 · 线上服务（Python 单端口）
#
# 只需要两样东西：Python 3.11 + pillow。业务代码不装成包
# （pyproject 里 packages = []），服务直接从源码目录启动。
#
# 环境变量（在平台面板里配，不要写进镜像）：
#   PORT                平台注入，服务读它监听
#   FAIR_HOST=0.0.0.0   容器必须绑 0.0.0.0，否则反代打不进来
#   FAIR_PAYLOAD_FP_LOCK=1  构建榜单时加锁，避免并发读改写同一份 payload
#   DEEPSEEK_API_KEY / DEEPSEEK_BASE_URL   文本模型（补全字段、业务推断）
#   VISION_API_KEY / VISION_BASE_URL / VISION_MODEL  视觉模型（拍照识别简历）
#
# 不配模型 key 也能起：榜单、判定、问句全部可用，只有拍照识别与文本增强会
# 明确提示「没有配置视觉模型」，不会静默失败。

FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# 先装依赖再拷代码，改代码时这一层能命中缓存
RUN pip install --no-cache-dir pillow==11.0.0

COPY . .

# 首次启动会把只读种子 careersafari.db.seed 复制成活库 careersafari.db，
# 所以镜像里不需要（也不应该有）活库文件。
ENV FAIR_HOST=0.0.0.0 \
    FAIR_PAYLOAD_FP_LOCK=1 \
    PORT=8102

EXPOSE 8102

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/api/fair/health'%os.environ.get('PORT','8102'),timeout=4)"

CMD ["python", "-X", "utf8", "-m", "ent_tools", "serve"]
