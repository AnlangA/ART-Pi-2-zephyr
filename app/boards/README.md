# Board-specific application overrides

The upstream Zephyr `art_pi2` board definition already owns fixed hardware
facts such as UART4, LEDs, the user button, clocks, and pin control. Add an
`art_pi2.conf` or `art_pi2.overlay` here only when this application needs a
board-specific software policy or a genuine hardware variant.

Do not duplicate upstream pin assignments in application code.
