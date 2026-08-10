/*
 * SPDX-License-Identifier: Apache-2.0
 */

#include <art_pi2/app_state.h>
#include <art_pi2/serial_dfu.h>
#include <art_pi2/settings_emmc.h>
#include <errno.h>
#include <stdbool.h>

#include <zephyr/app_version.h>
#include <zephyr/device.h>
#include <zephyr/devicetree.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/sys/util.h>

#include <stm32_ll_system.h>

LOG_MODULE_REGISTER(art_pi2_app, CONFIG_LOG_DEFAULT_LEVEL);

#define HEARTBEAT_LED_NODE DT_ALIAS(led1)
#define STATUS_LED_NODE    DT_ALIAS(led0)
#define USER_BUTTON_NODE   DT_ALIAS(sw0)

BUILD_ASSERT(DT_NODE_HAS_STATUS_OKAY(HEARTBEAT_LED_NODE),
	     "The board must provide an enabled led1 alias");
BUILD_ASSERT(DT_NODE_HAS_STATUS_OKAY(STATUS_LED_NODE),
	     "The board must provide an enabled led0 alias");
BUILD_ASSERT(DT_NODE_HAS_STATUS_OKAY(USER_BUTTON_NODE),
	     "The board must provide an enabled sw0 alias");
BUILD_ASSERT(DT_REG_ADDR(DT_CHOSEN(zephyr_sram)) == 0x90000000,
	     "The application must be linked into ART-Pi2 external PSRAM");

static const struct gpio_dt_spec heartbeat_led = GPIO_DT_SPEC_GET(HEARTBEAT_LED_NODE, gpios);
static const struct gpio_dt_spec status_led = GPIO_DT_SPEC_GET(STATUS_LED_NODE, gpios);
static const struct gpio_dt_spec user_button = GPIO_DT_SPEC_GET(USER_BUTTON_NODE, gpios);

static struct gpio_callback button_callback;
static struct k_work_delayable blink_work;
static struct k_work_delayable button_work;
static struct art_pi2_app_state app_state;
static bool button_was_pressed;

static uint32_t current_interval_ms(void)
{
	return art_pi2_app_state_interval_ms(&app_state, CONFIG_APP_BLINK_SLOW_MS,
					     CONFIG_APP_BLINK_FAST_MS);
}

static void schedule_next_blink(k_timeout_t delay)
{
	if (app_state.mode != ART_PI2_BLINK_PAUSED) {
		(void)k_work_reschedule(&blink_work, delay);
	}
}

static void blink_work_handler(struct k_work *work)
{
	int ret;
	bool led_on;

	ARG_UNUSED(work);

	led_on = art_pi2_app_state_tick(&app_state);
	ret = gpio_pin_set_dt(&heartbeat_led, (int)led_on);
	if (ret < 0) {
		LOG_ERR("Failed to update heartbeat LED (%d)", ret);
		return;
	}

	schedule_next_blink(K_MSEC(current_interval_ms()));
}

static void button_work_handler(struct k_work *work)
{
	int pressed;
	enum art_pi2_blink_mode mode;

	ARG_UNUSED(work);

	pressed = gpio_pin_get_dt(&user_button);
	if (pressed < 0) {
		LOG_ERR("Failed to read user button (%d)", pressed);
		return;
	}

	if ((pressed != 0) && !button_was_pressed) {
		mode = art_pi2_app_state_on_button(&app_state);
		LOG_INF("Heartbeat mode: %s", art_pi2_blink_mode_name(mode));

		if (mode == ART_PI2_BLINK_PAUSED) {
			(void)k_work_cancel_delayable(&blink_work);
			(void)gpio_pin_set_dt(&heartbeat_led, 0);
		} else {
			schedule_next_blink(K_NO_WAIT);
		}
	}

	button_was_pressed = pressed != 0;
}

static void button_isr(const struct device *port, struct gpio_callback *callback,
		       gpio_port_pins_t pins)
{
	ARG_UNUSED(port);
	ARG_UNUSED(callback);
	ARG_UNUSED(pins);

	(void)k_work_reschedule(&button_work, K_MSEC(CONFIG_APP_BUTTON_DEBOUNCE_MS));
}

static int configure_gpio(void)
{
	int ret;

	if (!gpio_is_ready_dt(&heartbeat_led) || !gpio_is_ready_dt(&status_led) ||
	    !gpio_is_ready_dt(&user_button)) {
		LOG_ERR("One or more GPIO controllers are not ready");
		return -ENODEV;
	}

	ret = gpio_pin_configure_dt(&heartbeat_led, GPIO_OUTPUT_INACTIVE);
	if (ret < 0) {
		return ret;
	}

	ret = gpio_pin_configure_dt(&status_led, GPIO_OUTPUT_ACTIVE);
	if (ret < 0) {
		return ret;
	}

	ret = gpio_pin_configure_dt(&user_button, GPIO_INPUT);
	if (ret < 0) {
		return ret;
	}

	gpio_init_callback(&button_callback, button_isr, BIT(user_button.pin));
	ret = gpio_add_callback(user_button.port, &button_callback);
	if (ret < 0) {
		return ret;
	}

	ret = gpio_pin_interrupt_configure_dt(&user_button, GPIO_INT_EDGE_BOTH);
	if (ret < 0) {
		(void)gpio_remove_callback(user_button.port, &button_callback);
	}

	return ret;
}

int main(void)
{
	int ret;
	uint32_t stack_probe = 0;

	/* Keep the H7RS debug domain reachable while Zephyr is in WFI. */
	LL_DBGMCU_EnableDebugClock();
	LL_DBGMCU_EnableDBGSleepMode();

	art_pi2_app_state_init(&app_state);
	k_work_init_delayable(&blink_work, blink_work_handler);
	k_work_init_delayable(&button_work, button_work_handler);

	ret = configure_gpio();
	if (ret < 0) {
		LOG_ERR("GPIO initialization failed (%d)", ret);
		return ret;
	}

#if defined(CONFIG_APP_SETTINGS_EMMC)
	ret = art_pi2_settings_emmc_demo_init();
	if (ret < 0) {
		LOG_ERR("eMMC Settings example failed (%d)", ret);
	} else {
		LOG_INF("eMMC Settings example passed");
	}
#endif

	ret = art_pi2_serial_dfu_init();
	if (ret < 0) {
		LOG_ERR("Serial DFU initialization failed (%d)", ret);
		return ret;
	}

	LOG_INF("ART-Pi2 firmware %s", APP_VERSION_EXTENDED_STRING);
	LOG_INF("RAM-loaded image: main=%p stack=%p", (void *)main, (void *)&stack_probe);
	LOG_INF("UART4 console and SMP firmware update ready, 115200 8N1");
	LOG_INF("Press USER to select slow, fast, or paused heartbeat");
	schedule_next_blink(K_NO_WAIT);

	return 0;
}
