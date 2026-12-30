# 仅提供本机离线转换所需的中文字体和 Office，无网络监听。
# 由调用者按任务挂载隔离目录和受限输入，不将文件打入镜像。
FROM python:3.12.14-slim-bookworm@sha256:392307d22300de8b5986851a12d9176dfc0fc073e65bf6523ebd7dcbeb23564e

RUN sed -i 's|http://deb.debian.org/|https://deb.debian.org/|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::https::Timeout=180 install -y --no-install-recommends \
        fonts-noto-cjk=1:20220127+repack1-1 \
        libreoffice-core=4:7.4.7-1+deb12u14 \
        libreoffice-writer=4:7.4.7-1+deb12u14 \
    && apt-get clean \
    && find /var/lib/apt/lists -type f -delete

ENV HOME=/tmp
WORKDIR /tmp
USER 65532:65532
ENTRYPOINT ["libreoffice", "--headless", "--nologo", "--norestore", "--nofirststartwizard"]
CMD ["--version"]
