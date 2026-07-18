/*
 * SPDX-License-Identifier: Apache-2.0
 */

#ifndef ART_PI2_APP_STATE_H_
#define ART_PI2_APP_STATE_H_

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

enum art_pi2_blink_mode {
	ART_PI2_BLINK_SLOW,
	ART_PI2_BLINK_FAST,
	ART_PI2_BLINK_PAUSED,
	ART_PI2_BLINK_MODE_COUNT,
};

struct art_pi2_app_state {
	enum art_pi2_blink_mode mode;
	bool led_on;
};

/** Initialize the application state in slow-heartbeat mode. */
void art_pi2_app_state_init(struct art_pi2_app_state *state);

/** Advance the heartbeat and return the new logical LED state. */
bool art_pi2_app_state_tick(struct art_pi2_app_state *state);

/** Cycle slow -> fast -> paused -> slow and return the new mode. */
enum art_pi2_blink_mode art_pi2_app_state_on_button(struct art_pi2_app_state *state);

/** Return the interval for the active mode, or zero while paused. */
uint32_t art_pi2_app_state_interval_ms(const struct art_pi2_app_state *state, uint32_t slow_ms,
				       uint32_t fast_ms);

/** Return a stable, human-readable name for a mode. */
const char *art_pi2_blink_mode_name(enum art_pi2_blink_mode mode);

#ifdef __cplusplus
}
#endif

#endif /* ART_PI2_APP_STATE_H_ */
