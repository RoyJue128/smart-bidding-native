# 只供独占实验使用。上下文为专用临时目录，包含脚本与核验后的离线包，不含样本。
# 制备时固定两份本地基础镜像，核对 compose.yaml 中的 ID，禁止拉取和联网构建。
FROM m0-api-682e:0.1.0 AS common
WORKDIR /work
COPY runtime.py /work/scripts/dev/m0/
ENV PYTHONUNBUFFERED=1 HOME=/tmp

FROM common AS gateway
COPY gateway.py /work/scripts/dev/m0/
COPY approved/dist/ /work/dist/
ENTRYPOINT ["python","-B","-m","scripts.dev.m0.gateway"]
CMD []

FROM m0-documents-682e:0.1.0 AS documents
# Debian 12 arm64 的 OpenCV 加载需要 GL、GLX 和 GLdispatch。只读构建上下文，
# 仅取已验包内的三个运行库，不安装软件、不执行包脚本、不覆盖系统库。
WORKDIR /opt/m0-gl
RUN --network=none --mount=type=bind,source=approved/gl,target=/run/gl,ro \
    set -eu; \
    test "$(dpkg --print-architecture)" = arm64; \
    extract_gl() { \
        deb="/run/gl/${1}_1.6.0-1_arm64.deb"; \
        test -f "$deb" && test ! -L "$deb" || { echo "缺少常规文件 $deb" >&2; exit 1; }; \
        printf '%s  %s\n' "$4" "$deb" | sha256sum -c -; \
        dpkg-deb --fsys-tarfile "$deb" | tar -xOf - "./usr/lib/aarch64-linux-gnu/$2" > "$2"; \
        printf '%s  %s\n' "$5" "$2" | sha256sum -c -; \
        ln -s "$2" "$3"; \
    }; \
    extract_gl libgl1 libGL.so.1.7.0 libGL.so.1 \
        f4043ab47f52325973d2b608514b3469b055b65c744861c7f378755a32e799d6 \
        99c2cde6f0586ad932d13c9cc344e752c694cd3d45a33d3b2633e0c971d7cef8; \
    extract_gl libglx0 libGLX.so.0.0.0 libGLX.so.0 \
        523f9b71f75e48ae605d8ef298a4b03ade26ade9a808a85329a3bd82a54b9b0d \
        e2a6d5ea771bd4ab1b751528ba48264b41b63bce344041da599e37da251880a7; \
    extract_gl libglvnd0 libGLdispatch.so.0.0.0 libGLdispatch.so.0 \
        d5063205fab5322ee686f33f87c6315b3fcd1335ea4e7bc8202b48ed4f9c9e83 \
        6d6da001d8112cdef30a72ed62b97f7e274cd81469effa759a133f9ba2c30c61; \
    test "$(find /run/gl -mindepth 1 -maxdepth 1 -printf . | wc -c)" -eq 3 || \
        { echo "GL 目录只允许三个指定的 Debian 包" >&2; exit 1; }
ENV LD_LIBRARY_PATH=/opt/m0-gl
WORKDIR /work
COPY --from=common /work/apps/api/.venv /work/apps/api/.venv
COPY --from=common /work/apps/api/clients/documents/preview.py /work/apps/api/clients/documents/
COPY --from=common /work/apps/api/domain/anchors.py /work/apps/api/domain/
COPY runtime.py documents.py ocr.py /work/scripts/dev/m0/
COPY approved/ocr/ /opt/ocr/
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp OMP_NUM_THREADS=1
ENTRYPOINT ["/work/apps/api/.venv/bin/python","-B","-m","scripts.dev.m0.documents"]
CMD []
