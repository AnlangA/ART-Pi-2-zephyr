# ART-Pi2 Zephyr Project

面向睿赛德 ART-Pi2（STM32H7R7）的可复现 Zephyr 工程。当前基线固定为
**Zephyr v4.4.1 + Zephyr SDK 1.0.1**，项目结构参考 Zephyr 官方
`example-application`，直接使用 Zephyr 上游的 `art_pi2` 板级支持。

## 当前示例

- UART4 控制台输出版本与运行状态，参数为 115200 8N1；
- 红色 LED 作为上电/运行状态指示；
- 蓝色 LED 作为心跳灯；
- USER 按键在慢闪、快闪、暂停三种模式之间切换；
- GPIO ISR 只投递延迟工作，消抖和状态切换在线程上下文执行；
- 与硬件无关的状态机由 Ztest 在 `native_sim` 上测试。

## 工程结构

```text
ART-Pi-2-zephyr/
├── app/                    # 固件入口、Kconfig、板级应用覆盖
├── include/art_pi2/        # 公共接口
├── lib/app_state/          # 可复用、可测试的业务逻辑
├── tests/app_state/        # native_sim 单元测试
├── zephyr/module.yml       # Zephyr 模块声明
├── docs/architecture.md    # 架构决策和支持边界
├── docs/hardware.md        # 官方资料交叉核对与引脚基线
├── west.yml                # 固定 Zephyr 4.4.1 的 manifest
└── .github/workflows/      # ART-Pi2 构建和 Ztest CI
```

这个仓库采用 Zephyr 的 T2 workspace topology：它同时是 west manifest
仓库、应用仓库和 Zephyr module。板卡已有上游支持，因此没有复制整套
board 定义；以后仅在确有项目硬件差异时增加 `app/boards/art_pi2.overlay`。

## 初始化开发环境

先按 Zephyr 4.4 官方 Getting Started Guide 安装主机依赖和 SDK。本机已安装：

```text
Python environment: /home/a/workspace/zephyr-project/venv
Zephyr SDK:         /home/a/zephyr-sdk-1.0.1
```

Ubuntu/Debian 主机还应安装 Devicetree Compiler，避免 CMake 的 DTC 缺失提示：

```bash
sudo apt install device-tree-compiler
```

从本地仓库创建干净 workspace：

```bash
source /home/a/workspace/zephyr-project/venv/bin/activate
mkdir art-pi2-workspace
cd art-pi2-workspace
git clone <this-repository> art-pi-2-zephyr
west init -l art-pi-2-zephyr
west update
west zephyr-export
west packages pip --install
```

若从远端直接初始化，可用：

```bash
source /home/a/workspace/zephyr-project/venv/bin/activate
west init -m <repository-url> --mr <revision> art-pi2-workspace
cd art-pi2-workspace
west update
```

## 构建、烧录与调试

在 workspace 根目录运行：

```bash
source /home/a/workspace/zephyr-project/venv/bin/activate
export ZEPHYR_SDK_INSTALL_DIR=/home/a/zephyr-sdk-1.0.1
west build -p always -b art_pi2 art-pi-2-zephyr/app
west flash
```

构建调试配置：

```bash
west build -p always -b art_pi2 art-pi-2-zephyr/app -- \
  -DEXTRA_CONF_FILE=debug.conf
```

`west flash` 默认使用 STM32CubeProgrammer；调试可使用板载 ST-Link 和 pyOCD：

```bash
west debug -r pyocd
```

SDK 1.0.1 实测默认配置占用 31,500 B（48.07%）Flash、8,128 B RAM；
`debug.conf` 占用 42,808 B（65.32%）Flash、8,320 B RAM。


## 测试

```bash
west twister -T art-pi-2-zephyr/tests --integration --inline-logs
west twister -T art-pi-2-zephyr/app --integration --inline-logs
```

第一条在 `native_sim/native/64` 运行状态机单元测试；第二条为 `art_pi2`
执行完整固件的构建回归。合入外设支持前，还应在实板上增加 smoke test。

## 已验证与未声明支持的硬件

上游 `art_pi2` 已描述 UART4、红/蓝 LED、USER 按键、GPIO、watchdog 和 RNG，
当前链接区使用片内 64 KiB Flash 和 456 KiB RAM，CPU 默认运行在 250 MHz。
ART-Pi2 硬件还包含 32 MiB HyperRAM、64 MiB HyperFlash、TF 卡、Wi-Fi/蓝牙、
USB OTG 和 RGB 显示接口，但这些功能尚未包含在本项目的已验证基线中。
尤其是 HyperFlash/XIP，需要专用驱动、启动链、链接布局和烧录恢复流程的完整验证，
不能只靠 devicetree overlay 宣称可用。

底板没有板载 Ethernet PHY/RJ45；使用以太网需要外接 PHY/扩展板和新的
devicetree/驱动验证。官方 core 原理图为 V1.0，base 原理图文件仍标为
V1.0 preview，扩展外设前应先核对手中实物版本。

详细引脚、资料矛盾和功能边界见 [docs/hardware.md](docs/hardware.md)。

## 临时官方参考 BSP

RT-Thread Studio 官方 ART-Pi2 BSP 已临时下载到：

```text
.tmp/vendor-art-pi2-bsp
```

当前参考提交为 `4e85d5c8d622f27e1028b875c4551913ed18465c`。该目录约 1.3 GiB，
仅用于核对原理图、引脚和外设初始化，已由 `.gitignore` 排除，工程构建不依赖它。

## 官方资料

- [Zephyr v4.4.1 修复版发布信息](https://github.com/zephyrproject-rtos/zephyr/releases/tag/v4.4.1)
- [Zephyr 4.4 应用开发](https://docs.zephyrproject.org/4.4.0/develop/application/)
- [Zephyr 官方 example-application v4.4.0](https://github.com/zephyrproject-rtos/example-application/tree/v4.4.0)
- [Zephyr ART-Pi2 板卡文档](https://docs.zephyrproject.org/4.4.0/boards/ruiside/art_pi2/doc/index.html)
- [Zephyr Board Porting Guide](https://docs.zephyrproject.org/4.4.0/hardware/porting/board_porting.html)
- [ART-Pi2 RT-Thread Studio BSP](https://github.com/RT-Thread-Studio/sdk-bsp-stm32h7r-realthread-artpi2)

## License

Apache-2.0，见 [LICENSE](LICENSE)。
