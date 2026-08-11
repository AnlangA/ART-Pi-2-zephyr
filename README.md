# ART-Pi2 Zephyr Project

面向睿赛德 ART-Pi2（STM32H7R7）的可复现 Zephyr 工程。当前基线固定为
**Zephyr v4.4.1 + Zephyr SDK 1.0.1**，项目结构参考 Zephyr 官方
`example-application`，并以仓库内的 `art_pi2_extmem` board 描述完整硬件。

## 当前示例

- UART4 控制台输出版本与运行状态，参数为 115200 8N1；
- 红色 LED 作为上电/运行状态指示；
- 蓝色 LED 作为心跳灯；
- USER 按键在慢闪、快闪、暂停三种模式之间切换；
- GPIO ISR 只投递延迟工作，消抖和状态切换在线程上下文执行；
- MCUboot 从外部 64 MiB NOR 读取应用镜像，复制到 32 MiB PSRAM 后执行；
- MCUboot 内置 ECDSA P-256 公钥，只接受由配对私钥签名的应用镜像；
- UART4 日志口同时承载 SMP over console，可在线更新、试启动、回滚和确认；
- 与硬件无关的状态机由 Ztest 在 `native_sim` 上测试。

`samples/setting_subsystem/` 是独立的应用镜像，单独演示 eMMC 上 Settings FILE
后端的单值及多值 handler 持久化；它与主 `app/` 共享同一 board 和签名链路，可
独立构建烧录。

## 工程结构

```text
ART-Pi-2-zephyr/
├── app/                    # 固件入口、Kconfig 和 sysbuild 配置
│   └── cmake/              # 在构建目录应用 Zephyr 官方回移
├── samples/setting_subsystem/ # 独立的 eMMC Settings 持久化示例镜像
├── boards/ruiside/         # 自定义 board，包括 eMMC FAT 挂载和 SDMMC 配置
├── include/art_pi2/        # 公共接口
├── lib/app_state/          # 可复用、可测试的业务逻辑
├── keys/                   # 可分发的固件签名公钥（不含私钥）
├── tests/app_state/        # native_sim 单元测试
├── tests/host/             # 串口烧录主机工具单元测试
├── tools/firmware_signing.py # 签名密钥生成与配对校验
├── tools/serial_flash.py   # MCUmgr 完整升级流程封装
├── tools/requirements-serial-dfu.txt # 固定、未修改的主机端依赖
├── patches/zephyr/         # Zephyr 官方提交的逐字回移补丁
├── zephyr/module.yml       # Zephyr 模块声明
├── west.yml                # 固定 Zephyr 4.4.1 的 manifest
└── .github/workflows/      # ART-Pi2 构建和 Ztest CI
```

这个仓库采用 Zephyr 的 T2 workspace topology：它同时是 west manifest
仓库、应用仓库和 Zephyr module。`zephyr/module.yml` 通过 `board_root`
发布 Hardware Model v2 自定义 board，因此 sysbuild 的应用与 MCUboot 使用同一份
完整硬件定义，不依赖应用目录中的 board overlay。board 名称使用唯一的
`art_pi2_extmem`，避免与 Zephyr 上游的 `art_pi2` 冲突。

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

### 固件签名密钥

工程固定使用 ECDSA P-256。受信公钥位于
`keys/firmware-signing-public.pem`，会同时用于 MCUboot 信任根和串口工具预检；
配对私钥不得提交到 Git，应由发布负责人通过受限目录、密钥管理系统或 CI secret
提供。私钥必须是权限为 `0600` 的未加密 PKCS#8 PEM 文件，因为构建过程不能交互式
输入口令。

当前受信公钥的配对私钥应通过安全渠道恢复到本机，例如
`.keys/firmware-signing.pem`（该目录已被 Git 忽略），然后导出绝对路径：

```bash
export ART_PI2_SIGNING_KEY_FILE="$(realpath art-pi-2-zephyr/.keys/firmware-signing.pem)"
```

配置阶段会 fail closed：缺少私钥、路径不是绝对路径、权限过宽、曲线不是 P-256，
或私钥与仓库公钥不配对时，构建都会立即失败。只有在建立或轮换信任根时才生成新
密钥；下面的操作会改变所有设备的信任根，替换公钥后必须用物理烧录方式更新
MCUboot，旧私钥签名的后续升级将不再被接受：

```bash
art-pi-2-zephyr/tools/firmware_signing.py generate \
  --private-key /secure/art-pi2-firmware-signing.pem \
  --public-key /tmp/art-pi2-firmware-signing-public.pem
install -m 0644 /tmp/art-pi2-firmware-signing-public.pem \
  art-pi-2-zephyr/keys/firmware-signing-public.pem
export ART_PI2_SIGNING_KEY_FILE=/secure/art-pi2-firmware-signing.pem
```

在 workspace 根目录运行：

```bash
source /home/a/workspace/zephyr-project/venv/bin/activate
export ZEPHYR_SDK_INSTALL_DIR=/home/a/zephyr-sdk-1.0.1
test -n "$ART_PI2_SIGNING_KEY_FILE"
west build -p always -b art_pi2_extmem art-pi-2-zephyr/app --sysbuild
west flash
```

构建调试配置：

```bash
west build -p always -b art_pi2_extmem art-pi-2-zephyr/app --sysbuild -- \
  -Dapp_EXTRA_CONF_FILE=debug.conf
```

### 板载 eMMC Settings 示例

`samples/setting_subsystem/` 是与主 `app/` 并列的独立应用镜像，演示 Settings
FILE 后端在板载 eMMC 上的持久化。它使用以下存储链路：

```text
Settings handler -> FILE backend -> FATFS -> disk_access -> SDMMC1 -> 板载 eMMC
```

FAT 卷挂载到 `/EMMC:`，Settings 文件为 `/EMMC:/settings/run`。示例通过
`settings_register()` 注册两个动态 handler：

- `demo/single` 只绑定 `value` 一个 `uint32_t` 数据；
- `demo/multi` 同时绑定 `interval_ms`、`enabled` 和 `label` 三个数据。

启动时先挂载 eMMC，再初始化 Settings 子系统、注册 handler 并调用
`settings_load()`；随后修改数值并调用 `settings_save()`。日志中的 `RESTORED` 是本次
启动恢复的值，`SAVED` 是留给下次启动验证的值。普通构建没有编入 mkfs，挂载失败时
只报错，绝不会自动格式化已有数据。

只有确认允许清空整颗板载 eMMC 时，才可在 sample 目录执行一次首次置备构建：

```bash
west build -p always -b art_pi2_extmem art-pi-2-zephyr/samples/setting_subsystem --sysbuild -- \
  -Dsetting_subsystem_EXTRA_CONF_FILE=format-emmc.conf
west flash
```

上述镜像会在 FAT 卷无法挂载时格式化整颗 eMMC，原有数据不可恢复。置备成功后应
立即重新执行普通构建和 `west flash`，恢复为不带格式化能力的安全镜像。

普通构建（不带格式化能力）为：

```bash
west build -p always -b art_pi2_extmem art-pi-2-zephyr/samples/setting_subsystem --sysbuild
```

Zephyr 4.4.1 的 STM32 SDMMC 驱动在切换 eMMC 宽总线之后才启用 hardware flow
control；ART-Pi2 上切换前的 EXT_CSD 读取可能发生 RX FIFO overrun。因此 board
DTS 保留实际的 8-bit 引脚定义，但暂时配置为可靠的 1-bit 模式，并为后续块传输
启用 hardware flow control。Settings 数据量很小，这不会影响示例语义；升级
Zephyr 驱动后可重新验证并移除该板级限制。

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
业务健康检查。`--no-reset` 只上传、校验并设置 pending。`--list` 只读以 JSON
输出当前 MCUboot 镜像状态（结构对齐 `mcumgr-client list`：顶层 `images` 数组
与 `splitStatus`，每个槽包含 `image`/`slot`/`version`/`hash`/`bootable`/`pending`/
`confirmed`/`active`/`permanent`）；若同时提供 `--image`，命中的槽额外加
`matchesLocalImage: true`，顶层也加上 `localImageHash` 以便外部脚本对比。它
不上传、不设状态、不复位，与 `--confirm-running`/`--confirm-after-boot`/
`--no-reset` 互斥，适合在升级前后快速核对当前运行槽。

主机预检会完整解析 MCUboot header、protected/regular TLV，核对 SHA-256、key-hash
和唯一的 ECDSA P-256 签名，并拒绝未签名、错误密钥签名、签名损坏以及任何 TLV 后
仍有数据的文件；这些检查全部发生在连接设备和写入 flash 之前。默认信任仓库中的
公钥，也可用 `--public-key` 显式指定同一受信公钥。因此
`zephyr.signed.confirmed.bin`、`--pad`、`--test` 或 `--confirm` 产物即使改名也不能
通过串口升级；它们包含槽 trailer，会破坏 test-boot 回滚语义。运行中的应用会对
整次上传做 SHA-256 并为 0x30-byte trailer 预留空间；复位后 MCUboot 会独立验证
SHA-256 和 ECDSA 签名，只有验签成功才会复制和执行。工具在上传后、复位后和确认后
三次核对本地 TLV 哈希。默认每请求超时为 90 秒，首次上传超时同样为 90 秒；外部
NOR 的 sector 擦除本身可能耗时数十秒，大镜像或在 `0xff` 填充段连续擦除时仍可
显式增大 `--request-timeout` 与 `--first-upload-timeout`。

升级前必须满足：唯一 active 槽已经 confirmed，且没有另一 pending/permanent 槽。
如果正在试运行，新一次上传会被拒绝，避免覆盖唯一回滚镜像。上传请求始终使用
标准 SMP `image=0`，由 Zephyr 自动选择非活动物理槽；脚本预测的 slot 号只用于
状态和哈希核对。正常上传采用渐进擦除，不提供高风险的 1 MiB 整槽 erase 快捷项。

运行态地址检查可使用板载 ST-Link 和 STM32CubeProgrammer 的 hot-plug 模式：

```bash
STM32_Programmer_CLI -c port=SWD mode=HOTPLUG \
  -halt -coreReg PC MSP PSP -run
```

SDK 1.0.1 的全新 sysbuild 实测结果为：启用验签的 MCUboot 使用 39,064 B 片内
Flash；主应用 signed binary 链接到 `0x90000000`，总 RAM 占用约 56 KB/32 MiB。
（拆分前含 eMMC Settings 示例的主应用镜像为 132,947 B；该示例现为独立
`samples/setting_subsystem` 镜像。）

### 外存启动链

```text
片内 Flash 0x08000000  MCUboot（启动并初始化 XSPI1/XSPI2）
          │
          ├─读取 外部 NOR 0x70000000 的 image-0
          ├─校验 MCUboot 镜像头、SHA-256 和 ECDSA P-256 签名
          └─复制到 PSRAM 0x90000000 并跳转
```

外部 NOR 使用 Zephyr 的 STM32 XSPI NOR 驱动，并保持在兼容 SFDP 的 JEDEC
SPI/STR 模式；PSRAM 使用 Zephyr 的 STM32 XSPI PSRAM 驱动和 x16 DTR
memory-mapped 模式。应用关闭 XSPI1 memory-controller 驱动以保持正在执行的 PSRAM
映射，但启用 XSPI2 flash 驱动以便 MCUmgr 写入升级分区。MCUboot 在每次启动时用
内置公钥验证 ECDSA P-256 签名，未签名或由其他密钥签名的镜像不会执行。

这里的“签名启动”不等同于芯片级安全启动：UART MCUmgr 本身仍未认证、未加密，
绕过本项目主机工具的客户端仍可写坏非活动槽、触发 reset 或造成拒绝服务，但无法
让 MCUboot 执行未受信代码；拥有 SWD/STM32CubeProgrammer 物理访问权的人仍可替换
MCUboot。产品化还必须限制/认证管理口，并按威胁模型配置 STM32 的调试锁定、读出
保护或硬件信任根。私钥泄露时必须轮换密钥并重新物理部署 MCUboot。


## 测试

```bash
west twister -T art-pi-2-zephyr/tests --integration --inline-logs \
  -O art-pi-2-zephyr/twister-out-tests
west twister -T art-pi-2-zephyr/app --integration --inline-logs \
  -O art-pi-2-zephyr/twister-out-app
west twister -T art-pi-2-zephyr/samples/setting_subsystem --integration --inline-logs \
  -O art-pi-2-zephyr/twister-out-settings-emmc
python -m unittest discover -s art-pi-2-zephyr/tests/host -v
```

第一条在 `native_sim/native/64` 运行状态机单元测试；第二条为 `art_pi2_extmem`
执行主固件的构建回归；第三条执行独立 eMMC Settings 示例镜像的构建回归（含
破坏性格式化配置变体）；第四条验证密钥生成/配对、签名预检、危险状态门禁、标准
image 编号、哈希链和确认流程。外存启动链
和串口升级还应在更改 XSPI 时序、分区、MCUboot 或 UART4 配置后重复实板 smoke test。

## 已验证与未声明支持的硬件

自定义 `art_pi2_extmem` board 完整描述 UART4、红/蓝 LED、USER 按键、GPIO、
watchdog、RNG、32 MiB APS256XXN PSRAM、64 MiB W35T51NWTBIE NOR，以及通过
SDMMC1 8-bit 总线连接的 4 GiB Toshiba THGBMTG5D1LBAIL 板载 eMMC。eMMC 以
`EMMC` 磁盘名注册；当前 Settings 示例选择 FATFS 并显式挂载，普通构建不自动
格式化。
应用通过 MCUboot RAM-load 实现“镜像存放在外部 Flash、代码运行在外部 RAM”。
该启动链已在 STM32H7RS Rev B 实板上核验：`west flash` 分别把 MCUboot 写入
`0x08000000`、把签名格式镜像写入 `0x70000000`；运行态调试器读到
`PC=0x9000640C`、`MSP=0x900115C0`、`PSP=0x90011720`，并在
`0x90000000` 读到 load address 为 `0x90000000` 的 MCUboot 镜像头。板载 eMMC
实测为 7,471,104 个 512-byte sector（3,648 MiB）；首次置备、FAT 文件写入以及
跨硬复位恢复单值和三个多值均已通过。当前实板验证使用上节说明的 1-bit 板级配置；
可拔插 TF 卡、Wi-Fi/蓝牙、USB OTG 和 RGB 显示接口仍不在当前支持范围内。

底板没有板载 Ethernet PHY/RJ45；使用以太网需要外接 PHY/扩展板和新的
devicetree/驱动验证。官方 core 原理图为 V1.0，base 原理图文件仍标为
V1.0 preview，扩展外设前应先核对手中实物版本。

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
