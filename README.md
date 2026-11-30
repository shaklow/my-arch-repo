# myarchrepo (`shaklow/my-arch-repo`)

基于 GitHub Actions 与 GitHub Releases 构建的多架构（`x86_64` + `aarch64`）个人 `pacman` 软件包仓库，自动根据客户端设备架构匹配对应的 Release（`packages-$arch`）。

## 已收录软件包

- `arm-compiler-for-embedded` (`6.24`): Arm Compiler for Embedded (`armclang`)，支持 `x86_64` 与 `aarch64`（Arch Linux / Arch Linux ARM）。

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

## 新增或更新软件包

1. 在 `pkgs/<pkg-name>/` 下放置 `PKGBUILD`（以及 `.SRCINFO`、`.install` 等文件）。
2. 推送到 `main` 分支后，GitHub Actions 会自动检测当前架构是否受支持、增量构建未发布版本的包、使用 GPG 签名并更新 `packages-x86_64` / `packages-aarch64` Release。
3. 如需强制全量重编，可在 GitHub Actions 页面手动触发工作流并勾选 `force_rebuild`。
