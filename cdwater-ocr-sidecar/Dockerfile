# 基础镜像走国内源（docker.fnnas.com 401 时的替代，可按需切换）：
#   docker.1ms.run/library/python:3.12-slim       （毫秒镜像）
#   docker.m.daocloud.io/library/python:3.12-slim （DaoCloud）
#   python:3.12-slim                               （官方，若加速器恢复）
ARG PYTHON_IMAGE=docker.1ms.run/library/python:3.12-slim
FROM ${PYTHON_IMAGE}
WORKDIR /app
COPY requirements.txt .
RUN (pip install --no-cache-dir -r requirements.txt -i https://mirrors.aliyun.com/pypi/simple/ \
     || pip install --no-cache-dir -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple \
     || pip install --no-cache-dir -r requirements.txt) \
    && rm -rf ~/.cache/pip
COPY server.py .
EXPOSE 18420
CMD ["python", "server.py"]
