# 隐私说明

大肥鱼运行在你的电脑上。2.1.0 完整包默认关闭 AstrBot 遥测，原地升级会保留旧设置。可在 `data/cmd_config.json` 查看 `disable_metrics`，值为 `true` 表示关闭。

但“自托管”不等于“没有数据”。下面是你运行时会产生的东西，以及它们会去哪。

## 本机存了什么

| 数据 | 位置 | 说明 |
|---|---|---|
| 私聊 / 群聊记录 | `runtime/AstrBot-4.29.3/data/data_v4.db` | AstrBot 的会话库 |
| 好友记忆、用户画像 | `data/memory/`、`data/profiles/` | 每天 22:00 提炼，下线前也会提炼一次 |
| 群聊记忆 | `data/dafeiyu_group_memory.db` | 每个群独立，和私聊隔离 |
| 个人待办 | `data/dafeiyu_tasks.json` | 按好友账号分开保存编号、文字、日期和完成状态 |
| 聊天偏好 | `data/dafeiyu_reply_prefs.json` | 按好友保存语音、配图、简短模式和树洞截止时间 |
| 额度、群设置、好友列表 | `data/dafeiyu_*.json` | 运行状态 |
| 删掉的好友的聊天记录 | `data/friend_archive/` | 「好友清理」时封存 |
| 收集的表情包、语音缓存 | `data/collected_stickers/`、`data/voice_cache/` | 会自动清理/去重 |
| 空间动态图库 | `data/diary_library/` | 发动态时选图 |
| 曲库 | `data/music_library/` | 点歌下载的音频 |
| QQ 音乐登录 cookie | `backend/qqmusic/cookie.json` | 只在本机；不进备份 |
| 运行日志、破甲日志 | `runtime/logs/`、`startup.log`、`data/dafeiyu_armor_log.jsonl` | 排障用 |
| 备份 | `runtime/backups/*.zip` | 保留最近 8 份，里面有聊天记录 |

## 会发给谁

- **模型服务商**：你填的 DeepSeek 或 OpenAI 兼容接口会收到当前对话、人设和必要的上下文。它的隐私政策由服务商决定。
- **腾讯 / NapCat**：QQ 消息本身经过腾讯的服务器；NapCat 在本机接管 QQ 客户端。
- **Edge TTS**：发语音时，要朗读的文本会发给微软的语音服务。
- **QQ 音乐 / B 站 / 搜索服务**：点歌、查资料时，相关关键词会发给对应的服务。
- **QQ 空间**：发动态和回评论走腾讯的接口。

新版还可以使用自行部署的 Breeze 语音服务。选择 `breeze` 时，待朗读的文本会发到配置的地址，合成失败保留文字，不会转交 Edge TTS。

图片自动标注默认关闭。明确开启后，标注服务会收到表情图片的缩略图或抽取的帧，并可能产生费用。已有表情库可在本地按标签挑图。详见 [配置说明](CONFIGURATION.md#图片自动标注)。

## 主人联系方式

**2.1.0 默认关闭主人 QQ 分享。** 旧版 2.0.1 完整包曾默认允许好友确认后取得号码，仅编辑人设无法可靠停用这条发送逻辑。建议先 [应用聊天更新](CHAT.md#安装聊天更新)。

如果你希望允许好友获取你的 QQ，才在 `runtime/AstrBot-4.29.3/data/dafeiyu_privacy.json` 中写入以下设置。

```json
{"allow_owner_contact": true}
```

开启后，大肥鱼在好友私聊里收到明确请求才会发出确认问题。问题发送成功后，还需同一人在 5 分钟内紧接着发一条明确肯定的纯文字。中途插话、引用、模糊答复和超时都会取消本次确认。发送号码前会再次读取开关。

改成 `false` 或移除上述文件即可关闭，文件缺失、损坏或将 `true` 写成字符串也不会开启。请勿把你的联系方式写进人设或普通提示词。

## 待办和聊天偏好

已识别的待办操作由本地插件处理，不把清单注入普通聊天的提示词。引用转存时，只接受同一好友在这段私聊里发过的纯文字。群聊快捷指令不会查出个人清单。树洞模式只改变回复方式，聊天记录和记忆设置仍然生效。

清单和偏好以本机明文文件存储，会进入常规备份。在清单中删除一条待办不会删除 QQ 原消息、日志或旧备份中的副本。猜数字的游戏进度只保存在内存里。

## 保留和删除

- 备份保留最近 8 份，旧的自动删。
- 聊天记录、记忆、归档没有自动过期，除非你自己删。
- 想彻底清掉，先停掉大肥鱼，再删这些：

```text
data/data_v4.db
data/dafeiyu_group_memory.db
data/memory/
data/profiles/
data/friend_archive/
data/collected_stickers/
data/voice_cache/
data/diary_library/
data/dafeiyu_friends.json
data/dafeiyu_quota.json
data/dafeiyu_private_outbox.json
data/dafeiyu_tasks.json
data/dafeiyu_reply_prefs.json
data/dafeiyu_privacy.json
data/dafeiyu_sticker_tags.json
data/dafeiyu_group_memory*
data/dafeiyu_group_counts.json
data/dafeiyu_online_state.json
data/dafeiyu_watchdog.json
runtime/backups/
runtime/logs/
```

删之前确认没有要留的聊天记录。这些文件删了不能恢复。

## 群聊里的人

如果你把机器人拉进群，群消息会被它看到，并可能写进群记忆。你有责任告诉群里的人，或者别在有隐私预期的群里用。

## 备份

离线升级工具另存 `runtime/backups/chat-before-*.zip`。这些备份包含被替换的代码、文档、版本文件和本次新增文件的清单。配置过的脚本可能含 QQ 号，请勿上传。这类备份不参与每日 8 份的轮换。

另行生成的每日备份 `runtime/backups/dafeiyu_*.zip` 里有聊天记录和记忆，别传到网盘、别发到群里。QQ 音乐 cookie 不在备份里。
