/*
 * SPDX-License-Identifier: Apache-2.0
 */

#include <art_pi2/app_state.h>
#include <stddef.h>

void art_pi2_app_state_init(struct art_pi2_app_state *state)
{
	if (state == NULL) {
		return;
	}

	state->mode = ART_PI2_BLINK_SLOW;
	state->led_on = false;
}

bool art_pi2_app_state_tick(struct art_pi2_app_state *state)
{
	if (state == NULL || state->mode == ART_PI2_BLINK_PAUSED) {
		return false;
	}

	state->led_on = !state->led_on;
	return state->led_on;
}

enum art_pi2_blink_mode art_pi2_app_state_on_button(struct art_pi2_app_state *state)
{
	if (state == NULL) {
		return ART_PI2_BLINK_SLOW;
	}

	state->mode = (enum art_pi2_blink_mode)((state->mode + 1) % ART_PI2_BLINK_MODE_COUNT);
	if (state->mode == ART_PI2_BLINK_PAUSED) {
		state->led_on = false;
	}

	return state->mode;
}

uint32_t art_pi2_app_state_interval_ms(const struct art_pi2_app_state *state, uint32_t slow_ms,
				       uint32_t fast_ms)
{
	if (state == NULL) {
		return 0U;
	}

	switch (state->mode) {
	case ART_PI2_BLINK_SLOW:
		return slow_ms;
	case ART_PI2_BLINK_FAST:
		return fast_ms;
	case ART_PI2_BLINK_PAUSED:
	case ART_PI2_BLINK_MODE_COUNT:
	default:
		return 0U;
	}
}

const char *art_pi2_blink_mode_name(enum art_pi2_blink_mode mode)
{
	switch (mode) {
	case ART_PI2_BLINK_SLOW:
		return "slow";
	case ART_PI2_BLINK_FAST:
		return "fast";
	case ART_PI2_BLINK_PAUSED:
		return "paused";
	case ART_PI2_BLINK_MODE_COUNT:
	default:
		return "unknown";
	}
}
