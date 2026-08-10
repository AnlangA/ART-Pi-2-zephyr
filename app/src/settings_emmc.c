/*
 * SPDX-License-Identifier: Apache-2.0
 */

#include <art_pi2/settings_emmc.h>

#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include <zephyr/fs/fs.h>
#include <zephyr/logging/log.h>
#include <zephyr/settings/settings.h>
#include <zephyr/storage/disk_access.h>

LOG_MODULE_REGISTER(art_pi2_settings_emmc, CONFIG_LOG_DEFAULT_LEVEL);

#define EMMC_DISK_NAME      "EMMC"
#define EMMC_MOUNT_POINT    "/" EMMC_DISK_NAME ":"
#define SINGLE_HANDLER_NAME "demo/single"
#define MULTI_HANDLER_NAME  "demo/multi"
#define SINGLE_VALUE_KEY    "value"
#define MULTI_INTERVAL_KEY  "interval_ms"
#define MULTI_ENABLED_KEY   "enabled"
#define MULTI_LABEL_KEY     "label"
#define MULTI_LABEL_SIZE    16
#define EMMC_FSTAB_NODE     DT_NODELABEL(emmc_settings_fs)

FS_FSTAB_DECLARE_ENTRY(EMMC_FSTAB_NODE);

struct single_settings {
	uint32_t value;
};

struct multi_settings {
	uint32_t interval_ms;
	uint8_t enabled;
	char label[MULTI_LABEL_SIZE];
};

static struct single_settings single_pending;
static struct single_settings single_active;
static struct multi_settings multi_pending;
static struct multi_settings multi_active;

static int read_exact(size_t stored_len, settings_read_cb read_cb, void *cb_arg, void *destination,
		      size_t expected_len)
{
	ssize_t bytes_read;

	if (stored_len != expected_len) {
		return -EINVAL;
	}

	bytes_read = read_cb(cb_arg, destination, expected_len);
	if (bytes_read < 0) {
		return (int)bytes_read;
	}

	return bytes_read == expected_len ? 0 : -EIO;
}

static int single_set(const char *name, size_t len, settings_read_cb read_cb, void *cb_arg)
{
	const char *next;

	if (!settings_name_steq(name, SINGLE_VALUE_KEY, &next) || next != NULL) {
		return -ENOENT;
	}

	return read_exact(len, read_cb, cb_arg, &single_pending.value,
			  sizeof(single_pending.value));
}

static int single_commit(void)
{
	single_active = single_pending;
	return 0;
}

static int single_export(int (*save)(const char *name, const void *value, size_t val_len))
{
	return save(SINGLE_HANDLER_NAME "/" SINGLE_VALUE_KEY, &single_active.value,
		    sizeof(single_active.value));
}

static int multi_set_label(size_t len, settings_read_cb read_cb, void *cb_arg)
{
	char label[MULTI_LABEL_SIZE];
	int ret;

	if (len == 0 || len > sizeof(label)) {
		return -EINVAL;
	}

	ret = read_exact(len, read_cb, cb_arg, label, len);
	if (ret < 0) {
		return ret;
	}

	if (label[len - 1] != '\0') {
		return -EINVAL;
	}

	memset(multi_pending.label, 0, sizeof(multi_pending.label));
	memcpy(multi_pending.label, label, len);
	return 0;
}

static int multi_set(const char *name, size_t len, settings_read_cb read_cb, void *cb_arg)
{
	const char *next;

	if (settings_name_steq(name, MULTI_INTERVAL_KEY, &next) && next == NULL) {
		return read_exact(len, read_cb, cb_arg, &multi_pending.interval_ms,
				  sizeof(multi_pending.interval_ms));
	}

	if (settings_name_steq(name, MULTI_ENABLED_KEY, &next) && next == NULL) {
		return read_exact(len, read_cb, cb_arg, &multi_pending.enabled,
				  sizeof(multi_pending.enabled));
	}

	if (settings_name_steq(name, MULTI_LABEL_KEY, &next) && next == NULL) {
		return multi_set_label(len, read_cb, cb_arg);
	}

	return -ENOENT;
}

static int multi_commit(void)
{
	multi_active = multi_pending;
	return 0;
}

static int multi_export(int (*save)(const char *name, const void *value, size_t val_len))
{
	int ret;

	ret = save(MULTI_HANDLER_NAME "/" MULTI_INTERVAL_KEY, &multi_active.interval_ms,
		   sizeof(multi_active.interval_ms));
	if (ret < 0) {
		return ret;
	}

	ret = save(MULTI_HANDLER_NAME "/" MULTI_ENABLED_KEY, &multi_active.enabled,
		   sizeof(multi_active.enabled));
	if (ret < 0) {
		return ret;
	}

	return save(MULTI_HANDLER_NAME "/" MULTI_LABEL_KEY, multi_active.label,
		    strlen(multi_active.label) + 1);
}

static struct settings_handler single_handler = {
	.name = SINGLE_HANDLER_NAME,
	.h_set = single_set,
	.h_commit = single_commit,
	.h_export = single_export,
};

static struct settings_handler multi_handler = {
	.name = MULTI_HANDLER_NAME,
	.h_set = multi_set,
	.h_commit = multi_commit,
	.h_export = multi_export,
};

static void settings_defaults_init(void)
{
	single_pending.value = 0;
	single_active = single_pending;

	multi_pending.interval_ms = 1000;
	multi_pending.enabled = 1;
	strcpy(multi_pending.label, "default");
	multi_active = multi_pending;
}

static int emmc_geometry_log(void)
{
	uint32_t sector_count;
	uint32_t sector_size;
	uint64_t capacity_mib;
	int ret;

	ret = disk_access_ioctl(EMMC_DISK_NAME, DISK_IOCTL_GET_SECTOR_COUNT, &sector_count);
	if (ret < 0) {
		return ret;
	}

	ret = disk_access_ioctl(EMMC_DISK_NAME, DISK_IOCTL_GET_SECTOR_SIZE, &sector_size);
	if (ret < 0) {
		return ret;
	}

	capacity_mib = (uint64_t)sector_count * sector_size / (1024U * 1024U);
	LOG_INF("eMMC ready: %u sectors x %u bytes (%llu MiB)", sector_count, sector_size,
		(unsigned long long)capacity_mib);
	return 0;
}

static int emmc_mount_settings_volume(void)
{
	struct fs_mount_t *emmc_mount = &FS_FSTAB_ENTRY(EMMC_FSTAB_NODE);
	int ret;

	ret = fs_mount(emmc_mount);
	if (ret == 0) {
		LOG_INF("Mounted eMMC FAT volume at %s", EMMC_MOUNT_POINT);
		return emmc_geometry_log();
	}

	LOG_ERR("Unable to mount eMMC FAT volume at %s (%d)", EMMC_MOUNT_POINT, ret);

#if defined(CONFIG_APP_SETTINGS_EMMC_FORMAT_IF_NEEDED)
	/* This option is deliberately disabled in the normal build because it
	 * destroys all existing data on the eMMC volume.
	 */
	LOG_WRN("Formatting the entire eMMC because explicit format support is enabled");
	ret = fs_mkfs(FS_FATFS, (uintptr_t)&EMMC_MOUNT_POINT[1], NULL, 0);
	if (ret < 0) {
		LOG_ERR("Unable to format eMMC as FAT (%d)", ret);
		return ret;
	}

	ret = fs_mount(emmc_mount);
	if (ret < 0) {
		LOG_ERR("Unable to mount formatted eMMC FAT volume (%d)", ret);
		return ret;
	}

	LOG_INF("Formatted and mounted eMMC FAT volume at %s", EMMC_MOUNT_POINT);
	return emmc_geometry_log();
#else
	LOG_ERR("Automatic formatting is disabled; preserve or prepare the eMMC "
		"volume explicitly");
	return ret;
#endif
}

static int register_handlers(void)
{
	int ret;

	ret = settings_register(&single_handler);
	if (ret < 0) {
		return ret;
	}
	LOG_INF("Registered %s handler (one key)", SINGLE_HANDLER_NAME);

	ret = settings_register(&multi_handler);
	if (ret < 0) {
		return ret;
	}
	LOG_INF("Registered %s handler (three keys)", MULTI_HANDLER_NAME);

	return 0;
}

static void advance_demo_values(void)
{
	single_active.value++;
	multi_active.interval_ms += 250;
	if (multi_active.interval_ms > 2000) {
		multi_active.interval_ms = 500;
	}
	multi_active.enabled = !multi_active.enabled;
	(void)snprintf(multi_active.label, sizeof(multi_active.label), "boot-%u",
		       single_active.value);

	single_pending = single_active;
	multi_pending = multi_active;
}

static void state_log(const char *action)
{
	LOG_INF("%s single.value=%u", action, single_active.value);
	LOG_INF("%s multi.interval_ms=%u enabled=%u label=%s", action, multi_active.interval_ms,
		multi_active.enabled, multi_active.label);
}

int art_pi2_settings_emmc_demo_init(void)
{
	struct fs_dirent entry;
	int ret;

	settings_defaults_init();

	ret = emmc_mount_settings_volume();
	if (ret < 0) {
		return ret;
	}

	/* The FILE backend creates the parent directory for
	 * CONFIG_SETTINGS_FILE_PATH. It must therefore be initialized only after
	 * FATFS has mounted the eMMC.
	 */
	ret = settings_subsys_init();
	if (ret < 0) {
		LOG_ERR("Settings subsystem initialization failed (%d)", ret);
		return ret;
	}

	ret = register_handlers();
	if (ret < 0) {
		LOG_ERR("Settings handler registration failed (%d)", ret);
		return ret;
	}

	ret = settings_load();
	if (ret < 0) {
		LOG_ERR("Settings commit failed (%d)", ret);
		return ret;
	}
	state_log("RESTORED");

	advance_demo_values();
	ret = settings_save();
	if (ret < 0) {
		LOG_ERR("Settings save failed (%d)", ret);
		return ret;
	}
	state_log("SAVED");

	ret = fs_stat(CONFIG_SETTINGS_FILE_PATH, &entry);
	if (ret < 0) {
		LOG_ERR("Settings file verification failed (%d)", ret);
		return ret;
	}

	LOG_INF("Verified eMMC settings file %s (%zu bytes)", CONFIG_SETTINGS_FILE_PATH,
		entry.size);
	return 0;
}
