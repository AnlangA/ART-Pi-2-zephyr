/*
 * SPDX-License-Identifier: Apache-2.0
 */

#include <art_pi2/serial_dfu.h>

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include <zephyr/devicetree.h>
#include <zephyr/logging/log.h>
#include <zephyr/mgmt/mcumgr/mgmt/callbacks.h>
#include <zephyr/sys/util.h>

LOG_MODULE_REGISTER(art_pi2_serial_dfu, CONFIG_LOG_DEFAULT_LEVEL);

#define MCUMGR_UART DT_CHOSEN(zephyr_uart_mcumgr)

BUILD_ASSERT(DT_NODE_HAS_STATUS_OKAY(MCUMGR_UART),
	     "zephyr,uart-mcumgr must select an enabled command UART");
BUILD_ASSERT(DT_SAME_NODE(MCUMGR_UART, DT_NODELABEL(uart4)),
	     "ART-Pi2 MCUmgr must share the UART4 logging console");
BUILD_ASSERT(DT_NODE_EXISTS(DT_NODELABEL(slot1_partition)),
	     "A secondary MCUboot image partition is required");

static enum mgmt_cb_return dfu_event(uint32_t event, enum mgmt_cb_return prev_status,
				     int32_t *rc, uint16_t *group, bool *abort_more,
				     void *data, size_t data_size)
{
	ARG_UNUSED(prev_status);
	ARG_UNUSED(rc);
	ARG_UNUSED(group);
	ARG_UNUSED(abort_more);
	ARG_UNUSED(data);
	ARG_UNUSED(data_size);

	switch (event) {
	case MGMT_EVT_OP_IMG_MGMT_DFU_STARTED:
		LOG_INF("Firmware upload started");
		break;
	case MGMT_EVT_OP_IMG_MGMT_DFU_PENDING:
		LOG_INF("Firmware upload complete; image is pending selection");
		break;
	case MGMT_EVT_OP_IMG_MGMT_DFU_CONFIRMED:
		LOG_INF("Running firmware image confirmed");
		break;
	case MGMT_EVT_OP_IMG_MGMT_DFU_STOPPED:
		LOG_WRN("Firmware upload stopped before completion");
		break;
	default:
		break;
	}

	return MGMT_CB_OK;
}

static struct mgmt_callback dfu_callback = {
	.callback = dfu_event,
	.event_id = MGMT_EVT_OP_IMG_MGMT_DFU_STARTED |
		    MGMT_EVT_OP_IMG_MGMT_DFU_PENDING |
		    MGMT_EVT_OP_IMG_MGMT_DFU_CONFIRMED |
		    MGMT_EVT_OP_IMG_MGMT_DFU_STOPPED,
};

int art_pi2_serial_dfu_init(void)
{
	mgmt_callback_register(&dfu_callback);
	return 0;
}
