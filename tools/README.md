# 此目录存放一键启动用的本地工具（如 cloudflared.exe）

- 首次运行「一键启动」时若未检测到系统 cloudflared，会自动下载到这里。
- 可选：把命名隧道配置放到本目录的 `cloudflared-config.yml`（优先于用户目录 `%USERPROFILE%\.cloudflared\config.yml`）。
- 凭证 `.json` 请勿提交到 Git；固定公网地址见 `.env` 的 `PUBLIC_BASE_URL`。
