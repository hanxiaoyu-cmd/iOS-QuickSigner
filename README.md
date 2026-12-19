<div align="center">

<img src="docs/icons/logo.svg" width="84" height="84" alt="iOS 极速签发助手 Logo" />

# iOS 极速签发助手 · iOS QuickSigner

**Windows 免越狱 iPhone IPA 一键下签 & 7 天覆盖续签桌面工具**

*Apple iOS 18 Liquid Glass 液态折射玻璃界面 · Windows DPAPI 凭证本机加密免密续期 · 覆盖安装完整保留应用数据*

[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11%20x64-007AFF?style=flat-square&logo=windows)](https://github.com/hanxiaoyu-cmd/iOS-QuickSigner/releases)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![UI](https://img.shields.io/badge/UI-PySide6%20Liquid%20Glass-41CD52?style=flat-square&logo=qt&logoColor=white)](https://doc.qt.io/qtforpython-6/)
[![Release](https://img.shields.io/badge/Release-v1.0.0-10B981?style=flat-square)](https://github.com/hanxiaoyu-cmd/iOS-QuickSigner/releases/latest)
[![License](https://img.shields.io/badge/License-MIT-64748B?style=flat-square)](LICENSE)

<br />

<img src="docs/preview.png" alt="iOS 极速签发助手界面预览" width="760" />

</div>

---

## <img src="docs/icons/download.svg" width="22" height="22" align="absmiddle" /> 开箱即用（推荐 · 免安装封装版）

无需配置 Python 环境，直接下载已内置签名内核的 Windows x64 封装包即可使用：

1. 前往 **[GitHub Releases](https://github.com/hanxiaoyu-cmd/iOS-QuickSigner/releases/latest)** 下载 `iOS-QuickSigner-v1.0.0-Windows-x64.zip`。
2. 解压到任意目录，双击运行 **`iOS极速签发助手.exe`**。
3. 拖入或选择电脑上的 `.ipa` 安装包，点击 **`确认一键下签` / `确认一键续签`**，即可自动通过 USB 安装到 iPhone。

> **开源声明**：本仓库仅托管项目源码、自绘矢量图标与构建脚本，**不包含任何 `.ipa` 安装包或个人登录数据**。

---

## <img src="docs/icons/sparkles.svg" width="22" height="22" align="absmiddle" /> 核心特性

- **智能识别「首次下签 / 历史续签」**：根据本地签发记录与 Team ID 自动判断——新包显示 **「确认一键下签」**，已签过的应用显示 **「确认一键续签」** 并固定原有 `Bundle ID`，覆盖安装 **100% 保留应用内聊天、存档与登录数据**。
- **邮箱 & 中国大陆手机号 Apple ID 全支持**：纯 Python 实现远程 **Anisette v3**（多节点容灾 + `Mac OS X 15.1` 客户端标识兼容，解决 `-23782` 与 `HTTP 503`）+ **GrandSlam SRP-6a** + 受信任设备 / 短信 6 位双重认证。
- **Windows DPAPI 本机加密记住凭证**：首次登录勾选记住凭证后，密码通过 Windows **DPAPI** 绑定当前系统账户加密保存（磁盘无明文），会话过期自动静默刷新免重输密码。
- **iOS 18 Liquid Glass 液态玻璃界面**：多层菲涅尔折射玻璃卡片、方向性高光倒角、`LiquidPrimaryButton` 蓝宝石液态按钮、零边界五次平滑阶跃羽化外框 + 卡片级 DWM Acrylic 实时高斯模糊，登录/账号管理/2FA 弹窗全系毛玻璃风格。
- **极简交互体验**：进度条默认折叠收起，点击签发后平滑展开四步连线节点与进度条；底部自带 **7 天有效期管家** 一键续签；内置 **Apple CgBI PNG 解码器** 与 Flutter 自适应图标合成回退。
- **底部折叠式苹果小工具（默认纯图标）**：主窗口左下角常驻 3 个精简液态玻璃小图标，平时收起不占空间；点开后展开 **设备硬件体检**（屏幕 / 处理器 / 内存 / 固态 / 电池健康度 / 循环次数 / 保修线索与官网跳转）、**自签应用 3 槽位检测** 与 **电源控制 / 硬件标识一键复制**。
- **USB 驱动自检与一键独立安装**：自动检测 `Apple Mobile Device Service` 运行状态；若未启动支持一键提权启动，若未安装可直接在「iPhone 连接状态」卡片内点击 **「安装驱动」** 自动下载并部署官方独立 `AppleMobileDeviceSupport64.msi`（无需安装完整 iTunes）。

---

## <img src="docs/icons/usb.svg" width="22" height="22" align="absmiddle" /> 使用前准备

1. **Apple USB 驱动（`Apple Mobile Device Service`）**：
   - **已装过 iTunes / Windows 11「Apple 设备」/ 爱思驱动的电脑**：系统已具备该底层服务，**直接运行即可，无需重复安装**。
   - **全新裸机 Windows**：无需手动寻找或安装完整 iTunes。程序检测到缺失驱动时，直接在 **「iPhone 连接状态」** 卡片内点击 **「安装驱动」**，即可自动从 Apple 官方服务器并发拉取并提取独立的 `AppleMobileDeviceSupport64.msi` 静默安装并启动服务（期间仅需在 UAC 权限弹窗点一次「是」）。若网络受限，也可手动安装 [Apple 官网桌面版 iTunes](https://www.apple.com/itunes/)（**切勿使用缺少后台服务的旧微软商店版 iTunes**）。
2. **USB 连接并信任电脑**：插紧数据线，解锁 iPhone 屏幕并在弹窗中点击 **「信任此电脑」**。
3. **开启开发者模式（iOS 16+）**：前往手机 **设置 → 隐私与安全性 → 开发者模式** 开启并重启设备。
4. **免费 Apple ID 限制说明**：每台设备同时最多安装 **3 个** 自签应用，每 7 天最多注册 **10 个** App ID，每次签名有效期为 **7 天**。

---

## <img src="docs/icons/terminal.svg" width="22" height="22" align="absmiddle" /> 源码运行与自行封装

### 源码运行
```bash
git clone https://github.com/hanxiaoyu-cmd/iOS-QuickSigner.git
cd iOS-QuickSigner
pip install -r requirements.txt
python app.py
```
> 源码模式下若 `bin/plumesign.exe` 不存在，首次签名时会自动从官方 Release 拉取。也支持直接双击 `启动续签助手.vbs` 或 `一键续签.bat` 启动（优先使用 `dist/` 封装版）。

### 自行构建 Windows x64 免安装封装版
```bash
pip install pyinstaller
python packaging/build_release.py
```
构建完成后将在 `dist/` 下生成免安装目录 `dist/iOS极速签发助手/` 与发布压缩包 `dist/iOS-QuickSigner-v1.0.0-Windows-x64.zip`。

---

## <img src="docs/icons/folder.svg" width="22" height="22" align="absmiddle" /> 项目结构

```text
├── app.py                  # 桌面程序入口
├── core/
│   ├── paths.py            # 源码 / PyInstaller 打包双模式路径分离
│   ├── anisette_v3.py      # 远程 Anisette v3 客户端（多节点容灾）
│   ├── apple_gsa.py        # GrandSlam SRP-6a 登录与 2FA 校验
│   ├── apple_developer.py  # QH65B2 证书、设备注册与描述文件签发
│   ├── apple_tls.py        # certifi + Apple Root CA 证书链合并
│   ├── credentials.py      # Windows DPAPI 本机凭据加解密
│   ├── account_store.py    # 账号、签发历史与下签/续签判定
│   ├── ipa_parser.py       # IPA 元数据与 Apple CgBI 图标解码
│   ├── usbmux.py           # usbmuxd 设备发现与驱动服务提权启动
│   ├── driver_installer.py # 官方独立 USB 驱动并发下载、提取与静默安装
│   ├── apple_device_tools.py # 设备硬件体检、电池/循环、自签槽位与电源控制
│   └── signer_engine.py    # 后台登录与 plumesign 离线重签安装引擎
├── ui/
│   ├── win_glass.py        # DWM Acrylic 与卡片级实时模糊垫层管理
│   ├── widgets.py          # Liquid Glass 卡片、羽化底板、液态按钮与矢量图标
│   ├── toolbox_widgets.py  # 底部纯图标苹果小工具栏与折叠式工具抽屉
│   ├── dialogs.py          # 毛玻璃账号管理、Apple 登录与 2FA 弹窗
│   ├── main_window.py      # 主窗口与折叠式进度抽屉
│   ├── theme.py            # 凸面玻璃胶囊 QSS 样式表
│   └── assets/             # app.ico 与矢量 UI 资源
├── docs/
│   ├── icons/              # 自绘矢量 SVG 图标集
│   └── preview.png         # 脱敏界面预览图
├── packaging/
│   └── build_release.py    # PyInstaller 一键打包与 zip 发布脚本
├── requirements.txt
└── LICENSE                 # MIT 开源协议
```

---

## <img src="docs/icons/shield.svg" width="22" height="22" align="absmiddle" /> 隐私与安全说明

- 所有账号会话、DPAPI 加密密码、开发证书与私钥、签发历史均**仅存储在本地 `data/` 目录**（封装版位于 `iOS极速签发助手.exe` 同级 `data/`），绝不会上传至任何第三方服务器。
- 本项目的 `.gitignore` 与构建脚本均已严格排除 `*.ipa`、`*.tipa`、`data/`、`*.mobileprovision` 与私钥文件。

---

## <img src="docs/icons/heart.svg" width="22" height="22" align="absmiddle" /> 致谢与协议

- 底层离线签名与 USB 装机内核基于开源项目 **[claration/impactor (`plumesign`)](https://github.com/claration/impactor)**，感谢原作者的出色贡献。
- 本项目基于 **[MIT License](LICENSE)** 开源发布。仅供个人学习与合法自签测试使用。
