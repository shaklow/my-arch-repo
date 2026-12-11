# myarchrepo (`shaklow/my-arch-repo`)

基于 GitHub Actions 与 GitHub Releases 构建的多架构（`x86_64` + `aarch64`）个人 `pacman` 软件包仓库，自动根据客户端设备架构匹配对应的 Release（`packages-$arch`）。

## 已收录软件包

- `arm-compiler-for-embedded` (`6.24`): Arm Compiler for Embedded (`armclang`)，支持 `x86_64` 与 `aarch64`（Arch Linux / Arch Linux ARM）。
- `fluent-serial-assistant`（仅 `x86_64`）：串口调试助手，支持波形、图像、多会话画布和 MCP。[Fluent Serial Assistant](https://github.com/shaklow/FluentSerialAssistant)
- `linux-wallpaperengine-gui`（仅 `x86_64`）：来自 shaklow 分支的动态壁纸管理器，支持 Noctalia 壁纸取色。[Linux Wallpaper Engine GUI](https://github.com/shaklow/linux-wallpaperengine-gui)
- Arch Erhai 旧版 UKI/rEFInd（仅 `aarch64`）收录 `erhai-device`、`erhai-cover`、`erhai-tuned`、`erhai-zram`、`erhai-audio`、`erhai-iris-vaapi`、`erhai-sensors`、`erhai-sddm` 和 `erhai-boot`，以及 `linux-erhai`、`linux-erhai-headers` 和对应版本的内核包。适用设备为 OnePlus Pad 2 Pro OPD2413。[Arch Erhai](https://github.com/shaklow/arch-erhai/tree/archive-uki-refind)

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

已有 UKI/rEFInd 的 Arch Erhai 用户可按需从正式源安装归档版设备包与内核。
固件、传感器 ROM 配置和单台设备的校准数据需本地导入。内核包包含匹配的 DTB。归档版安装和回退见下方指南。[设备包安装](https://github.com/shaklow/arch-erhai/blob/archive-uki-refind/docs/package-migration.md) · [内核与回退](https://github.com/shaklow/arch-erhai/blob/archive-uki-refind/docs/uki.md#kernel-packages-and-rollback)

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
设备渲染和性能仍待实机验证。[Mesa 候选版记录](https://github.com/shaklow/arch-erhai/blob/archive-uki-refind/docs/mesa-audit.md#a8xx-exact-width-ssbo-candidate)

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
```

添加新配方时，在 `pkgbuilds/<pkgbase>/` 放入 `PKGBUILD` 和它引用的本地文件。在该子目录运行 `makepkg --printsrcinfo > .SRCINFO`，把配方和 `.SRCINFO` 一起提交到 `main`。更新配方时也重新生成 `.SRCINFO`。客户端刷新一次即可发现新包。

## Fluent Serial Assistant 自动更新

上游 `main` 的 Arch 构建和安装检查通过并发布 x86_64 输入包后，会用 `ERHAI_REPO_DISPATCH_TOKEN` 触发本仓库导入。本仓库核对构建来源、SHA-256、包名、版本和架构，再使用现有密钥签名并更新 `packages-x86_64`。如需重试，可在 Actions 中运行 **Build and Release Pacman Repo** 并勾选 `fluentserial_only`。[上游触发工作流](https://github.com/shaklow/FluentSerialAssistant/actions/workflows/dispatch-myarchrepo.yml) · [导入工作流](https://github.com/shaklow/my-arch-repo/actions/workflows/build.yml)

配置好本源后，用 `sudo pacman -Syu myarchrepo/fluent-serial-assistant` 安装或升级。

## Linux Wallpaper Engine GUI 自动更新

GUI 的 `main` 每次推送都会请求构建。软件源从最新提交构建 x86_64 Arch 包，运行 Go 测试，通过后签名并更新 `packages-x86_64`。包版本包含提交数和短 SHA，已发布的版本会跳过。每 6 小时也会检查一次更新。[触发工作流](https://github.com/shaklow/linux-wallpaperengine-gui/actions/workflows/publish-myarchrepo.yml) · [构建和发布工作流](https://github.com/shaklow/my-arch-repo/actions/workflows/build.yml)

即时触发使用 GUI 仓库的 Actions Secret `MYARCHREPO_DISPATCH_TOKEN`，令牌只需对 `shaklow/my-arch-repo` 有 **Actions: Read and write** 权限。也可以在软件源的工作流中勾选 `wallpaperengine_gui_only` 手动发布。

配置好本源后，通过 `sudo pacman -Syu myarchrepo/linux-wallpaperengine-gui` 安装或升级。运行动态壁纸还需要系统中有 `linux-wallpaperengine`。

## Steam ARM64

客户端及其自更新保存在 `~/.local/share/Steam-ARM64`（设置了 `XDG_DATA_HOME` 时使用该目录）。启动器会保留已有的其他 Steam 安装链接。 [Valve 更新清单](https://client-update.steamstatic.com/steam_client_publicbeta_linuxarm64)

此包用于测试 ARM64 原生客户端。Valve 的通用 Linux 客户端目前尚未正式支持 ARM，部分构建需要 4 KiB 内核页。可以用 `getconf PAGESIZE` 检查，`4096` 表示 4 KiB。运行 x86 游戏需要另行设置兼容环境。 [Valve 支持说明](https://github.com/ValveSoftware/steam-for-linux/issues/13745#issuecomment-6215772843)

按上面的 Paru 源码仓库步骤安装后，运行 `steam-arm64`。构建时 `makepkg` 从 Valve CDN 下载约 531 MiB 并校验 SHA-256，把引导压缩包安装到 `/usr/share/steam-arm64/bootstrap`。首次启动将它们解包到用户目录，随后由 Steam 自更新。若已克隆仓库，也可以用 `paru -Bi ./pkgbuilds/steam-arm64` 本地构建安装。 [源码配方](pkgbuilds/steam-arm64/PKGBUILD)

## GitHub Releases 自动更新

GitHub Actions 每 6 小时检查清单中各项目的最新正式发布，校验 Arch 包的 SHA-256、名称、版本和架构，再用本仓库的密钥签名并更新对应架构的软件源。完整发布的现有版本会跳过。如需立即检查，可手动运行 **Build and Release Pacman Repo** 并勾选 `github_releases_only`。其他直接在 GitHub Releases 提供 Arch 包的项目，在来源清单中登记仓库、目标架构和包名即可。 [来源清单](pkgs/github-releases.json) · [导入工作流](https://github.com/shaklow/my-arch-repo/actions/workflows/build.yml)

## Arch Erhai 归档包与 UniXNU

旧 UKI/rEFInd 发布分支已归档。现有签名设备包、Linux 7.2.15 内核和独立 Mesa 测试源仍可供已有安装使用。手动运行 **Build and Release Pacman Repo** 并勾选 `erhai_only` 可从已验证的旧构建归档恢复包。 [归档源码](https://github.com/shaklow/arch-erhai/tree/archive-uki-refind)

Arch Erhai 的当前安装方案为 UniXNU 三系统。所需的内核和启动工具可从 Arch Erhai 的 ARM64 测试归档获取，通过实机验收后再进入滚动软件源。 [UniXNU 安装指南](https://github.com/shaklow/arch-erhai/blob/codex/arch-erhai-unixnu/docs/unixnu.md) · [ARM64 测试归档](https://github.com/shaklow/arch-erhai/actions/runs/48056114081/artifacts/16166191165)

初始版本的源码与构建记录见 [设备包构建](https://github.com/shaklow/arch-erhai/actions/runs/46530016073)、
[内核打包](https://github.com/shaklow/arch-erhai/actions/runs/46395287504)、
[内核源码](https://github.com/shaklow/linux-erhai/tree/erhai/arch-7.2.15) 和
[Mesa 构建](https://github.com/shaklow/arch-erhai/actions/runs/46416426562)。
