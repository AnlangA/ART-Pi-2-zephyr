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
- MCUboot 从外部 64 MiB NOR 读取应用镜像，复制到 32 MiB PSRAM 后执行；
- UART4 日志口同时承载 SMP over console，可在线更新、试启动、回滚和确认；
- 与硬件无关的状态机由 Ztest 在 `native_sim` 上测试。

## 工程结构

```text
ART-Pi-2-zephyr/
├── app/                    # 固件入口、Kconfig、板级应用覆盖
│   └── cmake/              # 在构建目录应用 Zephyr 官方回移
├── include/art_pi2/        # 公共接口
├── lib/app_state/          # 可复用、可测试的业务逻辑
├── tests/app_state/        # native_sim 单元测试
├── tests/host/             # 串口烧录主机工具单元测试
├── tools/serial_flash.py   # MCUmgr 完整升级流程封装
├── tools/requirements-serial-dfu.txt # 固定、未修改的主机端依赖
├── patches/zephyr/         # Zephyr 官方提交的逐字回移补丁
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
west build -p always -b art_pi2 art-pi-2-zephyr/app --sysbuild
west flash
```

构建调试配置：

```bash
west build -p always -b art_pi2 art-pi-2-zephyr/app --sysbuild -- \
  -Dapp_EXTRA_CONF_FILE=debug.conf
```

`west flash` 按顺序烧录两个镜像：片内 Flash 中的 MCUboot，以及外部 NOR
`0x70000000` 处的应用镜像。外部 NOR 必须使用官方参考 BSP 提供的
`ART-Pi2_ST_winbond_64MB.stldr`；当 `.tmp/vendor-art-pi2-bsp` 存在时，工程会
自动把该 loader 和下载地址传给 STM32CubeProgrammer。

### UART4 日志口串口烧录

升级复用 Zephyr 的 UART4 console，参数为 115200 8N1。板载 ST-Link 已将
UART4 映射为 USB 虚拟串口，因此不需要外接 USB-TTL，也不启用 USART1。
日志文本与 MCUmgr 的 SMP over console 帧可以在同一串口共存。首次使用仍需执行
一次 `west flash`，把包含串口服务的 MCUboot 和应用基线写入板卡；后续应用升级
不再需要 STM32CubeProgrammer external loader。

当前使用标准、非 Raw 的 SMP over console：它用行标记、Base64 和 CRC16 换取
日志共口与丢帧重同步能力。Raw UART 省去 Base64，开销更小、吞吐更高，但 Zephyr
明确要求它所用串口不能同时输出 shell 或日志，因此不适合本板的 UART4 共口方案。
`CONFIG_UART_MCUMGR` 是 UART 接收驱动，`CONFIG_MCUMGR_TRANSPORT_UART` 是
SMP over console 传输层，两者都需要；这并不表示还需要 UART1。

主机端直接使用 Apache-2.0 许可、未修改的
[`intercreate/smpclient`](https://github.com/intercreate/smpclient) 7.3.0（tag 对应
提交 `84e00c212d21498080a31bd3e77a12140a031e4a`）。它原生从普通 console 文本中
分离 SMP initial/continuation 帧，并按设备公布的 384-byte reassembly buffer 自动
计算上传块，不再维护第三方客户端补丁。安装固定依赖：

```bash
python -m pip install -r art-pi-2-zephyr/tools/requirements-serial-dfu.txt
```

烧录时必须关闭串口终端，保证只有升级工具读取 `/dev/ttyACM0`。普通 deferred
日志可以出现在 SMP 帧前后；若 panic/同步输出逐字节插入 Base64 行内，该帧会因
CRC 错误而失败或超时，工具会报错而不会自动重试。排除异常输出后重新执行升级，
不能把这类串扰当作正常工况。

每次发布前先递增 `app/VERSION`；RAM-load MCUboot 选择版本最高的槽，同版本时选择
较低槽号，因此“版本不变仍能反复升级”不是可靠行为。构建后只上传未填充的
`zephyr.signed.bin`。

一条命令完成镜像预检、选择非活动槽、上传、设备端校验、试启动和复位：

```bash
art-pi-2-zephyr/tools/serial_flash.py --device /dev/ttyACM0
```

默认保留 MCUboot 的回滚保护。脚本退出后先做真正的应用健康检查，再使用同一个
本地镜像执行独立确认；该命令只会确认当前 active 且哈希匹配的镜像，不上传、
不擦除，也不复位：

```bash
art-pi-2-zephyr/tools/serial_flash.py --device /dev/ttyACM0 \
  --image build/app/zephyr/zephyr.signed.bin --confirm-running
```

`--confirm-after-boot` 可用于自动化，但它只证明新哈希已启动且 SMP 能响应，不等于
业务健康检查。`--no-reset` 只上传、校验并设置 pending。

主机预检会完整解析 MCUboot header、protected/regular TLV 和 SHA-256 TLV，并拒绝
任何 TLV 后仍有数据的文件。因此 `zephyr.signed.confirmed.bin`、`--pad`、
`--test` 或 `--confirm` 产物即使改名也不能通过串口升级；它们包含槽 trailer，
会破坏 test-boot 回滚语义。设备端还会对整次上传做 SHA-256、为 0x30-byte trailer
预留空间，并在上传后、复位后和确认后三次核对本地 TLV 哈希。默认每请求超时为
30 秒；接近 30 MiB 上限的镜像若在最终整文件校验时超时，可显式增大
`--request-timeout`。

升级前必须满足：唯一 active 槽已经 confirmed，且没有另一 pending/permanent 槽。
如果正在试运行，新一次上传会被拒绝，避免覆盖唯一回滚镜像。上传请求始终使用
标准 SMP `image=0`，由 Zephyr 自动选择非活动物理槽；脚本预测的 slot 号只用于
状态和哈希核对。正常上传采用渐进擦除，不提供高风险的 30 MiB 整槽 erase 快捷项。

运行态地址检查可使用板载 ST-Link 和 STM32CubeProgrammer 的 hot-plug 模式：

```bash
STM32_Programmer_CLI -c port=SWD mode=HOTPLUG \
  -halt -coreReg PC MSP PSP -run
```

SDK 1.0.1 的全新 sysbuild 实测结果为：MCUboot 使用 34,396 B 片内 Flash；应用
signed binary 为 131,840 B，链接到 `0x90000000`，总 RAM 占用
148,928 B/32 MiB。

### 外存启动链

```text
片内 Flash 0x08000000  MCUboot（启动并初始化 XSPI1/XSPI2）
          │
          ├─读取 外部 NOR 0x70000000 的 image-0
          ├─校验 MCUboot 镜像头和 SHA-256
          └─复制到 PSRAM 0x90000000 并跳转
```

外部 NOR 使用 Zephyr 的 STM32 XSPI NOR 驱动，并保持在兼容 SFDP 的 JEDEC
SPI/STR 模式；PSRAM 使用 Zephyr 的 STM32 XSPI PSRAM 驱动和 x16 DTR
memory-mapped 模式。应用关闭 XSPI1 memory-controller 驱动以保持正在执行的 PSRAM
映射，但启用 XSPI2 flash 驱动以便 MCUmgr 写入升级分区。当前开发配置未使用签名
密钥；`zephyr.signed.bin` 只是构建产物名，并没有密码学签名。CRC16 和 SHA-256
只检查偶发损坏，不能认证来源；UART MCUmgr 本身也未认证、未加密。任何能接触
UART4 的人都可以提交任意未签名固件或触发 reset。产品固件必须启用 MCUboot
签名验证，并禁用/限制该管理口或使用认证过的管理通道；镜像签名能阻止任意代码
执行，但不能单独阻止 reset/拒绝服务。


## 测试

```bash
west twister -T art-pi-2-zephyr/tests --integration --inline-logs
west twister -T art-pi-2-zephyr/app --integration --inline-logs
python -m unittest discover -s art-pi-2-zephyr/tests/host -v
```

第一条在 `native_sim/native/64` 运行状态机单元测试；第二条为 `art_pi2`
执行完整固件的构建回归；第三条验证主机端镜像预检、危险状态门禁、标准 image
编号、哈希链和确认流程。外存启动链
和串口升级还应在更改 XSPI 时序、分区、MCUboot 或 UART4 配置后重复实板 smoke test。

## 已验证与未声明支持的硬件

上游 `art_pi2` 已描述 UART4、红/蓝 LED、USER 按键、GPIO、watchdog 和 RNG。
本工程额外启用了 32 MiB APS256XXN PSRAM 和 64 MiB W35T51NWTBIE NOR，
并通过 MCUboot RAM-load 实现“镜像存放在外部 Flash、代码运行在外部 RAM”。
该启动链已在 STM32H7RS Rev B 实板上核验：`west flash` 分别把 MCUboot 写入
`0x08000000`、把签名格式镜像写入 `0x70000000`；运行态调试器读到
`PC=0x9000640C`、`MSP=0x900115C0`、`PSP=0x90011720`，并在
`0x90000000` 读到 load address 为 `0x90000000` 的 MCUboot 镜像头。TF 卡、
Wi-Fi/蓝牙、USB OTG 和 RGB 显示接口仍不在当前支持范围内。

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
用于核对原理图、引脚和外设初始化，已由 `.gitignore` 排除。编译不依赖该目录；
`west flash` 烧录外部 NOR 时依赖其中的 STM32CubeProgrammer external loader。

## 官方资料

- [Zephyr v4.4.1 修复版发布信息](https://github.com/zephyrproject-rtos/zephyr/releases/tag/v4.4.1)
- [Zephyr 4.4 应用开发](https://docs.zephyrproject.org/4.4.0/develop/application/)
- [Zephyr 官方 example-application v4.4.0](https://github.com/zephyrproject-rtos/example-application/tree/v4.4.0)
- [Zephyr ART-Pi2 板卡文档](https://docs.zephyrproject.org/4.4.0/boards/ruiside/art_pi2/doc/index.html)
- [Zephyr SMP transport 说明](https://docs.zephyrproject.org/4.4.0/services/device_mgmt/smp_transport.html)
- [Zephyr RAM-load-with-revert image-management 修复](https://github.com/zephyrproject-rtos/zephyr/commit/9107cd5bbf2d21bcc2c7fa3dad38697c0b515ffb)
- [smpclient serial transport 说明](https://intercreate.github.io/smpclient/latest/transport/serial/)
- [Zephyr Board Porting Guide](https://docs.zephyrproject.org/4.4.0/hardware/porting/board_porting.html)
- [ART-Pi2 RT-Thread Studio BSP](https://github.com/RT-Thread-Studio/sdk-bsp-stm32h7r-realthread-artpi2)

## License

Apache-2.0，见 [LICENSE](LICENSE)。
