# Worse Finder 云端 iPhone 构建

本配方固定构建官方 `melvinsh/worse_finder` 的提交
`ebcae9e92d82c788392b4442bfb36d07c2c7bbb3`，使用标准 `xcode-27` GitHub 托管运行器。
不修改应用源码，不需要 Apple 密码、验证码、开发证书或私钥。

## 运行

把 `.github/workflows/build-iphone.yml`、`scripts/build_iphone.py` 和本文放入构建仓库。
推送构建文件到 `main` 会运行工作流；也可在 Actions 中选择
**Build iPhone IPA for local re-signing → Run workflow**。没有可传入任意源码或命令的输入项。

只在公开仓库的标准托管运行器上使用本配方；不选大型运行器，不配置付费服务。
运行有 30 分钟超时，产物保留 7 天，不会创建公开 Release。

## 产物与验收边界

成功产物 `worse-finder-iphone-resign-<运行序号>` 包含：

- `worse_finder-ebcae9e-resign.ipa`：供 Windows AltServer 重新签名使用。
- `verification.json`：编译器版本、源提交、最终 IPA SHA-256、架构和内嵌权限检查结果。
- `embedded-entitlements.plist`：从最终 IPA 解包后的应用签名实际读出的权限。
- `SHA256SUMS.txt`、对应源码 ZIP、GPL 许可证、安装说明。

这份 IPA 使用 **ad-hoc 签名**嵌入 App Groups，不能直接安装到普通 iPhone。
AltServer 从 Mach-O 签名读取权限；仅把 `.entitlements` 文件放进压缩包是不够的。
脚本会对最终 IPA 解包后的应用重新验证签名、App Groups、arm64 真机架构和 iPhoneOS 平台。

本配方通过意味着“可交给本地签名器的构建产物已验证”，不意味着免费 Apple 账户已成功注册权限，
也不意味着已在 iOS 27.2.1 实测。仍须由 AltServer 完成 App Group 注册、App ID 关联、
设备描述文件生成和 Apple 开发签名，然后在自己的设备上验证。

手机验收依次为：应用能启动 → 没有 `no accessible App Group` → 能浏览 B 站目录 →
导出一个小文件并确认电脑收到。保留现有 B 站应用和缓存；不要先卸载 B 站或执行清缓存。
缓存导出不等于已转换成可播放视频。

## 失败诊断

即使构建失败，`worse-finder-build-diagnostics-<运行序号>` 也会尽可能保存 `build.log`
和失败报告。任何构建或验包失败都会阻止“成功 IPA”产物上传。
日志不含 Apple 账户信息，因为配方从未请求这些信息。

在装有 Xcode 27 的 Mac 上也可运行：

```sh
python3 scripts/build_iphone.py --source /path/to/clean-pinned-upstream --output /path/to/new-empty-dist
```

输出目录必须位于源码目录之外且为空，避免覆盖之前的构建。

## 官方依据

- [上游固定源码与构建说明](https://github.com/melvinsh/worse_finder/tree/ebcae9e92d82c788392b4442bfb36d07c2c7bbb3)
- [GitHub Xcode 27 运行器镜像](https://github.com/actions/runner-images/blob/main/images/macos/xcode-27-arm64-Readme.md)
- [AltServer Windows](https://github.com/rileytestut/AltServer-Windows)
- [AltStore Windows 安装说明](https://faq.altstore.io/altstore-classic/how-to-install-altstore-windows)

本机 Windows 可检查 Python 语法和工作流结构，不能替代 macOS 上的实际编译及真机验收。
