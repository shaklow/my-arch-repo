# myarchrepo (`shaklow/my-arch-repo`)

基于 GitHub Actions 与 GitHub Releases 构建的多架构（`x86_64` + `aarch64`）个人 `pacman` 软件包仓库，自动根据客户端设备架构匹配对应的 Release（`packages-$arch`）。

## 已收录软件包

- `arm-compiler-for-embedded` (`6.24`): Arm Compiler for Embedded (`armclang`)，支持 `x86_64` 与 `aarch64`（Arch Linux / Arch Linux ARM）。
- `fluent-serial-assistant`（仅 `x86_64`）：串口调试助手，支持波形、图像、多会话画布和 MCP。[Fluent Serial Assistant](https://github.com/shaklow/FluentSerialAssistant)
- `linux-wallpaperengine-gui`（仅 `x86_64`）：来自 shaklow 分支的动态壁纸管理器，支持 Noctalia 壁纸取色。[Linux Wallpaper Engine GUI](https://github.com/shaklow/linux-wallpaperengine-gui)
- `steam-arm64`（仅 `aarch64`）：Valve 原生 ARM64 Steam 公开测试客户端的安装与启动工具。
- GDS（仅 `x86_64`）：收录 `gds-files` 文件管理器、`gds-images` 图像查看与编辑工具，以及 `xdg-desktop-portal-gds`。 [GDS 发布](https://github.com/GanDesktop/gds/releases)
- Arch Erhai（仅 `aarch64`）收录 `erhai-device`、`erhai-cover`、`erhai-tuned`、`erhai-zram`、`erhai-audio`、`erhai-iris-vaapi`、`erhai-sensors`、`erhai-sddm` 和 `erhai-boot`，以及 `linux-erhai`、`linux-erhai-headers` 和对应版本的内核包。适用设备为 OnePlus Pad 2 Pro OPD2413。[Arch Erhai](https://github.com/shaklow/arch-erhai/tree/arch-erhai)

## 客户端配置

### 1. 导入并信任 GPG 公钥

```bash
curl -sL https://raw.githubusercontent.com/shaklow/my-arch-repo/main/myarchrepo.gpg | sudo pacman-key --add -
sudo pacman-key --lsign-key 38E378A8C6A8B675A7409D975E6CB40C1A5C6EF8
```

### 2. 添加源到 `/etc/pacman.conf`

`pacman` 会自动将 `$arch` 替换为当前设备的架构（`x86_64` 或 `aarch64`）：

```ini
[myarchrepo]
SigLevel = Required DatabaseOptional
Server = https://github.com/shaklow/my-arch-repo/releases/download/packages-$arch
```

### 3. 刷新缓存并安装

```bash
sudo pacman -Syu
sudo pacman -S arm-compiler-for-embedded
```

Arch Erhai 用户可按需安装相应设备包。安装后通过 `sudo pacman -Syu` 原地更新。
固件、传感器 ROM 配置和单台设备的校准数据需本地导入。内核包包含匹配的 DTB，
启动和回退需先按项目文档配置 UKI 和 rEFInd。[设备包安装](https://github.com/shaklow/arch-erhai/blob/arch-erhai/docs/package-migration.md) · [内核与回退](https://github.com/shaklow/arch-erhai/blob/arch-erhai/docs/uki.md#kernel-packages-and-rollback)

### Erhai Mesa 测试源

仅在 OPD2413 上测试专用 Mesa 时，把以下条目放在 `[extra]` 之前，沿用上面导入的签名公钥。
此源内的四个包要在同一次事务内更新。

```ini
[myarchrepo-erhai-testing]
SigLevel = Required DatabaseRequired
Server = https://github.com/shaklow/my-arch-repo/releases/download/packages-erhai-testing-$arch
```

```bash
sudo pacman -Syu myarchrepo-erhai-testing/{mesa,vulkan-freedreno,vulkan-swrast,vulkan-mesa-implicit-layers}
```

回到标准驱动时，删除整个测试源条目，再运行
`sudo pacman -Syu extra/{mesa,vulkan-freedreno,vulkan-swrast,vulkan-mesa-implicit-layers}`。
在使用测试源期间，该源中的 Mesa 套件优先于 `[extra]`。候选版通过 ARM64 离线测试，
设备渲染和性能仍待实机验证。[Mesa 候选版记录](https://github.com/shaklow/arch-erhai/blob/arch-erhai/docs/mesa-audit.md#a8xx-exact-width-ssbo-candidate)

## 新增或更新软件包

1. 在 `pkgs/<pkg-name>/` 下放置 `PKGBUILD`（以及 `.SRCINFO`、`.install` 等文件）。
2. 推送到 `main` 分支后，GitHub Actions 会自动检测当前架构是否受支持、增量构建未发布版本的包、使用 GPG 签名并更新 `packages-x86_64` / `packages-aarch64` Release。
3. 如需重新编译 `pkgs/` 下已有的 PKGBUILD，可在 GitHub Actions 页面手动触发工作流并勾选 `force_rebuild`。

## Fluent Serial Assistant 自动更新

上游 `main` 的 Arch 构建和安装检查通过并发布 x86_64 输入包后，会用 `ERHAI_REPO_DISPATCH_TOKEN` 触发本仓库导入。本仓库核对构建来源、SHA-256、包名、版本和架构，再使用现有密钥签名并更新 `packages-x86_64`。如需重试，可在 Actions 中运行 **Build and Release Pacman Repo** 并勾选 `fluentserial_only`。[上游触发工作流](https://github.com/shaklow/FluentSerialAssistant/actions/workflows/dispatch-myarchrepo.yml) · [导入工作流](https://github.com/shaklow/my-arch-repo/actions/workflows/build.yml)

配置好本源后，用 `sudo pacman -Syu myarchrepo/fluent-serial-assistant` 安装或升级。

## Linux Wallpaper Engine GUI 自动更新

GUI 的 `main` 每次推送都会请求构建。软件源从最新提交构建 x86_64 Arch 包，运行 Go 测试，通过后签名并更新 `packages-x86_64`。包版本包含提交数和短 SHA，已发布的版本会跳过。每 6 小时也会检查一次更新。[触发工作流](https://github.com/shaklow/linux-wallpaperengine-gui/actions/workflows/publish-myarchrepo.yml) · [构建和发布工作流](https://github.com/shaklow/my-arch-repo/actions/workflows/build.yml)

即时触发使用 GUI 仓库的 Actions Secret `MYARCHREPO_DISPATCH_TOKEN`，令牌只需对 `shaklow/my-arch-repo` 有 **Actions: Read and write** 权限。也可以在软件源的工作流中勾选 `wallpaperengine_gui_only` 手动发布。

配置好本源后，通过 `sudo pacman -Syu myarchrepo/linux-wallpaperengine-gui` 安装或升级。运行动态壁纸还需要系统中有 `linux-wallpaperengine`。

## Steam ARM64

```bash
sudo pacman -Syu myarchrepo/steam-arm64
steam-arm64 --setup-only
steam-arm64
```

首次安装从 Valve CDN 下载约 531 MiB，按包内的 Valve 清单校验 SHA-256 后解压。签名包提供启动器和清单，客户端及其自更新保存在 `~/.local/share/Steam-ARM64`（设置了 `XDG_DATA_HOME` 时使用该目录）。已有其他 Steam 安装占用的 `~/.steam` 链接需要由用户处理，启动器会保留这些链接。 [Valve 更新清单](https://client-update.steamstatic.com/steam_client_publicbeta_linuxarm64)

此包用于测试 ARM64 原生客户端。Valve 的通用 Linux 客户端目前尚未正式支持 ARM，部分构建需要 4 KiB 内核页。可以用 `getconf PAGESIZE` 检查，`4096` 表示 4 KiB。运行 x86 游戏需要另行设置兼容环境。 [Valve 支持说明](https://github.com/ValveSoftware/steam-for-linux/issues/13745#issuecomment-6215772843)

### 从配方安装 Steam ARM64

Paru 可以像读取 AUR 一样读取这个仓库的源码配方。在 ARM64 设备上，把下面的段落添加到 `/etc/paru.conf`，或添加到正在使用的 `~/.config/paru/paru.conf`。

```ini
[myarchrepo-src]
Url = https://github.com/shaklow/my-arch-repo.git
Path = packaging/steam-arm64
```

```bash
paru -Sy --pkgbuilds
paru -S --pkgbuilds myarchrepo-src/steam-arm64-bootstrap
steam-arm64
```

Paru 从 GitHub 拉取配方，由 `makepkg` 从 Valve CDN 下载约 531 MiB 并校验 SHA-256，然后把引导压缩包安装到 `/usr/share/steam-arm64/bootstrap`。首次启动会把它们解包到用户目录，随后由 Steam 自更新。`steam-arm64-bootstrap` 与软件源里的 `steam-arm64` 二选一，切换时可沿用已有的用户目录。若已克隆仓库，也可以用 `paru -Bi ./packaging/steam-arm64` 本地构建安装。 [源码配方](packaging/steam-arm64/PKGBUILD)

## GitHub Releases 自动更新

GitHub Actions 每 6 小时检查清单中各项目的最新正式发布，校验 Arch 包的 SHA-256、名称、版本和架构，再用本仓库的密钥签名并更新对应架构的软件源。完整发布的现有版本会跳过。如需立即检查，可手动运行 **Build and Release Pacman Repo** 并勾选 `github_releases_only`。其他直接在 GitHub Releases 提供 Arch 包的项目，在来源清单中登记仓库、目标架构和包名即可。 [来源清单](pkgs/github-releases.json) · [导入工作流](https://github.com/shaklow/my-arch-repo/actions/workflows/build.yml)

GDS 当前提供 `x86_64` 的 Arch 包，已配置软件源的客户端可安装：

```bash
sudo pacman -Syu gds-files gds-images xdg-desktop-portal-gds
```

## Arch Erhai 自动更新

`arch-erhai` 分支上的 ARM64 设备包、内核或 Mesa 构建通过后，会公开构建归档并触发此仓库的 Actions。
导入流程校验归档的 SHA-256、包名和架构，只发布更新版本。设备包和内核进入 `packages-aarch64`，
专用 Mesa 进入独立测试源。修改包内容时，在 Arch Erhai 中递增 `pkgver` 或 `pkgrel`。

跨仓库触发使用 `arch-erhai` 中的 `ERHAI_REPO_DISPATCH_TOKEN`。该令牌只需对本仓库拥有 **Actions: Read and write**。
令牌到期或触发失败时，可在此仓库的 Actions 手动运行 **Build and Release Pacman Repo** 并勾选 `erhai_only`。
各类包首次自动发布前，仍使用仓库中锁定的初始归档。[初始产物清单](pkgs/erhai-artifacts.json) · [导入工作流](https://github.com/shaklow/my-arch-repo/actions/workflows/build.yml)

初始版本的源码与构建记录见 [设备包构建](https://github.com/shaklow/arch-erhai/actions/runs/46530016073)、
[内核打包](https://github.com/shaklow/arch-erhai/actions/runs/46395287504)、
[内核源码](https://github.com/shaklow/linux-erhai/tree/erhai/arch-7.2.15) 和
[Mesa 构建](https://github.com/shaklow/arch-erhai/actions/runs/46416426562)。
