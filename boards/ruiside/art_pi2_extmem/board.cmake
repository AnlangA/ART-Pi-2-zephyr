# SPDX-License-Identifier: Apache-2.0

# Keep STM32CubeProgrammer first so it remains the default flash runner.
board_runner_args(stm32cubeprogrammer "--port=swd" "--reset-mode=hw")
board_runner_args(pyocd "--target=stm32h7r7l8hxh")

include(${ZEPHYR_BASE}/boards/common/stm32cubeprogrammer.board.cmake)
include(${ZEPHYR_BASE}/boards/common/pyocd.board.cmake)
