# AGENTS.md

本文件适用于整个仓库。若子目录以后增加更具体的 `AGENTS.md`，以离目标文件最近的说明为准。

## 项目概览

这是睿赛德 ART-Pi2（STM32H7R7）的 Zephyr 固件工程，同时也是 west manifest 仓库、应用仓库和 Zephyr module。基线固定为 Zephyr v4.4.1 与 Zephyr SDK 1.0.1。

固件由片内 Flash 中的 MCUboot 启动。应用镜像保存在 64 MiB 外部 NOR 的双槽中，由 MCUboot 复制到 32 MiB PSRAM 的 `0x90000000` 后执行。UART4 同时承担 115200 8N1 日志和标准 SMP over console 固件升级。

## 文件布局

- `app/`：固件入口、应用 Kconfig 及 sysbuild/MCUboot 配置。
- `app/src/`：硬件集成与运行时逻辑；`main.c` 负责 GPIO/工作队列，`serial_dfu.c` 负责 MCUmgr 回调。
- `boards/ruiside/art_pi2_extmem/`：Hardware Model v2 自定义 board，完整描述板载硬件、外存、分区和 runner。
- `include/art_pi2/`：项目公共 C 接口。
- `lib/`：可复用的 Zephyr module 代码；与硬件无关的状态机位于 `lib/app_state/`。
- `tests/app_state/`：在 `native_sim/native/64` 上运行的 Ztest。
- `tests/host/`：串口升级工具的 Python `unittest`。
- `tools/serial_flash.py`：MCUboot UART 升级、校验和确认工具。
- `patches/zephyr/`：构建时应用到临时副本的精确上游回移补丁。
- `zephyr/module.yml`、根目录 `CMakeLists.txt`/`Kconfig`：Zephyr module 入口。
- `west.yml`：固定 Zephyr 版本和最小模块集合。
- `.github/workflows/build.yml`：CI 的固件构建和测试基线。

`build/`、`build-*`、`twister-out*`、`.cache/`、`__pycache__/` 和 `.tmp/` 都是本地产物或参考资料，不是项目源码。不要编辑或提交它们。`.tmp/vendor-art-pi2-bsp` 只用于资料核对以及提供 STM32CubeProgrammer external loader；正常编译不依赖其中源码。

## 开发环境

在仓库根目录执行命令。当前工作区的环境可这样启用：

```bash
source ../venv/bin/activate
```

虚拟环境位置可能因机器而异；优先使用调用者已经配置的 Python 环境，并确保 SDK 版本为 1.0.1。新工作区按 `README.md` 执行 `west init`、`west update`、`west zephyr-export` 和依赖安装。

依赖版本和模块范围由 `west.yml` 管理。不要直接修改 west 管理的 Zephyr checkout，也不要把上游 Zephyr 源码复制进本仓库。

## 构建和测试

完整固件使用 sysbuild 构建 MCUboot 和应用：

```bash
west build -p always -b art_pi2_extmem app --sysbuild
```

调试配置：

```bash
west build -p always -b art_pi2_extmem app --sysbuild -- \
  -Dapp_EXTRA_CONF_FILE=debug.conf
```

按改动范围运行最小相关验证；提交前尽量运行全部三组：

```bash
west twister -T tests --integration --inline-logs
west twister -T app --integration --inline-logs
python -m unittest discover -s tests/host -v
```

- 修改 `lib/app_state/` 或其接口：至少运行 `tests/app_state` Ztest。
- 修改 `tools/serial_flash.py`：运行主机 Python 测试。
- 修改 `app/`、Kconfig、devicetree、CMake、sysbuild 或补丁：运行 ART-Pi2 构建回归。
- 修改 XSPI、分区、MCUboot、retention 或 UART4：除自动测试外还需要实板 smoke test；无法接触硬件时明确报告未验证项。

只在用户明确要求且目标板、串口和镜像都已确认时执行 `west flash` 或 `tools/serial_flash.py`。这些命令会改变设备状态，普通验证不得擅自烧录、复位或确认镜像。

## 签名、烧录与升级速查

**签名**：构建期由 sysbuild + imgtool 自动完成（ECDSA P-256，无需手动调）。私钥经绝对路径环境变量提供，不入库：

```bash
export ART_PI2_SIGNING_KEY_FILE="$(realpath .keys/firmware-signing.pem)"
```

`app/sysbuild.cmake` 在配置阶段 fail-closed：缺私钥、非绝对路径、权限过宽、曲线不符或与 `keys/firmware-signing-public.pem` 不配对即 `FATAL_ERROR`，并强制 `CONFIG_MCUBOOT_GENERATE_UNSIGNED_IMAGE=FALSE`。发布产物只能是 `build/app/zephyr/zephyr.signed.bin`；轮换信任根用 `tools/firmware_signing.py generate`，替换公钥后必须物理重烧 MCUboot。

**首次烧录**（`west flash`，经 ST-Link SWD 把 MCUboot 写片内 Flash `0x08000000`、应用镜像写外部 NOR `0x70000000`）：

```bash
west flash
```

外部 NOR 依赖 `.tmp/vendor-art-pi2-bsp` 中的 `ART-Pi2_ST_win_winbond_64MB.stldr` external loader，由工程自动传给 STM32CubeProgrammer。之后串口升级不再需要 external loader。

**串口升级**（UART4 SMP over console，`/dev/ttyACM0` 115200 8N1；先关闭串口终端独占设备，递增 `app/VERSION`）：

```bash
python -m pip install -r tools/requirements-serial-dfu.txt   # 首次
tools/serial_flash.py --device /dev/ttyACM0                   # 上传+校验+试启动+复位
# 健康检查通过后独立确认（不重传、不复位）
tools/serial_flash.py --device /dev/ttyACM0 \
  --image build/app/zephyr/zephyr.signed.bin --confirm-running
```

主机预检在连设备前完整解析 MCUboot header/TLV，核对 SHA-256、key-hash、ECDSA P-256 签名；上传/复位/确认三次核对 TLV 哈希。`--confirm-after-boot` 仅证明哈希启动 + SMP 响应，不等于业务健康。其他选项：`--no-reset`（仅设 pending）、`--request-timeout` 和 `--first-upload-timeout`（均默认 90 s，外部 NOR 擦除或大镜像校验超时时增大）。

## 代码约定

- 新增源码、配置和脚本保留 Apache-2.0 SPDX 头，格式与同目录文件一致。
- C 代码遵循 Zephyr 风格：tab 缩进、Zephyr API/类型、编译期 devicetree 检查，公共符号使用 `art_pi2_` 前缀。
- ISR 中只做必要工作；消抖、状态切换、日志和其他可能阻塞的操作放在线程或工作队列上下文。
- 可脱离硬件测试的逻辑放入 `lib/`，公共声明放入 `include/art_pi2/`，并补充 `native_sim` Ztest；板级集成留在 `app/src/`。
- 用户可调策略进入 `app/Kconfig`/配置文件，不要散落魔法常量。固定硬件事实放入自定义 board DTS。
- Python 使用类型标注、`pathlib`、明确异常和标准库 `unittest`；安全检查失败必须 fail closed，不能静默降级。
- 修改行为、命令、硬件支持范围或安全假设时同步更新 `README.md` 和就近注释。

## 必须保持的工程约束

- `boards/ruiside/art_pi2_extmem/` 是本工程唯一板级硬件事实来源；不要恢复 `app/boards/*.overlay`，也不要直接修改 west 管理的上游 `art_pi2`。
- 应用必须链接并加载到 PSRAM `0x90000000`。外部 NOR 映射基址为 `0x70000000`，当前布局为两个 1 MiB 镜像槽加 4 MiB storage（slot1 后至 storage 之间保留未分配空间）；改变地址或大小时同步核对自定义 board DTS、MCUboot overlay、升级工具和文档。
- MCUboot 初始化 XSPI1/PSRAM；应用从 PSRAM 执行时不得重新配置 XSPI1/XSPIM。XSPI2 保持可用以更新非活动 NOR 槽。
- UART4 日志与 MCUmgr 使用标准、非 Raw 的 SMP over console。保持 `CONFIG_UART_MCUMGR` 和 `CONFIG_MCUMGR_TRANSPORT_UART`，不要改用 USART1，也不要在共享日志口启用 Raw UART transport。
- MCUboot 和应用必须使用一致的最大 trailer alignment（当前为 32）。保留双槽、回滚保护、retained boot information 和镜像状态校验语义。
- `app/cmake/zephyr_4_4_ram_load_with_revert_backport.cmake` 只对构建目录中的 Zephyr 文件副本应用 `patches/zephyr/` 中的精确上游补丁。不要手改补丁或校验和；升级到已包含该提交的 Zephyr 后应整体移除回移逻辑。
- 发布或串口升级前递增 `app/VERSION`。上传产物只能是未填充的 `build/app/zephyr/zephyr.signed.bin`，不能使用带 slot trailer 的 confirmed/padded 镜像。
- 保持 `SB_CONFIG_BOOT_SIGNATURE_TYPE_ECDSA_P256=y`、启动时 slot 0 验签和构建 fail-closed。私钥只能通过不受版本控制的绝对路径 `ART_PI2_SIGNING_KEY_FILE` 提供，绝不能提交；`keys/firmware-signing-public.pem` 是当前信任根，变更它必须同步轮换私钥并物理更新 MCUboot。镜像签名不等同于芯片级安全启动，也不替代管理口认证、调试锁定或读出保护。

## 修改流程

1. 先阅读目标文件、同目录构建配置和相关测试，并检查 `git status`，保留调用者已有改动。
2. 做范围最小的源码修改，不整理、覆盖或删除无关文件和本地构建产物。
3. 为行为变化补充测试，运行上面的相关验证并记录无法运行的硬件测试。
4. 最后再次检查 diff，确认没有生成文件、密钥、设备路径、个人环境路径或厂商 BSP 内容进入提交。
