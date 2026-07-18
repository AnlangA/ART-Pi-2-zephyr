# ART-Pi2 hardware baseline

本文只记录能够由 Zephyr 上游板级文件、ST 官方器件资料和 ART-Pi2 官方
RT-Thread Studio BSP/原理图交叉确认的信息。工程实现以 Zephyr v4.4.1 的
devicetree 为准，不直接复制其他 RTOS 的初始化代码。

## Core baseline

| Item | Verified value |
| --- | --- |
| MCU | STM32H7R7L8HxH, Arm Cortex-M7, up to 600 MHz |
| Zephyr board target | `art_pi2/stm32h7r7xx` |
| Zephyr default CPU clock | 250 MHz |
| On-chip build regions | 64 KiB Flash, 456 KiB RAM |
| Board oscillators | HSE 24 MHz, LSE 32.768 kHz |
| External volatile memory | 32 MiB APS256XXN PSRAM (marketed as HyperRAM) |
| External nonvolatile memory | 64 MiB Winbond W35T51NWTBIE Octal NOR (marketed as HyperFlash) |

The MCU contains more SRAM than the default Zephyr RAM region. The table states
the regions exposed by the current upstream `art_pi2` board, not the complete
MCU memory inventory.

## Upstream pin baseline

| Function | MCU pin | Polarity / notes |
| --- | --- | --- |
| UART4 TX | PD1 | ST-Link virtual COM port |
| UART4 RX | PD0 | ST-Link virtual COM port |
| Console | UART4 | 115200 8N1 |
| Red LED (`led0`) | PO1 | Active high |
| Blue LED (`led1`) | PO5 | Active low |
| USER button (`sw0`) | PC13 | Active low |

The application consumes only devicetree aliases (`led0`, `led1`, and `sw0`),
so these pins remain owned by the board description.

## Support boundary

| Hardware area | Current project status |
| --- | --- |
| UART4 console, LEDs, USER button, GPIO | Enabled and build-verified |
| Watchdog and hardware RNG | Described by the upstream board |
| 32 MiB PSRAM | Present on hardware; not enabled by upstream ART-Pi2 DTS |
| 64 MiB Octal NOR / XIP | Present; driver and boot chain not validated |
| microSD / optional eMMC | Not enabled; eMMC population is board-revision/BOM dependent |
| Wi-Fi / Bluetooth | Not enabled; module naming differs across source documents |
| USB OTG, LTDC display, DCMIPP camera | Not enabled |
| Ethernet | MCU has a MAC, but the baseboard has no PHY or RJ45 |

The W35T51NWTBIE command set cannot be assumed to match Zephyr's generic XSPI
NOR setup. External-flash execution needs a verified driver, bootloader and
linker layout, programming flow, and recovery path.

## Source discrepancies

- The RT-Thread BSP metadata mentions a 25 MHz HSE and 480 MHz target in places;
  its CubeMX project, the schematics, and Zephyr agree on a 24 MHz HSE. Zephyr
  deliberately configures 250 MHz, while the RT-Thread CubeMX project uses
  600 MHz.
- An RT-Thread board header has stale UART TX/RX macro labeling. The schematic,
  CubeMX file, and Zephyr agree on PD1 TX and PD0 RX.
- Wireless marketing/BSP files use CYWL6208, AP6212/AP6212A, and CYW43438 names.
  Select a driver only after checking the module fitted to the physical board.
- The core schematic title and main sources identify STM32H7R7L8HxH, while one
  component value inside the schematic says STM32H7S7. Treat that value as a
  drawing error and confirm the fitted package marking before production.
- The core schematic is V1.0; the published baseboard file is still named
  V1.0 preview. Never infer a production BOM solely from the BSP repository.

## Licensing boundary

Project-owned code is Apache-2.0. The temporary BSP contains files under
different software licenses, while its repository root and hardware drawings
do not state a single explicit hardware license. Reference material in `.tmp/`
must therefore not be copied into a release without file-by-file license review.

## Primary sources

- [Zephyr ART-Pi2 board documentation](https://docs.zephyrproject.org/4.4.0/boards/ruiside/art_pi2/doc/index.html)
- [Zephyr v4.4.1 ART-Pi2 devicetree](https://github.com/zephyrproject-rtos/zephyr/blob/v4.4.1/boards/ruiside/art_pi2/art_pi2.dts)
- [ST STM32H7R7 product page](https://www.st.com/en/microcontrollers-microprocessors/stm32h7r7l8.html)
- [ART-Pi2 official RT-Thread Studio BSP](https://github.com/RT-Thread-Studio/sdk-bsp-stm32h7r-realthread-artpi2)
- [Core schematic at the reviewed BSP commit](https://github.com/RT-Thread-Studio/sdk-bsp-stm32h7r-realthread-artpi2/blob/4e85d5c8d622f27e1028b875c4551913ed18465c/documents/board/STM32H7/ART-Pi2_Core_A_SCH_V1.0.pdf)
- [Baseboard schematic at the reviewed BSP commit](https://github.com/RT-Thread-Studio/sdk-bsp-stm32h7r-realthread-artpi2/blob/4e85d5c8d622f27e1028b875c4551913ed18465c/documents/board/STM32H7/ART-Pi2_Base_A_SCH_V1.0_preview.pdf)
