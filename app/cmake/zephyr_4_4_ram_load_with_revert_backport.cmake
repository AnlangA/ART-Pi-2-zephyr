# SPDX-License-Identifier: Apache-2.0

# Zephyr v4.4.1 predates the upstream RAM_LOAD_WITH_REVERT image-management
# fix.  Apply the exact upstream patch to build-directory copies, leaving the
# west-managed Zephyr checkout untouched.  Remove this backport after moving to
# a Zephyr release that contains commit 9107cd5bbf2d.

set(_ram_load_revert_commit
    "9107cd5bbf2d21bcc2c7fa3dad38697c0b515ffb")
set(_ram_load_revert_patch
    "${CMAKE_CURRENT_LIST_DIR}/../../patches/zephyr/9107cd5-mcumgr-ram-load-with-revert.patch")
set(_ram_load_revert_patch_sha256
    "6948ae2f813bf38c17c904a6ba56af75d26763c5230f0dc3664a92cb886ce3ab")

if(NOT CONFIG_RETENTION_BOOTLOADER_INFO_OUTPUT_FUNCTION)
  message(FATAL_ERROR
          "RAM_LOAD_WITH_REVERT image management requires retained bootloader information")
endif()

if(NOT EXISTS "${_ram_load_revert_patch}")
  message(FATAL_ERROR "Missing Zephyr backport: ${_ram_load_revert_patch}")
endif()

file(SHA256 "${_ram_load_revert_patch}" _ram_load_revert_actual_sha256)
if(NOT _ram_load_revert_actual_sha256 STREQUAL _ram_load_revert_patch_sha256)
  message(FATAL_ERROR
          "Zephyr backport checksum mismatch; expected the unmodified upstream ${_ram_load_revert_commit} patch")
endif()

find_package(Git REQUIRED)

set(_ram_load_revert_root
    "${CMAKE_CURRENT_BINARY_DIR}/generated/zephyr-${_ram_load_revert_commit}")
get_filename_component(_ram_load_revert_ceiling
                       "${_ram_load_revert_root}" DIRECTORY)
set(_ram_load_revert_files
    subsys/dfu/Kconfig
    subsys/mgmt/mcumgr/grp/img_mgmt/src/img_mgmt.c
    subsys/mgmt/mcumgr/grp/img_mgmt/src/img_mgmt_state.c
    subsys/mgmt/mcumgr/grp/img_mgmt/src/zephyr_img_mgmt.c)

# A clean generated tree makes repeated pristine and non-pristine configures
# deterministic: the patch can never be applied twice to a stale copy.
file(REMOVE_RECURSE "${_ram_load_revert_root}")
foreach(_relative_file IN LISTS _ram_load_revert_files)
  get_filename_component(_relative_dir "${_relative_file}" DIRECTORY)
  file(MAKE_DIRECTORY "${_ram_load_revert_root}/${_relative_dir}")
  configure_file("${ZEPHYR_BASE}/${_relative_file}"
                 "${_ram_load_revert_root}/${_relative_file}" COPYONLY)
endforeach()

execute_process(
  # Do not let Git discover the application repository above the generated
  # tree.  From a repository subdirectory, `git apply` silently skips patch
  # paths outside that prefix and still returns success.
  COMMAND "${CMAKE_COMMAND}" -E env
          "GIT_CEILING_DIRECTORIES=${_ram_load_revert_ceiling}"
          "${GIT_EXECUTABLE}" apply --check --whitespace=error-all
          "${_ram_load_revert_patch}"
  WORKING_DIRECTORY "${_ram_load_revert_root}"
  RESULT_VARIABLE _ram_load_revert_check_result
  OUTPUT_VARIABLE _ram_load_revert_check_stdout
  ERROR_VARIABLE _ram_load_revert_check_stderr)
if(NOT _ram_load_revert_check_result EQUAL 0)
  message(FATAL_ERROR
          "Zephyr ${_ram_load_revert_commit} backport does not apply to this Zephyr tree.\n"
          "${_ram_load_revert_check_stdout}${_ram_load_revert_check_stderr}")
endif()

execute_process(
  COMMAND "${CMAKE_COMMAND}" -E env
          "GIT_CEILING_DIRECTORIES=${_ram_load_revert_ceiling}"
          "${GIT_EXECUTABLE}" apply --whitespace=error-all
          "${_ram_load_revert_patch}"
  WORKING_DIRECTORY "${_ram_load_revert_root}"
  RESULT_VARIABLE _ram_load_revert_apply_result
  OUTPUT_VARIABLE _ram_load_revert_apply_stdout
  ERROR_VARIABLE _ram_load_revert_apply_stderr)
if(NOT _ram_load_revert_apply_result EQUAL 0)
  message(FATAL_ERROR
          "Could not apply Zephyr ${_ram_load_revert_commit} backport.\n"
          "${_ram_load_revert_apply_stdout}${_ram_load_revert_apply_stderr}")
endif()

# Fail closed if Git ever reports success without changing every hunk.  A
# reverse dry run succeeds only when the exact upstream patch is now present.
execute_process(
  COMMAND "${CMAKE_COMMAND}" -E env
          "GIT_CEILING_DIRECTORIES=${_ram_load_revert_ceiling}"
          "${GIT_EXECUTABLE}" apply --reverse --check --whitespace=error-all
          "${_ram_load_revert_patch}"
  WORKING_DIRECTORY "${_ram_load_revert_root}"
  RESULT_VARIABLE _ram_load_revert_verify_result
  OUTPUT_VARIABLE _ram_load_revert_verify_stdout
  ERROR_VARIABLE _ram_load_revert_verify_stderr)
if(NOT _ram_load_revert_verify_result EQUAL 0)
  message(FATAL_ERROR
          "Zephyr ${_ram_load_revert_commit} backport postcondition failed.\n"
          "${_ram_load_revert_verify_stdout}${_ram_load_revert_verify_stderr}")
endif()

# Replace only the three compilation units changed by the upstream commit.
# The patched Kconfig dependency is enforced above because Kconfig evaluation
# has already completed by the time application CMake code runs.
get_target_property(_img_mgmt_sources mcumgr_grp_img_mgmt SOURCES)
set(_img_mgmt_filtered_sources)
set(_img_mgmt_replaced_count 0)
foreach(_source IN LISTS _img_mgmt_sources)
  if(_source MATCHES "(^|/)src/(img_mgmt|img_mgmt_state|zephyr_img_mgmt)\\.c$")
    math(EXPR _img_mgmt_replaced_count "${_img_mgmt_replaced_count} + 1")
  else()
    list(APPEND _img_mgmt_filtered_sources "${_source}")
  endif()
endforeach()

if(NOT _img_mgmt_replaced_count EQUAL 3)
  message(FATAL_ERROR
          "Expected to replace three Zephyr image-management sources, found ${_img_mgmt_replaced_count}")
endif()

set_property(TARGET mcumgr_grp_img_mgmt PROPERTY SOURCES
             "${_img_mgmt_filtered_sources}")
target_sources(
  mcumgr_grp_img_mgmt PRIVATE
  "${_ram_load_revert_root}/subsys/mgmt/mcumgr/grp/img_mgmt/src/img_mgmt.c"
  "${_ram_load_revert_root}/subsys/mgmt/mcumgr/grp/img_mgmt/src/img_mgmt_state.c"
  "${_ram_load_revert_root}/subsys/mgmt/mcumgr/grp/img_mgmt/src/zephyr_img_mgmt.c")

message(STATUS
        "Using upstream Zephyr RAM_LOAD_WITH_REVERT image-management fix ${_ram_load_revert_commit}")
