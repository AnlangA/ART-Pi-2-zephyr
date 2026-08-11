# SPDX-License-Identifier: Apache-2.0

# A private key is deliberately not stored in this repository.  Refuse to
# configure an unsigned build or a build whose key does not match the trusted
# public key used by the host-side updater.
set(signing_private_key "$ENV{ART_PI2_SIGNING_KEY_FILE}")
if(signing_private_key STREQUAL "")
  message(FATAL_ERROR
    "ART_PI2_SIGNING_KEY_FILE is required and must name an absolute path to "
    "the ECDSA P-256 firmware signing private key")
endif()
if(NOT IS_ABSOLUTE "${signing_private_key}")
  message(FATAL_ERROR "ART_PI2_SIGNING_KEY_FILE must be an absolute path")
endif()

set(signing_public_key "$ENV{ART_PI2_SIGNING_PUBLIC_KEY_FILE}")
if(signing_public_key STREQUAL "")
  set(signing_public_key
      "${CMAKE_CURRENT_LIST_DIR}/../../keys/firmware-signing-public.pem")
endif()
if(NOT IS_ABSOLUTE "${signing_public_key}")
  message(FATAL_ERROR "ART_PI2_SIGNING_PUBLIC_KEY_FILE must be an absolute path")
endif()

execute_process(
  COMMAND
    ${PYTHON_EXECUTABLE}
    ${CMAKE_CURRENT_LIST_DIR}/../../tools/firmware_signing.py
    check
    --private-key ${signing_private_key}
    --public-key ${signing_public_key}
  RESULT_VARIABLE signing_key_check_result
  OUTPUT_VARIABLE signing_key_check_output
  ERROR_VARIABLE signing_key_check_error
  TIMEOUT 10
)
if(NOT signing_key_check_result EQUAL 0)
  string(STRIP "${signing_key_check_error}" signing_key_check_error)
  message(FATAL_ERROR "Firmware signing key validation failed: ${signing_key_check_error}")
endif()

# Zephyr's stock sysbuild option uses one key path for both domains.  Inject
# the already validated absolute path directly so Kconfig cannot fall back to
# MCUboot's public development key or generate an unsigned application image.
set(SB_CONFIG_BOOT_SIGNATURE_KEY_FILE "${signing_private_key}" PARENT_SCOPE)
set_config_string(mcuboot CONFIG_BOOT_SIGNATURE_KEY_FILE "${signing_private_key}")
set_config_string(${DEFAULT_IMAGE}
                  CONFIG_MCUBOOT_SIGNATURE_KEY_FILE "${signing_private_key}")
set_config_bool(${DEFAULT_IMAGE} CONFIG_MCUBOOT_GENERATE_UNSIGNED_IMAGE FALSE)

set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
  ${signing_private_key}
  ${signing_public_key}
  ${CMAKE_CURRENT_LIST_DIR}/../../tools/firmware_signing.py
)
