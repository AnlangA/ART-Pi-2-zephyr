# Board-specific application overrides

The upstream Zephyr `art_pi2` board definition already owns fixed hardware
facts such as UART4, LEDs, the user button, clocks, and pin control. Add an
`art_pi2.conf` or `art_pi2.overlay` here only when this application needs a
board-specific software policy or a genuine hardware variant. The current
overlay adds the board-fitted XSPI1 PSRAM and XSPI2 NOR, because those devices
are not yet described by the upstream board DTS. It also selects the upstream
UART4/ST-Link console as `zephyr,uart-mcumgr` and reserves the MCUboot RAM-load
boot-information record at the top of internal AXI SRAM.

Do not duplicate upstream pin assignments in application code.
