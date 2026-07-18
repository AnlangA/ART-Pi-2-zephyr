/*
 * SPDX-License-Identifier: Apache-2.0
 */

#include <art_pi2/app_state.h>

#include <zephyr/ztest.h>

ZTEST(app_state, test_initial_state_and_tick)
{
	struct art_pi2_app_state state;

	art_pi2_app_state_init(&state);
	zassert_equal(state.mode, ART_PI2_BLINK_SLOW);
	zassert_false(state.led_on);
	zassert_true(art_pi2_app_state_tick(&state));
	zassert_false(art_pi2_app_state_tick(&state));
}

ZTEST(app_state, test_button_cycles_modes)
{
	struct art_pi2_app_state state;

	art_pi2_app_state_init(&state);
	zassert_equal(art_pi2_app_state_on_button(&state), ART_PI2_BLINK_FAST);
	zassert_equal(art_pi2_app_state_on_button(&state), ART_PI2_BLINK_PAUSED);
	zassert_false(state.led_on);
	zassert_equal(art_pi2_app_state_on_button(&state), ART_PI2_BLINK_SLOW);
}

ZTEST(app_state, test_interval_follows_mode)
{
	struct art_pi2_app_state state;

	art_pi2_app_state_init(&state);
	zassert_equal(art_pi2_app_state_interval_ms(&state, 1000U, 200U), 1000U);

	(void)art_pi2_app_state_on_button(&state);
	zassert_equal(art_pi2_app_state_interval_ms(&state, 1000U, 200U), 200U);

	(void)art_pi2_app_state_on_button(&state);
	zassert_equal(art_pi2_app_state_interval_ms(&state, 1000U, 200U), 0U);
}

ZTEST(app_state, test_null_inputs_are_safe)
{
	art_pi2_app_state_init(NULL);
	zassert_false(art_pi2_app_state_tick(NULL));
	zassert_equal(art_pi2_app_state_on_button(NULL), ART_PI2_BLINK_SLOW);
	zassert_equal(art_pi2_app_state_interval_ms(NULL, 1000U, 200U), 0U);
	zassert_str_equal(art_pi2_blink_mode_name(ART_PI2_BLINK_MODE_COUNT), "unknown");
}

ZTEST_SUITE(app_state, NULL, NULL, NULL, NULL, NULL);
