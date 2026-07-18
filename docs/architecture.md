# Architecture

## Decisions

1. This repository follows Zephyr's T2 workspace topology: it is the manifest
   repository, application repository, and a Zephyr module.
2. `west.yml` pins Zephyr v4.4.1 and imports only the modules needed by the
   Cortex-M and STM32 ports. This makes checkouts reproducible and small.
3. The upstream `art_pi2` board is the only board definition. Project-specific
   hardware changes belong in `app/boards/art_pi2.overlay`; software defaults
   belong in `app/boards/art_pi2.conf` or `prj.conf`.
4. Hardware-independent behavior lives in `lib/` behind public interfaces in
   `include/`. It is tested with Ztest on `native_sim`.
5. The first product image is intentionally a normal single-image build.
   Sysbuild and MCUboot should be introduced together only when a verified
   bootloader, signing, or multi-image requirement exists.

## Runtime flow

The GPIO interrupt does no application work. It reschedules a delayable work
item, which debounces the USER button in thread context. A second delayable
work item drives the heartbeat. The reusable state machine cycles through
slow, fast, and paused modes.

## Hardware support boundary

The upstream Zephyr board currently describes UART4, two LEDs, the USER button,
watchdog, and RNG. ART-Pi2 also carries HyperRAM, HyperFlash, SDIO, wireless,
USB, and display hardware, but those features are outside this project's
verified baseline. Add each peripheral with its devicetree description,
driver/configuration, unit or build tests, and an on-board smoke test before
marking it supported.

External HyperFlash/XIP is not a configuration-only change. It also requires a
validated flash driver and boot chain, linker/memory layout, programming flow,
and recovery procedure.
