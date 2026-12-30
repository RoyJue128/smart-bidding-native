# 仅安装核验过哈希的应用运行依赖。构建上下文为 apps/api。
# 运行时只开放本机回环，不复制样本、测试入口、环境配置或宿主虚拟环境。
FROM python:3.12.14-slim-bookworm@sha256:392307d22300de8b5986851a12d9176dfc0fc073e65bf6523ebd7dcbeb23564e AS dependencies
WORKDIR /work/apps/api
COPY pyproject.toml uv.lock ./
RUN printf '%s\n' 'uv==0.11.14 --hash=sha256:9923da7c63d70de9fe71829503d7e7ebfd6304e804d7232aad5f716e190db25b --hash=sha256:379e64b236cf55f762a8308d7efe4365d5296ba29f3a4868761bc45b4e915a71 --hash=sha256:29c12a562441fc2d604e6920c558cacce74a55f889468708683a79b35a6e18a1' \
    | python -m pip --isolated install --no-cache-dir --disable-pip-version-check \
      --index-url https://pypi.org/simple --require-hashes --only-binary=:all: -r /dev/stdin \
    && uv --no-config sync --locked --no-dev --no-build --no-python-downloads --no-cache

FROM python:3.12.14-slim-bookworm@sha256:392307d22300de8b5986851a12d9176dfc0fc073e65bf6523ebd7dcbeb23564e
WORKDIR /work
COPY --from=dependencies /work/apps/api/.venv /work/apps/api/.venv
COPY main.py apps/api/
COPY routers/*.py apps/api/routers/
COPY services/*.py apps/api/services/
COPY domain/*.py apps/api/domain/
COPY clients/documents/*.py apps/api/clients/documents/
ENV PATH="/work/apps/api/.venv/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1
USER 65532:65532
CMD ["python", "-m", "uvicorn", "apps.api.main:app", "--host", "127.0.0.1", "--port", "8000", "--no-proxy-headers", "--no-access-log"]
