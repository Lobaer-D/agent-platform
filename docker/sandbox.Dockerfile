# 沙箱基础镜像：预置国内镜像源，供智能体在沙箱内安装依赖。
#
# 构建（仓库根目录）：
#   docker build -f docker/sandbox.Dockerfile -t agent-platform-sandbox:latest .
#
# 使用：在根目录 .env 设置
#   SANDBOX_BACKEND=opensandbox
#   SANDBOX_IMAGE=agent-platform-sandbox:latest
#
# 如需换成阿里云源，把下面的 tuna 地址替换为：
#   apt:  https://mirrors.aliyun.com/debian
#   pip:  https://mirrors.aliyun.com/pypi/simple/
#   npm:  https://registry.npmmirror.com （阿里系，保持不变）
FROM python:3.12-slim-bookworm

# Debian apt 源：清华镜像
RUN sed -i 's|http://deb.debian.org|https://mirrors.tuna.tsinghua.edu.cn|g' \
        /etc/apt/sources.list.d/debian.sources \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates curl git ripgrep nodejs npm \
    && rm -rf /var/lib/apt/lists/*

# pip 全局源：清华 PyPI；同时预装 uv，避免安装器下载失败
RUN printf '[global]\nindex-url = https://pypi.tuna.tsinghua.edu.cn/simple\ntrusted-host = pypi.tuna.tsinghua.edu.cn\n' \
        > /etc/pip.conf \
    && pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple \
    && pip config set global.trusted-host pypi.tuna.tsinghua.edu.cn \
    && pip install --no-cache-dir uv

# npm 源：npmmirror
RUN npm config set registry https://registry.npmmirror.com

# 预装常用 MCP 运行时，避免每个新沙箱用 npx 重新下载。
# 预设里把 command 从 `npx -y @amap/amap-maps-mcp-server`
# 改成 `mcp-amap` 即可直接启动。
RUN npm install -g @amap/amap-maps-mcp-server@0.0.8 \
    && npm cache clean --force

# 环境变量供 AgentScope bootstrap 的 uv/pip 与智能体运行时使用。
# npm 缓存放到 /root/.cache，便于挂载共享缓存卷。
ENV UV_DEFAULT_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple \
    UV_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple \
    PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple \
    PIP_TRUSTED_HOST=pypi.tuna.tsinghua.edu.cn \
    NPM_CONFIG_REGISTRY=https://registry.npmmirror.com \
    NPM_CONFIG_CACHE=/root/.cache/npm

# ── 预烘焙 gateway 运行时 ──────────────────────────────────────
# AgentScope 的约定：gateway 脚本在 /root/.agentscope，
# venv 在 /root/.agentscope/.venv。只要 _mcp_gateway_app.py 存在，
# 新沙箱就会跳过整套 bootstrap（apt + uv + pip 安装）。
#
# 版本必须与 backend/uv.lock 中锁定的 agentscope 一致；升级 agentscope
# 时同步修改这个 ARG 并重建镜像。
ARG AGENTSCOPE_VERSION=2.0.12
RUN pip install --no-cache-dir --no-deps "agentscope==${AGENTSCOPE_VERSION}" \
    && SITE_PACKAGES="$(python -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')" \
    && mkdir -p /root/.agentscope \
    && cp "$SITE_PACKAGES/agentscope/workspace/_mcp_gateway/_mcp_gateway_app.py" \
          /root/.agentscope/_mcp_gateway_app.py \
    && cp "$SITE_PACKAGES/agentscope/tool/_builtin/_scripts/_glob_helper.py" \
          /root/.agentscope/_glob_helper.py \
    && uv venv --python "$(command -v python)" /root/.agentscope/.venv \
    && uv pip install --python /root/.agentscope/.venv/bin/python \
          'certifi>=2026.10.19' 'mcp>=2.0.0' uvicorn fastapi httpx 'httpx2>=2.5.0' \
    && uv pip install --python /root/.agentscope/.venv/bin/python \
          --no-deps "agentscope==${AGENTSCOPE_VERSION}" \
    && pip uninstall -y agentscope \
    && rm -rf /root/.cache/pip

# ── 常用数据分析 / 绘图运行时 ────────────────────────────────
# 中文字体：Noto CJK + 文泉驿，matplotlib 直接出中文不再乱码。
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        fonts-noto-cjk fonts-wqy-zenhei tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && fc-cache -f

# 字体缓存放在 /root/.config（不会被 /root/.cache 共享卷覆盖），
# 镜像内预热一次，新建沙箱首次 import matplotlib 不用重新扫字体。
ENV MPLCONFIGDIR=/root/.config/matplotlib
RUN mkdir -p /root/.config/matplotlib \
    && printf 'backend: Agg\nfont.sans-serif: Noto Sans CJK SC, WenQuanYi Zen Hei, DejaVu Sans\naxes.unicode_minus: False\n' \
        > /root/.config/matplotlib/matplotlibrc \
    && pip install --no-cache-dir \
        numpy pandas scipy matplotlib seaborn \
        scikit-learn statsmodels sympy \
        openpyxl xlsxwriter xlrd \
        pillow plotly \
        requests httpx beautifulsoup4 lxml pyyaml jinja2 \
        tabulate tqdm rich python-dateutil pytz \
        python-docx python-pptx pypdf pdfplumber \
        sqlalchemy pymysql psycopg2-binary redis pymongo \
        shapely pyproj geopandas pykrige \
    && python -c "import matplotlib.pyplot as plt, matplotlib.font_manager as fm; print('matplotlib', plt.matplotlib.__version__, 'fonts', len(fm.fontManager.ttflist))"

WORKDIR /workspace
