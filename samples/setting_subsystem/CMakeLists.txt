# SPDX-License-Identifier: Apache-2.0

cmake_minimum_required(VERSION 3.20.0)

# The ART-Pi2 external-memory programming algorithm is supplied by the board
# vendor BSP.  When it is present in the documented reference location, pass
# its absolute path to STM32CubeProgrammer so a sysbuild flash operation can
# program both the internal MCUboot image and the external application image.
set(ART_PI2_EXTLOADER
    "${CMAKE_CURRENT_LIST_DIR}/../../.tmp/vendor-art-pi2-bsp/tools/download_algorithm/stldr/ART-Pi2_ST_winbond_64MB.stldr")

macro(app_set_runner_args)
  if(EXISTS "${ART_PI2_EXTLOADER}")
    board_runner_args(stm32cubeprogrammer
                      "--extload=${ART_PI2_EXTLOADER}"
                      "--download-address=0x70000000")
  endif()
endmacro()

find_package(Zephyr REQUIRED HINTS $ENV{ZEPHYR_BASE})
project(art_pi2_setting_subsystem LANGUAGES C)

if(CONFIG_MCUBOOT_GENERATE_UNSIGNED_IMAGE OR
   NOT CONFIG_MCUBOOT_SIGNATURE_KEY_FILE STREQUAL "$ENV{ART_PI2_SIGNING_KEY_FILE}")
  message(FATAL_ERROR
    "Application signing is not using the private key validated by sysbuild")
endif()

# This sample deliberately does not pull in the MCUmgr image-management stack,
# so the upstream RAM_LOAD_WITH_REVERT img_mgmt backport maintained alongside
# the main application does not apply here.  MCUboot itself still performs the
# RAM load and revert from the sysbuild-produced MCUboot image.

target_sources(app PRIVATE
  src/main.c
  src/settings_emmc.c
)
