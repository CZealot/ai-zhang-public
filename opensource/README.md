# AI镜像聊天助手（开源版）

基于 DeepSeek（OpenAI 兼容 API）的**人格镜像陪聊**示例项目：登录会话、管理台、成就与若干彩蛋。

## 关于名称

| 名称 | 含义 |
|------|------|
| **AI镜像聊天助手** | 本开源仓库的**产品对外名称**（界面文案、提示词中的助手自称等） |
| **陶寒** | 开源示例中的**虚构开发者名**，仅用于演示身份边界 / 近况 / 昵称拦截等逻辑 |
| 作者私有部署 | 可能使用其它产品名与真实人格侧写，**不会**出现在本公开仓库 |

开源版刻意不使用作者私有品牌名，避免读者把示例人格当成真人描写。你 fork 后可改成任意名称。

> **重要**：示例人格与域名、管理员昵称均为虚构或占位，**不对应**任何真实个人。  
> `_persona_extract.txt` 仅为**条目结构模板**，不含具体喜好、性格等细节——请自行填写。

## 脱敏说明（开源构建做了什么）

| 类别 | 私有版 | 开源版 |
|------|--------|--------|
| 产品名 | 私有部署中的品牌名（不在此公开） | **AI镜像聊天助手** |
| 关于页 | 私有品牌「关于…」入口 | **关于AI镜像聊天助手** |
| 文案简称 | 私有昵称简称 | 统一为「助手」 |
| 人格侧写 `_persona_extract.txt` | 真实人物详细侧写 | **陶寒 + 空条目模板**（无具体喜好/性格） |
| 系统提示中的开发者名 | 真实姓名 / 昵称 | 虚构「陶寒」及示例别称 |
| 管理员默认昵称 | 真实管理员昵称 | `DemoAdmin` |
| 昵称拦截词 | 真实身份词 | 示例身份词 |
| 公网域名 / 隧道 | 真实 Cloudflare 配置 | `chat.example.com` 等占位 |
| API Key / `.env` | 本机私密 | 仅 `.env.example`，无密钥 |
| 数据库 / 日志 / 对话导出 | 用户数据 | **不包含** |
| 人格原稿 / 私有备份 | 含隐私 | **不包含** |

构建方式（维护者）：在私有仓库运行 `opensource/prepare-opensource.ps1`，产物在 `opensource-build/`。

## 功能一览

- 用户注册 / 登录、邀请码、会话列表与导出
- DeepSeek V4 Flash（可改模型名）陪聊；人格文件可替换
- 管理台：用户、留言、近况、用量粗估、成就授予等
- 成就系统、若干客户端彩蛋
- 可选 Cloudflare 命名隧道 + 离线提示页

## 快速开始

### 1. 环境

- Python 3.11+
- Windows 推荐；其它系统可用 venv + `python run.py`

### 2. 安装依赖

```powershell
git clone https://github.com/<你的公开仓库>.git
cd <仓库目录>
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

### 3. 填写配置

编辑 `.env`（**不要提交**）：

```env
LLM_API_KEY=sk-你的密钥
ADMIN_USERNAMES=DemoAdmin
```

到 [DeepSeek 开放平台](https://platform.deepseek.com/) 创建 API Key。  
若使用其它 OpenAI 兼容服务，可改 `LLM_API_BASE` / `LLM_MODEL`。

### 4. 启动

```powershell
python run.py
```

| 页面 | 地址 |
|------|------|
| 聊天 | http://127.0.0.1:8100/ |
| 管理台 | http://127.0.0.1:8100/admin |

1. 用昵称 `DemoAdmin`（或你在 `.env` 里写的管理员名）注册并登录  
2. 再打开管理台使用同一账号  

更细的步骤见 [docs/操作手册.md](docs/操作手册.md)。

## 换成「你自己的人格」

1. 编辑 `_persona_extract.txt`，按条目填写真实侧写（不要提交含隐私的版本到公开 fork，除非你有意为之）  
2. 将「陶寒」等示例名改成你的开发者称呼（主要在 `app/services/prompt.py`）  
3. 更新 `app/services/nickname_policy.py` 的身份拦截列表  
4. 设置 `ADMIN_USERNAMES`；按需将「AI镜像聊天助手」改成你的产品名  
5. 重启服务  

## 公网访问（可选）

1. Cloudflare 创建命名隧道，凭证放到 `tools/cf-credentials.json`（已忽略）  
2. 修改 `tools/cloudflared-config.yml` 的 tunnel id 与 hostname  
3. `.env` 设置 `PUBLIC_BASE_URL=https://你的域名`  
4. 按需配置 `tools/cf-offline-worker`（示例域名为 `example.com`）  

也可用 `一键启动.bat`（需本机 cloudflared）。

## 目录结构（简）

```
app/                 # FastAPI 后端
static/              # 聊天页 / 管理台
docs/                # 脱敏手册与更新摘要
_persona_extract.txt # 侧写条目模板（请填写）
.env.example         # 配置模板
```

## 许可证与免责

- 代码以仓库内 `LICENSE` 为准  
- 模型输出不代表作者立场；请遵守当地法律与模型服务商条款  
- 「陶寒」与侧写模板均为虚构/占位；请勿当成对真人的描述  

## 致谢

- [DeepSeek](https://www.deepseek.com/) API  
- FastAPI / SQLAlchemy 等开源组件  
