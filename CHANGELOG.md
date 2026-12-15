# Changelog

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号按 [SemVer](https://semver.org/lang/zh-CN/)。

## [2.1.0] - 2026-12-15

[Windows 完整包和 2.0.1 离线升级包](https://github.com/Wizard-CY/dafeiyu/releases/tag/v2.1.0) 一同发布。旧安装可按 [升级与回退指南](docs/CHAT.md#安装聊天更新) 操作。

### Added

- 完整包根目录增加 `大肥鱼.cmd`，可以首次配置、启动、检查环境和生成诊断报告。升级包提供 `更新大肥鱼.cmd`，先预览和备份再更新。
- 私聊发 `大肥鱼菜单` 进入个人待办、日期计算、随机抽选、猜数字、树洞和聊天偏好。支持引用同一好友自己发送的纯文字记事。
- 群聊快捷指令支持真实 @ 后查日期、抽选、抛硬币和掷骰子。控制中心总览新增四个复制按钮。
- `tools/update_chat.py` 支持在 2.0.1 完整包上预览、备份和更新聊天代码。`tools/test_chat.py` 使用临时数据和合成 QQ 事件运行回归。

### Changed

- 不同群可以并行处理消息，群内仍遵守开关、额度和冷却。关闭的群不再通过 @ 或引用触发默认聊天。
- 结合当前语境处理短答、否定和求助。翻译和解题保留格式，表情选择使用本地索引，空闲发送队列减少重复写盘。
- 支持可选的 Breeze 语音服务。新安装默认关闭语音、图片自动标注和 AstrBot 遥测，升级沿用原有本机设置。

### Fixed

- 移除旧表情清单里两个已失效的条目，纠正环境检查对账号占位符的判断和缺少 QQ 安装程序的误报。
- 修正普通搜索、额度问句、语音与表情请求的误判，处理跨年、闰日和日期区间。
- 修正上级目录名导致首次配置漏改插件账号的问题，以及控制中心卡片高度不足时的绘制错误。

### Security

- 主人联系方式改为明确开启后才可分享，发送前复核设置和同会话确认。
- 常规备份保留待办和偏好，排除锁文件和临时文件。打包工具排除个人状态、未列入清单的图片及本机下载目录。

## [2.0.1] - 2026-11-19

### Added

- `plugins/`：18 个 `dafeiyu_*` 插件的源码，以及 `dafeiyu_state.py`。发版时由 `tools/build_release.py` 复制进运行目录。
- `tools/sync_plugins.py`：把 `plugins/` 同步到 `runtime/AstrBot-4.29.3/data/plugins/`，支持 `--check`。
- `CONTRIBUTING.md`、`SECURITY.md`、`docs/PRIVACY.md`、`docs/UPGRADE.md`、`docs/RELEASING.md`。
- `.github/ISSUE_TEMPLATE/`、`FUNDING.yml`、CI（编译、测试、PowerShell 语法检查、密钥扫描）。
- `.gitattributes`、`.editorconfig`、`pyproject.toml`、`requirements-dev.txt`、`tests/`。

### Changed

- README 重写：先讲这是什么，再讲怎么跑；安装细节移到 `docs/INSTALL.md`。
- 爱发电链接移到 README 末尾，改由 `.github/FUNDING.yml` 提供 Sponsor 入口。
- 2.0.1 发布包目录名改为 `dafeiyu-2.0.1`，默认不再附带 QQ 安装包和 `listen_music`。
- 包内 README/docs 与仓库同步，修复旧 README 里的本机路径。

### Removed

- 完整包不再附带 QQ 9.9.36 安装包；使用者自己准备同版本官方包。
- 不再附带 `astrbot_plugin_listen_music`（上游未声明许可证）；B 站点歌兜底需要自行安装。

### Security

- 新增 `tools/check_secrets.py`，CI 扫描当前文件中的 Key、密码和本机路径。
- 已用 `git filter-repo` 清理历史里的旧 dashboard 密码和本机路径，并 force push `main` 和 tags。

## [2.0.0] - 2026-11-18

### Added

- 2.0 可移植整合包：自带 Python 3.12、Node、ffmpeg、NapCat 4.18.42。
- 18 个 `dafeiyu_*` 插件：私聊、群聊、记忆、表情、语音、点歌、空间动态、好友清理、广播、错误邮箱等。
- 托盘控制中心：总览、私聊额度、群聊状态、好友清理、广播。
- 首次配置向导 `scripts/setup.cmd`、诊断脚本 `scripts/diagnose.cmd`、一键下线 `scripts/stop.cmd`。
- 断线重连、看门狗、破甲防护、每日记忆提炼、备份保留 8 份。

### Changed

- 包目录为 `2.0版本\`；QQ 固定使用 9.9.36。
- dashboard 密码不再预置，首次启动生成随机密码。
- 运行包与源码分开发布：仓库保留源码和文档，完整运行包在 Releases。

## [1.0.1] - 2026-11-05

### Fixed

- 移除预置的 dashboard 密码，改为首次启动生成。
- 移除个人路径和本地聊天数据库 `data_v4.db`。
- 启动脚本改为自动探测路径。

### Added

- AGPL-3.0 `LICENSE`、`NOTICE.md`、`LICENSES/` 和截图说明。
