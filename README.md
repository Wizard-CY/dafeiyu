# 大肥鱼 DaFeiYu

[![Release](https://img.shields.io/github/v/release/Wizard-CY/dafeiyu?display_name=tag&sort=semver)](https://github.com/Wizard-CY/dafeiyu/releases/latest)
[![License: AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-blue)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-0078D4)](#)

> **English** — DaFeiYu is a self-hosted AI companion that lives in QQ. Built on [AstrBot](https://github.com/AstrBotDevs/AstrBot) + [NapCat](https://github.com/NapNeko/NapCatQQ) (OneBot v11), powered by DeepSeek or any OpenAI-compatible API. Windows portable bundle in [Releases](https://github.com/Wizard-CY/dafeiyu/releases/latest). UI and docs are in Chinese.

QQ 上的一个 AI 聊天角色。底座是 [AstrBot](https://github.com/AstrBotDevs/AstrBot)，QQ 走 [NapCat](https://github.com/NapNeko/NapCatQQ) 的 OneBot v11，模型接 DeepSeek 或任意 OpenAI 兼容接口。

## 下载大肥鱼 2.1.0

| 你的情况 | 下载 | 解压后 |
|---|---|---|
| 第一次安装，或想在新目录重装 | [Windows x64 完整包](https://github.com/Wizard-CY/dafeiyu/releases/download/v2.1.0/dafeiyu-2.1.0-full.zip) | 双击 `大肥鱼.cmd`，首次选 1 配置，再选 2 启动。 |
| 已有 2.0.1，想保留配置和聊天数据 | [2.0.1 离线升级包](https://github.com/Wizard-CY/dafeiyu/releases/download/v2.1.0/dafeiyu-2.1.0-update-from-2.0.1.zip) | 解压到新目录，双击 `更新大肥鱼.cmd`，选中原安装目录，预览后升级。 |

[校验文件和版本说明](https://github.com/Wizard-CY/dafeiyu/releases/tag/v2.1.0) · [安装指南](docs/INSTALL.md) · [升级与回退](docs/CHAT.md#安装聊天更新)

完整包自带运行环境，需另行准备 QQ 9.9.36 和模型 API Key。请使用专门的 QQ 小号。GitHub 自动生成的 Source code 压缩包只供开发使用。

## 和她聊点什么

好友私聊发送 `大肥鱼菜单`，就可以记待办、算日期、玩猜数字，或者告诉她今天只想有人听听。

| 你发给她 | 她会做什么 |
|---|---|
| `待办 明天 取快递` → `我的待办` | 把事情记在自己的清单里，按日期排列。也可以引用自己发过的纯文字，说「记为待办」。 |
| `树洞模式` | 接下来 20 分钟用文字倾听，少追问。明确问办法时仍会给建议。 |
| `只发文字`、`简短模式`、`聊天偏好` | 为每个好友分别记住回复习惯，发 `恢复默认聊天` 就能还原。 |
| `离元旦还有几天`、`30天后是周几` | 按北京时间直接算出日期和星期。 |
| `帮我选 面条还是饺子`、`来玩猜数字` | 帮你抽一个，或开一局 1 到 100 的猜数字游戏。 |

[查看完整指令](docs/CHAT.md#好友私聊)

![对话示例：接得住梗，也会吐槽](assets/screenshots/chat.png)

![控制中心总览：运行状态、QQ 接入、今日互动和常用操作](assets/screenshots/status.png)

*2.0.1 的控制中心总览。截图里的 QQ 号已打码。*

她不是客服，也不是通用助手。会接梗、会吐槽、会装死；人设、口头禅和边界都写在 [`assets/persona.md`](assets/persona.md)，你可以改成自己的。

这个包最早是给自己用的，后来插件越写越多，就整理成了现在这样。**只适合自己玩，别拿主号上。**

## 第一次启动

1. 把完整包解压到较短的英文路径，例如 `D:\Apps\dafeiyu-2.1.0`。请保留整个目录结构。
2. 双击根目录的 `大肥鱼.cmd`，选择 1。输入机器人和主人两个不同的 QQ 号，再输入模型密钥。输入密钥时，屏幕不显示字符。
3. 自行准备 QQ 9.9.36。选择 3 检查安装、插件数量和配置。
4. 选择 2 启动，按 Windows 提示确认管理员权限，再用机器人小号扫码登录。
5. 在 `http://127.0.0.1:6099` 配置 OneBot 反向 WebSocket，地址为 `ws://127.0.0.1:6199/ws`。群聊需要在控制中心「群聊状态」里逐群开启。

看到 `runtime\AstrBot-4.29.3\startup.log` 里出现 `aiocqhttp(OneBot v11) 适配器已连接`，就是通了。

装的时候卡住，先看 [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)；还不行，跑 `scripts\diagnose.cmd` 生成诊断报告，再去 [Issues](https://github.com/Wizard-CY/dafeiyu/issues) 说。

## 她会什么

- 私聊聊天、安慰、讲题、翻译/改写；每个好友每天 75 条，主人不限量。
- 群聊按群设置，默认每天 120 条。开启后优先处理真实 @ 和对她的引用，受冷却和额度限制。不同群可以同时处理消息。
- 表情包、语音条、点歌（QQ 音乐优先；B 站兜底要自己装 `astrbot_plugin_listen_music`）。
- 每天 21:00 左右发一条空间动态，会回自己动态下的评论。
- 记忆：私聊/群聊分开记，每天 22:00 提炼，下线前也会先提炼再备份。
- 托盘控制中心：看状态、改额度、给群放权、备份、登录 QQ 音乐。

更细的说明在 [docs/CONFIGURATION.md](docs/CONFIGURATION.md)。

## 使用前请注意

- 适用于 Windows 10/11 x64，随包的 NapCat 按 QQ 9.9.36 适配。
- 用程序登录 QQ 有被限制或封号的风险，别用主号。
- 需要 DeepSeek 或 OpenAI 兼容接口的 API Key，会产生费用。
- 路径太长或含特殊字符时，NapCat 注入可能失败；换短英文路径。
- 2.1.0 默认不分享主人 QQ。旧的 2.0.1 完整包允许好友确认后取得号码。两者的区别和开关见 [隐私说明](docs/PRIVACY.md#主人联系方式)。
- 个人项目，随缘维护；Issue 会看，不保证当天回。

## 仓库里有什么

- `plugins/` 里有 19 个 `dafeiyu_*` 插件。新版群聊快捷指令位于 `dafeiyu_qq_tools`。
- `scripts/`：启动、配置、备份、控制中心。
- `docs/`：安装、配置、排障、隐私、升级。
- `runtime/AstrBot-4.29.3/`：AstrBot 4.29.3 的源码。
- `assets/`：图标、人设、截图。

完整运行包（Python 3.12、Node、ffmpeg、NapCat）在 Releases，不进 git。原因很实际：太大，而且 NapCat 和 QQ 的再分发各有各的限制。

## 文档

- [聊天更新和指令示例](docs/CHAT.md)
- [安装](docs/INSTALL.md)
- [配置](docs/CONFIGURATION.md)
- [排障](docs/TROUBLESHOOTING.md)
- [隐私](docs/PRIVACY.md)
- [从 1.0.1 升级](docs/UPGRADE.md)

## 反馈

- Bug：用 [Bug 模板](https://github.com/Wizard-CY/dafeiyu/issues/new?template=bug_report.yml)，附版本和日志；诊断报告里的路径、QQ、Key 记得打码。
- 安全问题：别开公开 Issue，看 [SECURITY.md](SECURITY.md)。
- 想改代码：看 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 许可与致谢

本仓库代码按 [AGPL-3.0](LICENSE) 发布。完整包里的第三方组件另有许可：

- AstrBot 4.29.3：AGPL-3.0，版权归 Soulter 和贡献者。
- NapCat 4.18.42：Limited Redistribution License，禁止商用，再分发要带许可全文。
- ffmpeg 7.1：GPLv3 构建，再分发要附 GPLv3 全文和源码获取方式。
- CPython 3.12：PSF License。
- qqmusic-api-enhanced 1.0.8：MIT AND Apache-2.0。
- `dafeiyu_diary`（空间动态）：MIT，© 2026 cube-lover，许可文本在 `plugins/dafeiyu_diary/LICENSE`。
- QQ NT 9.9.36：腾讯的软件，不授予再分发许可。
- `astrbot_plugin_listen_music`：上游未声明许可证。2.0.1 起不再随包；B 站兜底要自己装，再分发前先确认许可。

完整清单在 [NOTICE.md](NOTICE.md)，许可文本在 [`LICENSES/`](LICENSES/README.md)。

AGPL 允许商用，但完整包里的 NapCat 不允许。所以：**代码可以商用，这个整合包不行。**

如果这个项目让你少踩一个坑，欢迎点个 Star。Star 多了，别人才更容易在 GitHub 上搜到它。

## 支持这个项目

如果它帮你省了一个下午，可以在 [爱发电](https://ifdian.net/a/DaFeiYu__YunShan_You) 请我喝杯咖啡。赞助是支持维护，不是购买授权，也不影响功能。

---

维护者 YunShan_You（悠云山） · 2.1.0 · [更新记录](CHANGELOG.md)
