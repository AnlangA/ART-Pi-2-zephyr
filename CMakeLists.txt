# SPDX-License-Identifier: Apache-2.0

# Zephyr loads this file through zephyr/module.yml. Keep reusable code here;
# application entry points remain under app/.
zephyr_include_directories(include)
add_subdirectory(lib)
