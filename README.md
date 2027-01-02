# myarchrepo (`shaklow/my-arch-repo`)

基于 GitHub Actions 与 GitHub Releases 构建的多架构（`x86_64` + `aarch64`）个人 `pacman` 软件包仓库，默认从 Cloudflare R2 获取签名包及索引，GitHub Releases 作为备用源。

## 已收录软件包

- `arm-compiler-for-embedded` (`6.24`): Arm Compiler for Embedded (`armclang`)，支持 `x86_64` 与 `aarch64`（Arch Linux / Arch Linux ARM）。
- `fluent-serial-assistant`（`x86_64`、`aarch64`）：串口调试助手，支持波形、图像、多会话画布和 MCP。[Fluent Serial Assistant](https://github.com/shaklow/FluentSerialAssistant)
- `fluenthmi-studio`（`x86_64`、`aarch64`）：可视化上位机设计器与运行环境（来自 shaklow 分支，内置可选 MCP stdio 服务 `fluenthmi-mcp` 与 Studio/Runtime 本地 IPC 控制）。[FluentHMI Studio](https://github.com/shaklow/FluentHMI-Studio)
- `linux-wallpaperengine-gui`（仅 `x86_64`）：来自 shaklow 分支的动态壁纸管理器，支持 Noctalia 与 Denial 壁纸取色。[Linux Wallpaper Engine GUI](https://github.com/shaklow/linux-wallpaperengine-gui)
- `gaze`、`gaze-gui`（仅 `aarch64`）：来自 [GunduLabs/gaze](https://github.com/GunduLabs/gaze) 稳定版的人脸认证核心包（静态链接 OpenCV，附带 `aarch64` ONNX Runtime）。
- `pad2pro-face-unlock`（仅 `aarch64`）：一加平板 2 Pro（Arch Erhai / Denial）的 Gaze 人脸解锁套件，通过 `braun` 相机服务与 `v4l2loopback` 桥接前置摄像头；单包含 `gaze-bridge`、`gaze-overlay`、配置脚本以及 `linux-erhai`、`linux-erhai-lts`、`linux-erhai-testing` 三个内核系列的 `v4l2loopback.ko`。[上游仓库](https://github.com/shaklow/px13-face-unlock)
- [gSlapper](#gslapperarm64)（仅 `aarch64`）可选的 Wayland 视频与图片壁纸工具。
- `wayland-fps`（`x86_64`、`aarch64`）：Wayland/Umbriel 呈现帧率探针，支持自动定位 Wayland 显示与自定义采样间隔。
- `erhai-umbriel`（仅 `aarch64`）：Arch Erhai 的 Umbriel 盖板守护，合盖后关闭内置屏幕并屏蔽输入防止误唤醒，外接显示器时保持蛤壳模式，并提供电源键短按/长按分发，仅在 Umbriel 会话运行。
- `erhai-denial-lid`（仅 `aarch64`）：Arch Erhai 的 Denial 盖板输入守卫，合盖时抓住内置输入阻止盖板触点持续刷新 Denial 的空闲计时，附带 libinput Pogo 键盘 quirk。
- Arch Erhai UniXNU（仅 `aarch64`）收录 Arch Erhai 内核、配套头文件、`erhai-boot`、`erhai-boot-switch`、`erhai-session-switch` 和 OPD2413 设备包。 [UniXNU 安装指南](https://github.com/shaklow/arch-erhai/blob/arch-erhai-unixnu/docs/unixnu.md)

## gSlapper（ARM64）

[上游](https://github.com/Nomadcxx/gSlapper) 的稳定版由[统一发布工作流](.github/workflows/build.yml)每 6 小时检查一次。[构建脚本](scripts/stage-gslapper.py)核对正式版标签和上游主分支的源码校验值，使用[本地配方](packaging/gslapper/PKGBUILD)在 ARM64 上编译、运行 Meson 测试并检查两个可执行文件。仅提供可选软件包，不自动启用用户服务。

在 Umbriel 图形会话内运行，按实际路径替换视频文件名。若已有壁纸服务占用背景图层，先暂停它再测试。

```sh
sudo pacman -Syu --needed gslapper
gslapper -o "no-audio loop" DSI-1 "$HOME/Videos/wallpaper.mp4"
```

按 Ctrl+C 退出。后续用 `sudo pacman -Syu` 更新。GStreamer 自动选择解码器。使用 H.264 视频检查实际解码路径时可运行

```sh
env GST_DEBUG_NO_COLOR=1 GST_DEBUG="GST_ELEMENT_FACTORY:4,decodebin:5" gslapper -o "no-audio loop" DSI-1 "$HOME/Videos/wallpaper.mp4" 2>gslapper-gst.log
grep -Ei 'v4l2.*dec|va.*h264dec|avdec_h264|openh264dec' gslapper-gst.log
```

检查播放成功时最终连接的解码器，仅列出候选插件不能证明硬解生效。`avdec_h264` 和 `openh264dec` 为软解。V4L2 和 VA 路径需在设备上核实，参见 [Erhai 视频检查](https://github.com/shaklow/arch-erhai/blob/arch-erhai-unixnu/docs/video.md)。日志可能包含本机文件路径。

## Denial Mobile（aarch64）

新版 Arch Erhai 使用 Denial 官方的 `[denial]` 和 `[denial-phone]`，由 Phonewave 负责桌面及移动服务更新。本站提供 `erhai-overrides`、UniXNU 工具和设备内核。首次发布适配包时从本源索引移除 battery-stats、stylus-link 和 weatherd，保留历史下载。不要在旧 SDDM 镜像上直接启用完整手机源。请参阅[新镜像说明](https://github.com/shaklow/arch-erhai/blob/arch-erhai-unixnu/docs/desktop.md)。

### Erhai 会话切换

[erhai-session-switch](pkgs/erhai-session-switch/PKGBUILD) 提供 `erhai-session`，用于在 tty1 上的 Denial 与 Umbriel 会话之间切换。安装后：

```sh
sudo pacman -Syu --needed erhai-session-switch
erhai-session status
sudo erhai-session umbriel      # 切换并设为开机默认
sudo erhai-session denial
sudo erhai-session toggle
sudo erhai-session -t umbriel   # 临时切换，不修改开机默认
sudo erhai-session -t denial
sudo erhai-session -t toggle
```

持久切换会启用目标会话服务并禁用另一个；`-t` 临时切换不修改 `denial.service` 和 `umbriel-session.service` 的开机启用状态。目标会话已经运行时，命令只返回说明，不停止或重启任何服务；持久模式仅补设开机默认。切换由独立的 systemd 一次性服务执行，避免停止当前会话时中断操作。两个会话服务互斥占用 tty1；使用前需已安装 `denial`、`umbriel` 和所需的 `noctalia` shell。

### Wayland FPS 探针

[wayland-fps](pkgs/wayland-fps/PKGBUILD) 提供 `wayland-fps`，通过 Wayland layer-shell 和 frame callback 统计 Umbriel 合成器每秒实际呈现的帧率，并自动定位当前 `XDG_RUNTIME_DIR` 和正在运行的 Wayland 显示：

```sh
sudo pacman -Syu --needed wayland-fps
wayland-fps              # 默认每 1 秒输出一次
wayland-fps -i 0.5       # 每 0.5 秒输出一次
wayland-fps --interval 2 # 每 2 秒输出一次
wayland-fps --help
```

输出包含当前显示名、分辨率/刷新率、每窗口 FPS、平均帧耗时和最大帧间隔；50ms 以上的采样间隔可手动指定，范围 0.05 到 3600 秒。探针仅测量合成器呈现节奏，不会改变桌面配置。

### Erhai Umbriel 盖板守护

[erhai-umbriel](pkgs/erhai-umbriel/PKGBUILD) 提供用户态 `erhai-umbriel`，用于 Arch Erhai 上配合 Umbriel 处理键盘盖和输入唤醒：合盖瞬间立即抓住内置触摸屏、手写笔、键盘盖、触控板等输入设备，防止盖板触点送入 libinput 或误唤醒，随后在 logind 完成锁屏时通过 `umbriel msg dpms-off` 关闭内置屏幕；开盖时等待触摸结束再释放输入并重新点亮屏幕，不会自动解锁。

外接显示器保持点亮并进入蛤壳模式：合盖只关闭 `DSI-`/`eDP-`/`LVDS-` 内置面板，不会回退去关闭外接屏；只要仍有外接显示器点亮，就只抓住内置触摸屏、手写笔和 Pogo 键盘/触控板，外接键盘鼠标仍可正常使用。合盖期间会跟随输出热插拔与 DPMS 变化切换保护范围；没有外接显示器点亮时则抓住全部交互输入防止误唤醒。用户需属于 `input` 组（Erhai 默认用户已加入），`umbriel` 需处于运行状态。

安装后会自动完成配置：

- 包内附带 `/usr/lib/systemd/user/umbriel.service.wants/erhai-umbriel.service`，由 Umbriel 会话自动拉起用户服务，无需手动 `enable`；单元内 `ExecCondition=erhai-umbriel check-session` 仍会核对 `XDG_CURRENT_DESKTOP`、Umbriel socket 与 IPC，Denial 等其他会话会被跳过。
- 安装/升级脚本会以当前用户（`SUDO_USER`，或已存在 Umbriel 配置的 `/home` 用户）运行 `erhai-umbriel setup`：在 `~/.config/umbriel/config.toml` 中加入电源键短按/长按绑定，将承载盖子开关/音量下键的 `gpio-keys` 和承载音量上键的 `pmic_resin` 在 Umbriel/libinput 中禁用（`[[input.device]]` 中对应 `enabled = false`，音量键改由守护进程直接处理），并移除此前临时使用的 `[events]` `lid_close`/`lid_open` DPMS 钩子；已有自定义 `XF86PowerOff` 绑定会保留。锁屏仍由 systemd-logind 独立读取盖子开关完成。
- 若安装时无法连接用户 systemd，下一次 Umbriel 会话启动时服务的 `ExecStartPre=erhai-umbriel setup` 也会补做配置；安装时若 Umbriel 正在运行，脚本会尝试重启服务使其立即加载新版本。

```sh
sudo pacman -Syu --needed erhai-umbriel
erhai-umbriel status
```

锁屏仍由 systemd-logind 的 `HandleLidSwitch=lock`（`phonewave-system` 提供）负责，`erhai-umbriel` 不修改锁屏策略。修改配方后推送到 `main` 即由统一工作流自动构建、签名并发布 aarch64 包。

`erhai-umbriel` 运行时还会直接 grab 电源键设备（`pmic_pwrkey`），由守护进程独立处理短按/长按，因此锁屏状态下也能正常控制显示器：短按在屏幕点亮时立即熄屏并延时 0.5 秒锁屏，在屏幕已关闭（包括锁定状态）时点亮屏幕并保持锁定；长按 0.6 秒打开 Noctalia 的电源菜单（`noctalia msg panel-open session`）。系统从 suspend 恢复时，守护进程通过 `CLOCK_BOOTTIME` 与 `CLOCK_MONOTONIC` 的差值检测恢复，并忽略用于唤醒的电源键事件，避免唤醒后立即又被当作短按而锁屏熄屏。

`power-key` 子命令和 `~/.config/umbriel/config.toml` 中的 `XF86PowerOff` 绑定保留为服务未运行时的兜底（服务运行时电源键设备被独占，绑定不会重复触发）。`erhai-umbriel setup` 会写入：

```toml
"XF86PowerOff" = { action = 'spawn erhai-umbriel power-key press', release = 'spawn erhai-umbriel power-key release', repeat = false }
```

阈值和动作可通过环境变量 `ERHAI_UMBRIEL_POWER_HOLD_SECONDS`、`ERHAI_UMBRIEL_POWER_SHORT`、`ERHAI_UMBRIEL_POWER_LONG` 覆盖。

合盖期间音量上/下键仍会正常调节音量，但不会点亮屏幕：守护进程直接读取 `pmic_resin`（音量上）和 `gpio-keys`（音量下）的原始事件，按 `~/.config/umbriel/config.toml` 中 `XF86AudioRaiseVolume`/`XF86AudioLowerVolume` 的 spawn 命令执行并模拟按住连发；合盖时只执行音量命令、不唤醒显示器，开盖时行为与普通音量键一致。命令可用 `ERHAI_UMBRIEL_VOLUME_UP_COMMAND`、`ERHAI_UMBRIEL_VOLUME_DOWN_COMMAND` 覆盖。由于这两个设备在 Umbriel/libinput 中被禁用，Umbriel 自身的 `[events]` `lid_close`/`lid_open` 钩子不会收到 `gpio-keys` 事件（锁屏仍由 logind 独立读取盖子开关，显示开关由 `erhai-umbriel` 处理）。

### Erhai Denial 盖板输入守卫

[erhai-denial-lid](pkgs/erhai-denial-lid/PKGBUILD) 提供用户态 `erhai-denial-lid`，用于解决 Denial 合盖后屏幕整夜不灭的问题：键盘盖合上时会持续压住内置触摸屏和 Pogo 键盘，Denial 把这些触点当作持续用户活动，导致空闲 DPMS 超时永远不触发；同时 libinput 会把由 platform 总线标记为内置键盘的 Pogo 键盘与盖子开关配对，合盖时的按键事件会伪造一次开盖。

安装后合盖瞬间会立即抓住内置触摸屏、手写笔、手势、Pogo 键盘和触控板，阻止盖板触点与按键继续送到 Denial/libinput；开盖时释放。盖子开关、电源键和外接输入设备不受影响，锁屏仍由 systemd-logind 负责；随后由 Denial 自己的空闲熄屏超时（当前配置 300 秒，可在设置中调短至最低 30 秒）关闭内置屏幕。附带 `/usr/share/libinput/99-erhai-pogo-keyboard.quirks`，将 `OnePlus Pad 3 Keyboard` 标记为外接键盘，避免 libinput 伪造开盖事件；代价是 Pogo 键盘与触控板的禁用触摸板打字（DWT）配对可能失效，需要重启 Denial 会话后生效。

安装并启用（用户服务按 `WantedBy=denial-session.target` 仅在 Denial 会话启动，`ExecCondition=erhai-denial-lid check-session` 还会核对 `XDG_CURRENT_DESKTOP`，Umbriel 等其他会话会被跳过；用户需属于 `input` 组）：

```sh
sudo pacman -Syu --needed erhai-denial-lid
systemctl --user enable --now erhai-denial-lid.service
erhai-denial-lid status
```

修改配方后推送到 `main` 即由统一工作流自动构建、签名并发布 aarch64 包。

## 客户端配置

### 1. 导入并信任 GPG 公钥

```bash
curl -fsSL https://repo.erenche.one/myarchrepo.gpg | sudo pacman-key --add -
sudo pacman-key --lsign-key 38E378A8C6A8B675A7409D975E6CB40C1A5C6EF8
```

### 2. 添加源到 `/etc/pacman.conf`

`pacman` 会自动将 `$arch` 替换为当前设备的架构（`x86_64` 或 `aarch64`）：

```ini
[myarchrepo]
SigLevel = Required TrustedOnly
Server = https://repo.erenche.one/$arch
Server = https://github.com/shaklow/my-arch-repo/releases/download/packages-$arch
```

### 3. 刷新缓存并安装

```bash
sudo pacman -Syu
sudo pacman -S arm-compiler-for-embedded
```

已完成 UniXNU 分区与引导配置的 Arch Erhai 可从本源安装内核和启动工具。由 `linux-erhai` 和 `linux-erhai-headers` 选择同一内核版本，后续随 `sudo pacman -Syu` 更新。

```bash
sudo pacman -Syu linux-erhai linux-erhai-headers erhai-boot erhai-boot-switch
```

`erhai-firmware` 通过 Denial [Erhai 专用启动镜像](https://packages.denialwm.org/images/boot/erhai/) 提供 Wi-Fi、蓝牙、显示与计算相关固件、触控和音频文件。安装时替换 `erhai-firmware-local`。启动时只读加载本机 modem 分区的 DSP 固件。传感器配置和校准留在本机。OPD2413 三系统启动仍待实机验证。 [UniXNU 安装与迁移](https://github.com/shaklow/arch-erhai/blob/arch-erhai-unixnu/docs/unixnu.md)

### Erhai 可选诊断工具

Arch Erhai 镜像默认不安装 [erhai-tools](pkgs/erhai-tools/PKGBUILD)。在已配置本源的 aarch64 系统上运行

```sh
sudo pacman -Syu --needed erhai-tools
erhai-video status
erhai-power
```

`erhai-video` 检查视频设备和编解码支持，运行 `erhai-video --help` 查看测试选项。`erhai-power` 只读采集温度、调度和供电信息。包仅依赖 Python，视频播放器、插件和 Iris VA 驱动按需安装。安装后随 `sudo pacman -Syu` 更新，可用 `sudo pacman -R erhai-tools` 卸载。

### Erhai 可选视频加速

使用带 Iris 解码顺序控制的 UniXNU 内核（从 `7.3.7-perpetua-erhai-2` 开始）。[驱动配方](pkgs/erhai-iris-vaapi/PKGBUILD)随本源构建和签名。保留 Denial FFmpeg，安装后可以用 `erhai-gst-va` 单独启动一个 GStreamer 播放器。

```sh
sudo pacman -Syu --needed erhai-iris-vaapi libva-utils gst-plugin-va gst-plugins-base gst-plugins-good gst-plugins-bad
erhai-gst-va gst-play-1.0 sample.mp4
```

[ARM64 安装与卸载检查](https://github.com/shaklow/arch-erhai/actions/runs/49225301827)已通过。具体播放、浏览器和硬编码效果仍需[实机验证](https://github.com/shaklow/arch-erhai/blob/arch-erhai-unixnu/docs/video.md)。

### Erhai 主力内核和 LTS 备用内核

两个系列都由 `[myarchrepo]` 提供，无需启用测试源。原 `linux-erhai` 从 `1:7.3.7-7` 起随常规更新切换到 Ubuntu 快充。希望继续使用 Denial 充电时，请安装 LTS 并将默认项设为 `linux-erhai-lts`。先检查[设备电量计](https://github.com/shaklow/arch-erhai/blob/arch-erhai-unixnu/docs/erhai-variants.md)并保留外部恢复备份。

```bash
sudo pacman -Syu --needed linux-erhai linux-erhai-lts
sudo erhai-boot list
sudo erhai-boot set-default linux-erhai
sudo erhai-boot verify
```

只用主力版可省略 `linux-erhai-lts`。编译外部模块时按需安装 `linux-erhai-headers` 和 `linux-erhai-lts-headers`。日后用 `sudo pacman -Syu` 更新。

旧 `linux-erhai-testing 1:7.3.7-3` 不会自动改名。以上检查通过后重启，核对 `uname -r` 与 `sudo erhai-boot status`，确认正在运行新系列且默认项已切换，再卸载旧包。如果装了测试版头文件，请在同一条命令里加上 `linux-erhai-testing-headers`。不再使用测试内核时可停用测试源。

```bash
sudo pacman -R linux-erhai-testing
sudo erhai-boot verify
```

[切换默认内核和迁移旧版](https://github.com/shaklow/arch-erhai/blob/arch-erhai-unixnu/docs/kernel-series.md)

### Erhai 显示测试内核

测试源提供独立的 `linux-erhai-testing` 和配套头文件。版本 `1:7.3.7-10` 基于正式版 `1:7.3.7-9`，同步电池初始化和温度修复。双 DSI 视频模式下，主接口调用共享控制器刷新回调后才跳过从接口重复写入。GPU 调频策略与正式版一致。仅供已验证正式版 Ubuntu 快充方案的 C.34 QBG 设备。保留正式内核和默认启动项，按[测试说明](https://github.com/shaklow/arch-erhai/blob/arch-erhai-unixnu/docs/gpu-trial.md)操作。请将测试源放在正式源之后。

### Erhai Mesa 正式版

ARM64 正式源提供同名的 Mesa 与三个 Vulkan 包。将 `[myarchrepo]` 放在 `[extra]` 前会影响所有 ARM64 设备。仅在希望使用这套驱动时这样设置。若已升级 libdisplay-info 到 0.4.0，请将四个图形包一起升级至 `1:26.3.2-2.4` 或更新版本。旧版 -2.3 的两个 Vulkan 驱动依赖 libdisplay-info.so.3，不能用指向 .so.4 的软链接替代。仅为 Mesa 启用过测试源时可移除该条目，测试内核用户将测试源放在正式源之后。

```sh
sudo pacman -Syu --needed myarchrepo/{mesa,vulkan-freedreno,vulkan-swrast,vulkan-mesa-implicit-layers}
```

每天检查 Mesa 上游配方和 ARM64 官方源的 libdisplay-info ABI。两个 Vulkan 驱动都要求匹配的 SONAME。以后使用 `sudo pacman -Syu`，若遇到依赖冲突请等待匹配的重建包或整体切回官方版。恢复官方驱动时将 `[extra]` 放到两个自定义源之前，再运行 `sudo pacman -Syu extra/{mesa,vulkan-freedreno,vulkan-swrast,vulkan-mesa-implicit-layers}`。重启图形会话验证。[补丁与验证记录](https://github.com/shaklow/arch-erhai/blob/arch-erhai-unixnu/docs/mesa-audit.md)

### Erhai 测试源

仅在需要实验内核时添加。沿用正式源签名公钥。

```ini
[myarchrepo-erhai-testing]
SigLevel = Required TrustedOnly
Server = https://repo.erenche.one/testing/$arch
Server = https://github.com/shaklow/my-arch-repo/releases/download/packages-erhai-testing-$arch
```

## 新增或更新二进制软件包

1. 在 `pkgs/<pkg-name>/` 下放置 `PKGBUILD`（以及 `.SRCINFO`、`.install` 等文件）。
2. 推送到 `main` 分支后，GitHub Actions 会自动检测当前架构是否受支持、增量构建未发布版本的包、使用 GPG 签名并更新 `packages-x86_64` / `packages-aarch64` Release。
3. 如需重新编译 `pkgs/` 下已有的 PKGBUILD，可在 GitHub Actions 页面手动触发工作流并勾选 `force_rebuild`。

## Paru 源码配方仓库

`pkgbuilds/` 下每个子目录放一套配方，由 Paru 在设备上构建和安装。把以下配置添加到 `/etc/paru.conf` 或当前使用的 `~/.config/paru/paru.conf`。如果已有 `[myarchrepo-src]`，把该段的 `Path` 更新为 `pkgbuilds`。

```ini
[myarchrepo-src]
Url = https://github.com/shaklow/my-arch-repo.git
Path = pkgbuilds
```

刷新配方后，可以按 `myarchrepo-src/包名` 安装，例如：

```bash
paru -Sy --pkgbuilds
paru -S myarchrepo-src/steam-arm64
paru -S myarchrepo-src/rscode-bin-x
paru -S myarchrepo-src/ardia-arm64
```

`pkgbuilds/rscode-bin-x` 面向 `x86_64` 与 `aarch64` 提供 [RSCode](https://github.com/rokartur/rscode) 官方 `.pacman` 二进制配方（`provides=('rscode')`，`conflicts=('rscode' 'rscode-bin')`，包名与 AUR 区分）。[自动更新工作流](.github/workflows/update-rscode-pkgbuild.yml)每 6 小时检查一次最新正式 Release，无新版时仅核对 API 摘要直接跳过；发现新版后校验双架构 `.pacman` 的 SHA-256 与 `.PKGINFO`，重新生成 `PKGBUILD` 和 `.SRCINFO` 并推送到 `main`。

`pkgbuilds/ardia-arm64` 仅面向 `aarch64` 提供 [Ardia](https://github.com/ardia-browser/ardia) 官方预编译 Linux ARM64 `.tar.xz` 配方（`provides=('ardia')`，`conflicts=('ardia' 'ardia-bin' 'unofficial-ardia-bin')`），并移除与 `pacman` 冲突的 polkit 自更新动作。[自动更新工作流](.github/workflows/update-ardia-pkgbuild.yml)每 6 小时检查一次最新正式 Release，使用上游固定的 Ed25519 公钥校验 `Ardia-<ver>-linux-arm64-update.txt` 签名并核对资产 SHA-256/大小后更新 `PKGBUILD` 和 `.SRCINFO`。

添加新配方时，在 `pkgbuilds/<pkgbase>/` 放入 `PKGBUILD` 和它引用的本地文件。在该子目录运行 `makepkg --printsrcinfo > .SRCINFO`，把配方和 `.SRCINFO` 一起提交到 `main`。更新配方时也重新生成 `.SRCINFO`。客户端刷新一次即可发现新包。

## Fluent Serial Assistant 自动更新

上游 `main` 的 Arch 构建和安装检查通过并发布 x86_64 和 aarch64 输入包后，会用 `ERHAI_REPO_DISPATCH_TOKEN` 触发本仓库导入。本仓库核对构建来源、SHA-256、包名、版本和架构，再使用现有密钥签名并分别更新 `packages-x86_64` 和 `packages-aarch64`。如需重试，可在 Actions 中运行 **Build and Release Pacman Repo** 并勾选 `fluentserial_only`。[上游触发工作流](https://github.com/shaklow/FluentSerialAssistant/actions/workflows/dispatch-myarchrepo.yml) · [导入工作流](https://github.com/shaklow/my-arch-repo/actions/workflows/build.yml)

配置好本源后，用 `sudo pacman -Syu myarchrepo/fluent-serial-assistant` 安装或升级。

## 一加平板 2 Pro 人脸解锁（pad2pro-face-unlock）自动更新

[shaklow/px13-face-unlock](https://github.com/shaklow/px13-face-unlock) 的 `main` 工作流在 ARM64 上使用 `makepkg` 构建单个 `pad2pro-face-unlock` 包（内含桥接、overlay、配置脚本和三个内核系列的 `v4l2loopback.ko`），每次运行的包版本号随运行号递增。发布到该仓库的 `ci-latest` 预发布时同时上传 `manifest.json`，并在发布说明中写入 `Source: <提交>`、`Kernels: <内核版本列表>` 和 `Build: <工作流运行链接>`。

上游构建成功后，会通过 `workflow_run` 触发 [dispatch-myarchrepo.yml](https://github.com/shaklow/px13-face-unlock/blob/main/.github/workflows/dispatch-myarchrepo.yml)，使用 `shaklow/px13-face-unlock` 的 Actions Secret `MYARCHREPO_DISPATCH_TOKEN`（对 `shaklow/my-arch-repo` 具有 Actions 写权限）调用本仓库的 `pad2pro_only` 工作流。本仓库的 [stage-pad2pro.py](scripts/stage-pad2pro.py) 核对上游提交仍在 `main`、工作流运行成功、`manifest.json` 来源和全部包资产的 SHA-256/大小，再校验包内 `.PKGINFO`，随后由现有密钥签名并更新 `packages-aarch64`，最后由 R2 同步工作流发布到 `repo.erenche.one`。每 6 小时的定时工作流也会自动检查更新。如需重试，可在 Actions 中运行 **Build and Release Pacman Repo** 并勾选 `pad2pro_only`。

安装单个包即可，它包含 `linux-erhai`、`linux-erhai-lts`、`linux-erhai-testing` 三个内核的 `v4l2loopback.ko`（安装/升级钩子会对所有已安装内核执行 `depmod`），同时替换此前拆分的 `gaze-bridge`、`gaze-overlay`、`v4l2loopback-erhai*` 包：

```sh
sudo pacman -Syu myarchrepo/pad2pro-face-unlock
pad2pro-face-setup
gaze add-face default
```

内核包本身升级到新的 `uname -r` 后，需要等待上游重新构建并更新 `pad2pro-face-unlock`。

`pad2pro-face-setup` 会加载内核模块、应用 udev 权限、启用 `gaze-bridge`/`gazed`/`gaze-overlay`，并写入 `/etc/gaze/config.toml`、`/etc/pam.d/login` 与 Noctalia 配置。

## Linux Wallpaper Engine GUI 自动更新

GUI 的 `main` 每次推送都会请求构建。软件源从最新提交构建 x86_64 Arch 包，运行 Go 测试，通过后签名并更新 `packages-x86_64`。包版本包含提交数和短 SHA，已发布的版本会跳过。每 6 小时也会检查一次更新。[触发工作流](https://github.com/shaklow/linux-wallpaperengine-gui/actions/workflows/publish-myarchrepo.yml) · [构建和发布工作流](https://github.com/shaklow/my-arch-repo/actions/workflows/build.yml)

即时触发使用 GUI 仓库的 Actions Secret `MYARCHREPO_DISPATCH_TOKEN`，令牌只需对 `shaklow/my-arch-repo` 有 **Actions: Read and write** 权限。也可以在软件源的工作流中勾选 `wallpaperengine_gui_only` 手动发布。

配置好本源后，通过 `sudo pacman -Syu myarchrepo/linux-wallpaperengine-gui` 安装或升级。运行动态壁纸还需要系统中有 `linux-wallpaperengine`。

## Gaze（ARM64）

每 6 小时检查 [GunduLabs/gaze](https://github.com/GunduLabs/gaze) 的最新稳定版标签。发现新版本（或手动勾选 `gaze_only` 触发）时，[构建脚本](scripts/stage-gaze.py)在 `aarch64` Arch 容器内复用上游 `Justfile` 与 `nfpm` 配方构建核心包 `gaze` 和 `gaze-gui`（`GAZE_OPENCV=static` 静态链接 OpenCV，并校验上游固定的 `aarch64` ONNX Runtime 校验值、PAM 动态库白名单、安装脚本与文件归属不重叠），随后签名并发布至 `packages-aarch64`。已发布的版本会自动跳过。

配置好本源后，通过以下命令明确从本源安装或升级（避免与 AUR 同名的文件监控工具 `gaze` 混淆）：

```bash
sudo pacman -Syu myarchrepo/gaze myarchrepo/gaze-gui
```

## Steam ARM64

客户端及其自更新保存在 `~/.local/share/Steam-ARM64`（设置了 `XDG_DATA_HOME` 时使用该目录）。启动器会保留已有的其他 Steam 安装链接。 [Valve 更新清单](https://client-update.steamstatic.com/steam_client_publicbeta_linuxarm64)

此包用于测试 ARM64 原生客户端。Valve 的通用 Linux 客户端目前尚未正式支持 ARM，部分构建需要 4 KiB 内核页。可以用 `getconf PAGESIZE` 检查，`4096` 表示 4 KiB。运行 x86 游戏需要另行设置兼容环境。 [Valve 支持说明](https://github.com/ValveSoftware/steam-for-linux/issues/13745#issuecomment-6215772843)

按上面的 Paru 源码仓库步骤安装后，运行 `steam-arm64`。构建时 `makepkg` 从 Valve CDN 下载约 531 MiB 并校验 SHA-256，把引导压缩包安装到 `/usr/share/steam-arm64/bootstrap`。首次启动将它们解包到用户目录，随后由 Steam 自更新。若已克隆仓库，也可以用 `paru -Bi ./pkgbuilds/steam-arm64` 本地构建安装。 [源码配方](pkgbuilds/steam-arm64/PKGBUILD)

从 `1796769581-4` 起，构建时会从已校验的 Valve ARM64 运行时中提取 GTK 2 和 GDK 2，安装在 `/usr/lib/steam-arm64`。若旧版报错 `libgtk-x11-2.0.so.0: cannot open shared object file`，刷新配方并重新安装即可。已有客户端和游戏保留，无需清空用户目录。可用下面的命令检查其他缺失的库。

```bash
rt="${XDG_DATA_HOME:-$HOME/.local/share}/Steam-ARM64/steamrtarm64"
LD_LIBRARY_PATH="$rt:$rt/libs:/usr/lib/steam-arm64" ldd "$rt/steamui.so" | grep -E 'not found|lib(gtk|gdk)-x11'
```

从 `1796769581-5` 起，启动器为 Steam 子进程设置 Valve 自带的运行时工具路径，并检查 `steamwebhelper` 的动态依赖。如果网页反复重启或提示 `Failed creating offscreen shared JS context`，先查看 `tail -n 60 ~/.steam/steam/logs/steamwebhelper.log`。旧包缺少 `libibus-1.0.so.5` 时，可先用 `sudo pacman -S --needed libibus` 补齐，再更新配方。无需切换输入法。

从 `1796769581-6` 起，构建时会从已校验的 Valve ARM64 运行时中提取 GTK 2 版 Ayatana AppIndicator、indicator 与 dbusmenu 库，安装到 `/usr/lib/steam-arm64`，其中 `libayatana-appindicator.so.1` 以 Steam 查找的旧名 `libappindicator.so.1` 提供。此前 `steamui.so` 无法加载该库，因此没有系统托盘图标；更新配方后完全退出并重新启动 Steam 即可。

从 `1796769581-7` 起，桌面入口设置 `Icon=steam-arm64`，并从 Valve 资源包提取图标安装到 `/usr/share/icons/hicolor/128x128/apps/steam-arm64.png`，供应用启动器和桌面显示 Steam 图标。

## GitHub Releases 自动更新

GitHub Actions 每 6 小时检查清单中各项目的最新正式发布，校验 Arch 包的 SHA-256、名称、版本和架构，再用本仓库的密钥签名并更新对应架构的软件源。完整发布的现有版本会跳过。如需立即检查，可手动运行 **Build and Release Pacman Repo** 并勾选 `github_releases_only`。其他直接在 GitHub Releases 提供 Arch 包的项目，在来源清单中登记仓库、目标架构和包名即可。 [来源清单](pkgs/github-releases.json) · [导入工作流](https://github.com/shaklow/my-arch-repo/actions/workflows/build.yml)

例外：[BgPicker 的 Umbriel 分支](https://github.com/shaklow/bgpicker/tree/umbriel-arm64)只导入双架构原生安装测试通过的专用预发布包，核对提交、两个包的校验和与 FFmpeg ABI 后照常签名并同步至 R2；安装或升级：`sudo pacman -Syu myarchrepo/bgpicker-umbriel`。

## Arch Erhai UniXNU 自动发布

Arch Erhai 的 `arch-erhai-unixnu` 分支通过 ARM64 构建和打包验证后，会发布带构建来源的输入归档并触发软件源签名。导入器验证归档摘要、包名、版本和架构。如果自动触发失败，可手动运行 **Build and Release Pacman Repo** 并勾选 `erhai_only`。 [上游发布工作流](https://github.com/shaklow/arch-erhai/actions/workflows/publish-unixnu.yml)

Linux 7.2.15 的旧版本化内核与头文件已从正式索引退役，旧包和签名仍可在历史下载中找到。从 UKI/rEFInd 迁移需使用 UniXNU 安装流程。 [旧方案归档](https://github.com/shaklow/arch-erhai/tree/archive-uki-refind) · [ARM64 下载](https://github.com/shaklow/my-arch-repo/releases/tag/packages-aarch64)

在 ARM64 主源中，[退役清单](scripts/retired_erhai.py)只匹配 Perpetua 7.3.7 的 `-1` 至 `-4` 和 Ubuntu 7.4.0-rc2 v102 的十个旧内核及头文件包。发布流程检查剩余包的依赖，重新签名并发布移除这些条目的索引。文件和签名先留在 GitHub 与 R2，进入下文的观察流程。此操作不卸载设备上的内核。固定包名 `linux-erhai` 和 `linux-erhai-testing` 分别由主源和测试源更新。已安装的旧版长包名不会自动切换，请先按[迁移说明](https://github.com/shaklow/arch-erhai/blob/arch-erhai-unixnu/docs/kernel-series.md)验证新内核启动，再卸载旧包。

## Cloudflare R2 镜像

[同步工作流](https://github.com/shaklow/my-arch-repo/actions/workflows/r2.yml)在 GitHub 发布成功后运行，也支持手动执行。首次启用需在仓库 Actions Secrets 填入限定到 `my-arch-repo` 桶的 `R2_ACCESS_KEY_ID` 和 `R2_SECRET_ACCESS_KEY`。手动执行时勾选 `dry_run` 只核验 GitHub 文件。

同步程序先核对 GPG 指纹、数据库签名、软件包大小、SHA-256 和签名，上传软件包后再更新索引。它只复制当前索引引用的版本，保留已上传的旧文件，需定期关注桶容量。GitHub Releases 的旧包按下文保留规则逐步清理。

[首次同步](https://github.com/shaklow/my-arch-repo/actions/runs/49240779829)后，已从自定义域名复核 28 个软件包及 6 个索引的签名。R2 按文件路径提供下载，没有根目录列表。签名公钥位于 [myarchrepo.gpg](https://repo.erenche.one/myarchrepo.gpg)。如果镜像停止同步但仍返回旧索引，请暂时将 GitHub 地址移到第一行。

### 旧包保留预演（只读）

本地运行 `python3 scripts/retention/preview.py --output retention-preview.json`，
或在 Actions 中运行 **Preview old pacman package retention**。预演不用 R2
访问密钥，不修改索引、不删包。构建或镜像同步在进行时会跳过；三条渠道均需
验证 GitHub / R2 的 `.db` 和 `.files` 签名与内容，发现不同或读取失败则停止。

每渠道以文件名中的精确包名分组，保留索引引用的文件、未列入退役清单的 Erhai 回退包，以及每组最近上传的两对历史包及签名。上述十个精确退役文件在 ARM64 主源豁免历史版本数量下限，仍须通过引用、完整性及时间检查。
文件满 14 天不等于已连续 14 天不被索引引用，首次预演只列待观察候选与估算，
不授权删除。R2 空间按已确认存在且长度匹配的公开包对统计，无法发现仅存于桶
中的文件，不能当作全桶可回收空间。下文自动清理工作流独立维护可删除状态；本预演不会改动它。

### CI 自动清理

**Clean up unreferenced pacman package pairs** 每天北京时间 10:43 运行，也可在
成功镜像后运行。它与正式发布及 R2 写入共用串行队列；发现发布或同步正在排队、
签名无效、索引或发布文件不一致时，不执行删除。不会写入软件源索引。

GitHub 与 R2 的当前索引、清单之外的回退包、未退役的每个包名在每一侧最近上传
的两个历史版本及不完整的包／签名对都保留。候选必须连续至少 14 天不在任何
签名索引里。首次运行只记录起点，上传日期不算观察起点。每个文件和签名对独立计时。其他包更新不会重置计时。
每次扫描重新核对所有渠道的索引。再次被引用、文件或签名变化、失去候选资格的包需要重新观察。
观察间隔超过 36 小时会重置对应渠道的计时。
R2 状态对象只存摘要与观察记录；不会用过期规则按上传时间批量删桶文件。
每次最多处理 12 组，删除前复验索引和文件身份，删除后读回核对。

### Phonewave 桌面元包（Erhai）

`phonewave-image-erhai` 提供并冲突于 `phonewave-image`，保留 `phonewave-system`。每六小时复用发布流程，验证 Denial 签名的空元包，沿用其中的依赖。Mesa、Freedreno 和隐式层使用 Arch 包名，省略 Mali Panfrost。文件管理器 `denial-app-files` 和浏览器 `vector5` 仅列为可选依赖，旧名 `denial-app-browser` 也不强制安装。升级不会自动卸载已安装的应用。遇到未知图形依赖或元包开始携带文件时停止发布。仅在 aarch64 正式源发布，不强制替换其他设备的元包。

已切换官方图形包的平板可执行 `sudo pacman -Syu myarchrepo/phonewave-image-erhai mesa vulkan-freedreno vulkan-mesa-implicit-layers`，同意移除冲突的旧元包，随后执行 `pacman -Dk`。已装的官方 Panfrost 可以保留。后续正常运行 `sudo pacman -Syu`。

### Erhai 触控板边缘拖动

Arch Erhai 新版 Phonewave 桌面镜像默认安装 [libinput-erhai](packaging/libinput-erhai/PKGBUILD)，仅在 aarch64 提供。它只为物理路径为 `pogo/input1` 的触控板启用边缘移动。复用每 6 小时一次的软件源检查，跟随 Arch Linux ARM extra/libinput 的版本和修订号。检查 Arch 源码校验和与上游签名后，在 ARM64 构建并测试，保留本地补丁修订号。已安装用户正常运行 `sudo pacman -Syu` 即可。

仍使用官方 libinput 的旧系统可以手动切换。

```sh
sudo pacman -Syu myarchrepo/libinput-erhai
```

确认替换官方 libinput 后注销并重新登录。桌面须使用动态链接的系统 libinput，并启用轻点点击和轻点拖动。单指轻点一次，迅速再次触碰并保持，拖到距触控板边缘 5 毫米以内停留 120 毫秒，指针就会沿该方向持续移动。越靠外越快，角落支持斜向移动。回到中间可继续手动拖动，抬手停止移动。松开鼠标按键的时间仍由桌面的拖拽锁设置决定。

恢复官方版本时执行 `sudo pacman -Syu extra/libinput` 并重新登录。
