/*
 * SPDX-License-Identifier: Apache-2.0
 */

#include <art_pi2/settings_emmc.h>

#include <zephyr/app_version.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/sys/util.h>

#include <stm32_ll_system.h>

LOG_MODULE_REGISTER(art_pi2_setting_subsystem, CONFIG_LOG_DEFAULT_LEVEL);

/* The RAM-load boot flow copies this image from external NOR into external
 * PSRAM before jumping to it. Linking anywhere else is a configuration error.
 */
BUILD_ASSERT(DT_REG_ADDR(DT_CHOSEN(zephyr_sram)) == 0x90000000,
	     "The sample must be linked into ART-Pi2 external PSRAM");

int main(void)
{
	int ret;

	/* Keep the H7RS debug domain reachable while Zephyr is in WFI. */
	LL_DBGMCU_EnableDebugClock();
	LL_DBGMCU_EnableDBGSleepMode();

	LOG_INF("ART-Pi2 setting_subsystem sample %s", APP_VERSION_EXTENDED_STRING);

	ret = art_pi2_settings_emmc_demo_init();
	if (ret < 0) {
		LOG_ERR("eMMC Settings example failed (%d)", ret);
		return ret;
	}

	LOG_INF("eMMC Settings example passed");
	return 0;
}
